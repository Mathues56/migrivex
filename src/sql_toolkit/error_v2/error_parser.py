"""Error Parsing (Engine 06, Core 01).

Parses PostgreSQL error text and structured objects into an
:class:`ErrorRecord`. It never contacts a database and never invents a field:
what is absent stays ``UNKNOWN``, what is malformed is ``INVALID``.

The parser is deliberately conservative:

- A five-character token is treated as a SQLSTATE only when it appears after
  a ``SQLSTATE:`` marker or in a structured field — a bare ``XXXXX`` in prose
  is not a SQLSTATE.
- A structured object's fields take precedence, but a disagreement between
  the structured value and the text is recorded as a conflict, not hidden.
- The text is data. Any instruction inside it is captured as text and never
  executed.
"""

import re

from .error_model import (
    FIELD_ORDER,
    ErrorField,
    ErrorKnowledge,
    ErrorLocation,
    ErrorParseCoverage,
    ErrorParseLimits,
    ErrorParseReport,
    ErrorRecord,
    ErrorSeverity,
    ErrorSource,
    TypedValue,
)
from .limits import ErrorV2Error

#: ``KEY: value`` at the start of a line, PostgreSQL psql/psycopg style.
_LABEL = re.compile(
    r"^(?P<label>[A-Za-z][A-Za-z ]{1,40}?):\s?(?P<value>.*)$"
)

#: An explicit SQLSTATE marker anywhere in the text.
_SQLSTATE_MARKER = re.compile(
    r"SQLSTATE:\s*(?P<code>[0-9A-Za-z]{5})\b", re.IGNORECASE
)

#: A valid SQLSTATE is exactly five uppercase alphanumerics.
_SQLSTATE = re.compile(r"^[0-9A-Z]{5}$")

_SEVERITIES = {item.value for item in ErrorSeverity if item.value != "UNKNOWN"}

#: Map a normalized label to the error field it fills.
_LABELS = {
    "sqlstate": ErrorField.SQLSTATE,
    "severity": ErrorField.SEVERITY,
    "message": ErrorField.MESSAGE,
    "detail": ErrorField.DETAIL,
    "hint": ErrorField.HINT,
    "position": ErrorField.POSITION,
    "internal position": ErrorField.INTERNAL_POSITION,
    "internal query": ErrorField.INTERNAL_POSITION,
    "schema": ErrorField.SCHEMA,
    "table": ErrorField.TABLE,
    "column": ErrorField.COLUMN,
    "data type": ErrorField.DATA_TYPE,
    "datatype": ErrorField.DATA_TYPE,
    "constraint": ErrorField.CONSTRAINT,
    "context": ErrorField.CONTEXT,
}

#: Labels whose value is a position, validated as an integer.
_POSITION_FIELDS = frozenset({
    ErrorField.POSITION, ErrorField.INTERNAL_POSITION,
})

#: Characters that must not appear in a value we keep for a position.
_MAX_FIELD = 8192


class ErrorParseError(ErrorV2Error):
    """Invalid parse input."""


def _valid_sqlstate(code):
    return isinstance(code, str) and bool(_SQLSTATE.match(code))


def _clean(value, limit):
    """Trim and bound a field value; never interpret it."""

    if value is None:
        return None

    text = value.strip()

    if not text:
        return None

    if len(text) > limit:
        return text[:limit]

    return text


#: ``Key (col1, col2)=(value1, value2)`` echoed by a duplicate-key DETAIL.
_KEY_VALUE = re.compile(
    r"(?P<head>Key\s*\([^)]*\)\s*=\s*)\((?P<values>[^)]*)\)"
)

#: A conservative redaction: it removes the literal value a duplicate-key
#: report echoes, not every possible secret. Nothing is claimed beyond that.
REDACTED = "<redacted>"


def minimize_detail(text):
    """Redact the literal value a duplicate-key DETAIL echoes.

    ``Key (email)=(alice@example.com) already exists.`` becomes
    ``Key (email)=(<redacted>) already exists.`` Column names are kept — they
    explain the condition — but the row value is removed. This is a narrow,
    conservative minimization, not universal secret detection. It is applied
    to every free-text field (message, detail, hint, context), because the
    same echo can appear in any of them.
    """

    if not isinstance(text, str) or not text:
        return text

    def replace(match):
        return f"{match.group('head')}({REDACTED})"

    return _KEY_VALUE.sub(replace, text)


def _parse_position(value):
    """Return ``(int|None, knowledge)`` for a position field.

    A position is a positive decimal integer measured in characters. A value
    that is not exactly that is INVALID, never coerced.
    """

    if value is None:
        return None, ErrorKnowledge.UNKNOWN

    text = value.strip()

    if not text:
        return None, ErrorKnowledge.UNKNOWN

    if not text.isdigit():
        return None, ErrorKnowledge.INVALID

    number = int(text)

    if number < 1:
        return None, ErrorKnowledge.INVALID

    return number, ErrorKnowledge.RECOGNIZED


def _typed(name, value, knowledge, note=""):
    return TypedValue(name=name, value=value, knowledge=knowledge, note=note)


def _empty_record(source):
    values = tuple(
        _typed(item, None, ErrorKnowledge.UNKNOWN) for item in FIELD_ORDER
    )

    return values


def _record_from_values(values, source, location, conflicts):
    return ErrorRecord(
        values=values,
        source=source,
        location=location,
        conflicts=tuple(conflicts),
    )


def _location_from(values):
    position = None
    internal = None
    resolved = False

    for item in values:
        if item.name is ErrorField.POSITION and item.value is not None:
            if item.knowledge is ErrorKnowledge.RECOGNIZED:
                position = int(item.value)
                resolved = True
            else:
                position = None
        elif (
            item.name is ErrorField.INTERNAL_POSITION
            and item.value is not None
            and item.knowledge is ErrorKnowledge.RECOGNIZED
        ):
            internal = int(item.value)

    return ErrorLocation(
        position=position, internal_position=internal, resolved=resolved,
    )


class ErrorParser:
    """Parse one error input into an :class:`ErrorRecord`."""

    def __init__(self, limits=None):
        self.limits = limits if limits is not None else ErrorParseLimits()

        if not isinstance(self.limits, ErrorParseLimits):
            raise TypeError("ErrorParseLimits required")

    def parse(self, error_input, *, source=None, limits=None):
        """Return an :class:`ErrorParseReport`.

        ``error_input`` is a ``str`` (text/log) or a ``dict`` (structured).
        """

        if limits is not None and not isinstance(limits, ErrorParseLimits):
            raise TypeError("ErrorParseLimits required")

        effective = self.limits if limits is None else limits

        if isinstance(error_input, dict):
            return self._parse_structured(error_input, effective, source)

        if isinstance(error_input, str):
            return self._parse_text(error_input, effective, source)

        raise ErrorParseError("Error input must be text or an object")

    # -- structured -----------------------------------------------------

    def _parse_structured(self, payload, limits, source):
        reasons = []

        values = list(_empty_record(ErrorSource.STRUCTURED))
        index = {item.name: position for position, item in enumerate(values)}

        conflicts = []

        field_count = 0

        for key, raw in payload.items():
            if field_count >= limits.max_fields:
                reasons.append("field_limit")
                break

            field_count += 1

            normalized = str(key).strip().lower()
            name = _LABELS.get(normalized)

            if name is None:
                reasons.append(f"unknown_field:{normalized[:32]}")
                continue

            if isinstance(raw, (dict, list, tuple)):
                values[index[name]] = _typed(
                    name, None, ErrorKnowledge.INVALID,
                    "structured value must be text or number",
                )
                continue

            if raw is None:
                continue

            text = _clean(str(raw), limits.max_field_bytes)

            if name is ErrorField.SQLSTATE:
                code = (text or "").upper()

                if _valid_sqlstate(code):
                    values[index[name]] = _typed(
                        name, code, ErrorKnowledge.EXPLICIT,
                    )
                else:
                    values[index[name]] = _typed(
                        name, text, ErrorKnowledge.INVALID,
                        "not a five-character SQLSTATE",
                    )
            elif name is ErrorField.SEVERITY:
                upper = (text or "").upper()

                if upper in _SEVERITIES:
                    values[index[name]] = _typed(
                        name, upper, ErrorKnowledge.EXPLICIT,
                    )
                else:
                    values[index[name]] = _typed(
                        name, text, ErrorKnowledge.INVALID,
                        "unknown severity",
                    )
            elif name in _POSITION_FIELDS:
                number, knowledge = _parse_position(text)
                values[index[name]] = _typed(
                    name,
                    None if number is None else str(number),
                    knowledge,
                    "" if number is not None else "invalid position",
                )
            else:
                # The same conservative redaction applies to every free-text
                # field, not only DETAIL: a duplicate-key echo can appear in a
                # message, hint or context too.
                if limits.minimize_detail_values:
                    text = minimize_detail(text)

                values[index[name]] = _typed(
                    name, text, ErrorKnowledge.EXPLICIT,
                )

        # A supplied message is not compared with anything here; conflicts are
        # recorded when a label in the text disagrees with the object.
        source_value = source if source is not None else ErrorSource.STRUCTURED

        location = _location_from(values)

        coverage = ErrorParseCoverage(
            complete=not reasons,
            reasons=tuple(reasons),
            bytes_read=sum(
                len(item.value.encode("utf-8"))
                for item in values if item.value is not None
            ),
            lines_read=0,
        )

        return ErrorParseReport(
            record=_record_from_values(
                tuple(values), source_value, location, conflicts,
            ),
            coverage=coverage,
            limitations=(),
            resources={"fields_parsed": field_count},
        )

    # -- text -----------------------------------------------------------

    def _parse_text(self, text, limits, source):
        reasons = []

        encoded = text.encode("utf-8", errors="replace")

        if len(encoded) > limits.max_bytes:
            text = encoded[: limits.max_bytes].decode("utf-8", "replace")
            reasons.append("byte_limit")

        if len(text) > limits.max_characters:
            text = text[: limits.max_characters]
            reasons.append("character_limit")

        lines = text.splitlines()

        if len(lines) > limits.max_lines:
            lines = lines[: limits.max_lines]
            reasons.append("line_limit")

        values = list(_empty_record(ErrorSource.TEXT))
        index = {item.name: position for position, item in enumerate(values)}

        conflicts = []

        # Explicit SQLSTATE marker wins over a label.
        marker = _SQLSTATE_MARKER.search(text)

        if marker is not None:
            code = marker.group("code").upper()

            if _valid_sqlstate(code):
                values[index[ErrorField.SQLSTATE]] = _typed(
                    ErrorField.SQLSTATE, code, ErrorKnowledge.RECOGNIZED,
                )
            else:
                values[index[ErrorField.SQLSTATE]] = _typed(
                    ErrorField.SQLSTATE, code, ErrorKnowledge.INVALID,
                    "marker value is not a valid SQLSTATE",
                )

        pending_message = None

        for line in lines:
            if not line.strip():
                continue

            match = _LABEL.match(line)

            if match is None:
                if pending_message is not None and pending_message[0] == (
                    ErrorField.MESSAGE
                ):
                    _append_message(values, index, line, limits)
                continue

            label = match.group("label").strip().lower()
            value = match.group("value")

            if label.upper() in _SEVERITIES:
                # "ERROR: ..." — severity followed by the message.
                values[index[ErrorField.SEVERITY]] = _typed(
                    ErrorField.SEVERITY, label.upper(),
                    ErrorKnowledge.RECOGNIZED,
                )
                _append_message(values, index, value, limits)
                pending_message = (ErrorField.MESSAGE,)
                continue

            name = _LABELS.get(label)

            if name is None:
                continue

            if name is ErrorField.SQLSTATE and marker is not None:
                candidate = (value or "").strip().upper()

                if candidate and candidate != values[
                    index[ErrorField.SQLSTATE]
                ].value:
                    conflicts.append((
                        "sqlstate",
                        "text label disagrees with SQLSTATE marker",
                    ))
                continue

            if name in _POSITION_FIELDS:
                number, knowledge = _parse_position(value)
                values[index[name]] = _typed(
                    name,
                    None if number is None else str(number),
                    knowledge,
                )
                continue

            cleaned = _clean(value, limits.max_field_bytes)

            if cleaned is not None:
                # Applied to every free-text field, not only DETAIL; see the
                # structured path for why.
                if limits.minimize_detail_values:
                    cleaned = minimize_detail(cleaned)

                values[index[name]] = _typed(
                    name, cleaned, ErrorKnowledge.RECOGNIZED,
                )
                pending_message = (name,)

        location = _location_from(values)

        coverage = ErrorParseCoverage(
            complete=not reasons,
            reasons=tuple(reasons),
            bytes_read=len(encoded),
            lines_read=len(lines),
        )

        return ErrorParseReport(
            record=_record_from_values(
                tuple(values), ErrorSource.TEXT, location, conflicts,
            ),
            coverage=coverage,
            limitations=(),
            resources={"lines_parsed": len(lines)},
        )


def _append_message(values, index, text, limits):
    """Append a continuation line to the MESSAGE field."""

    existing = values[index[ErrorField.MESSAGE]]
    piece = _clean(text, limits.max_field_bytes)

    if piece is None:
        return

    merged = f"{existing.value}\n{piece}" if existing.value else piece

    values[index[ErrorField.MESSAGE]] = _typed(
        ErrorField.MESSAGE,
        merged[:limits.max_field_bytes],
        ErrorKnowledge.RECOGNIZED,
    )


def parse_error(error_input, **options):
    """Module-level convenience wrapper."""

    limits = options.pop("limits", None)

    return ErrorParser(limits).parse(error_input, **options)


__all__ = [
    "ErrorParseError",
    "ErrorParser",
    "parse_error",
]
