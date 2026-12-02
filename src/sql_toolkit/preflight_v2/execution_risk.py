"""Timeout and transaction-context intelligence.

Only declared values are recognised, and only documented units are parsed.
A declared timeout is never presented as a guarantee against downtime, and
the effective server configuration is unknown.
"""

import re

from .lock_model import (
    LockEvidence,
    LockKnowledge,
)

#: Timeout/statement settings this core recognises.
RECOGNIZED_SETTINGS = frozenset({
    "lock_timeout",
    "statement_timeout",
    "idle_in_transaction_session_timeout",
})

#: Documented time units and their milliseconds multiplier.
_UNIT_MS = {
    "us": 0.001,
    "ms": 1,
    "s": 1000,
    "min": 60000,
    "h": 3600000,
    "d": 86400000,
}

_VALUE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([a-z]+)?\s*$")


def parse_timeout(value):
    """Parse a declared timeout value to milliseconds.

    Accepts a bare integer (PostgreSQL treats it as milliseconds) or a
    number with a documented unit. Anything else returns ``None`` (unknown).
    """

    if value is None:
        return None

    text = str(value).strip()

    if not text:
        return None

    match = _VALUE.match(text.lower())

    if match is None:
        return None

    number = float(match.group(1))
    unit = match.group(2)

    if unit is None:
        return int(number)

    if unit not in _UNIT_MS:
        return None

    return int(number * _UNIT_MS[unit])


def timeout_signal(operation, statement_index):
    """Return a timeout record for a SET/RESET of a recognised setting."""

    name = operation.target

    if name not in RECOGNIZED_SETTINGS:
        return None

    flags = operation.flags
    scope = "session"

    if "local" in flags:
        scope = "local"
    elif "reset" in flags or "reset_all" in flags:
        scope = "reset"

    declared = None
    parsed = None

    for flag in flags:
        if flag.startswith("value:"):
            declared = flag[len("value:"):]
            parsed = parse_timeout(declared)
            break

    return {
        "setting": name,
        "scope": scope,
        "declared_value": declared,
        "parsed_ms": parsed,
        "statement_index": statement_index,
        "knowledge": LockKnowledge.INFERRED,
        "limitation": (
            "Declared value only; the effective server setting is unknown "
            "and a timeout does not guarantee avoidance of downtime."
        ),
    }


def evidence_for(operation):
    evidence = operation.evidence

    if evidence is None:
        return ()

    return (
        LockEvidence(
            file=evidence.file,
            line=evidence.line,
            column=evidence.column,
            statement_kind=evidence.statement_type,
            origin="candidate",
        ),
    )


def concurrent_requires_outside_transaction(operation):
    """True when the operation cannot run inside a declared transaction."""

    return "concurrent" in operation.flags


__all__ = [
    "RECOGNIZED_SETTINGS",
    "concurrent_requires_outside_transaction",
    "evidence_for",
    "parse_timeout",
    "timeout_signal",
]
