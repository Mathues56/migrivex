"""Error Parsing contracts (Engine 06, Core 01).

An error report is input from an untrusted source: a log line, a message a
user pasted, a structured object from an agent. Nothing in it is
authenticated. The parsed record states, per field, whether the value was
supplied explicitly, recognized in text, inferred, ambiguous, unknown or
invalid — it never fills a missing field to look complete.

No SQL is executed, no database is contacted, and no command in an error's
text is ever run.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .limits import ErrorV2Error


class ErrorField(StrEnum):
    """Every field a PostgreSQL error may carry."""

    SQLSTATE = "sqlstate"
    SEVERITY = "severity"
    MESSAGE = "message"
    DETAIL = "detail"
    HINT = "hint"
    POSITION = "position"
    INTERNAL_POSITION = "internal_position"
    SCHEMA = "schema"
    TABLE = "table"
    COLUMN = "column"
    DATA_TYPE = "data_type"
    CONSTRAINT = "constraint"
    CONTEXT = "context"


#: The order fields are reported and hashed in. Stable, never input order.
FIELD_ORDER = (
    ErrorField.SQLSTATE,
    ErrorField.SEVERITY,
    ErrorField.MESSAGE,
    ErrorField.DETAIL,
    ErrorField.HINT,
    ErrorField.POSITION,
    ErrorField.INTERNAL_POSITION,
    ErrorField.SCHEMA,
    ErrorField.TABLE,
    ErrorField.COLUMN,
    ErrorField.DATA_TYPE,
    ErrorField.CONSTRAINT,
    ErrorField.CONTEXT,
)


class ErrorKnowledge(StrEnum):
    """How a field's value came to be known."""

    EXPLICIT = "explicit"       # supplied in a structured object
    RECOGNIZED = "recognized"   # parsed from text with a clear marker
    INFERRED = "inferred"       # derived, not stated (e.g. class from code)
    AMBIGUOUS = "ambiguous"     # more than one candidate
    UNKNOWN = "unknown"         # not present
    INVALID = "invalid"         # present but malformed


class ErrorSeverity(StrEnum):
    """PostgreSQL severity levels."""

    PANIC = "PANIC"
    FATAL = "FATAL"
    ERROR = "ERROR"
    WARNING = "WARNING"
    NOTICE = "NOTICE"
    DEBUG = "DEBUG"
    INFO = "INFO"
    LOG = "LOG"
    UNKNOWN = "UNKNOWN"


class ErrorSource(StrEnum):
    """Where the error text came from. Never authenticated."""

    STRUCTURED = "structured"
    TEXT = "text"
    LOG = "log"
    MCP = "mcp"


@dataclass(frozen=True, slots=True)
class TypedValue:
    """One error field's value, with how it was known."""

    name: ErrorField
    value: str | None
    knowledge: ErrorKnowledge
    note: str = ""

    def __post_init__(self):
        if not isinstance(self.name, ErrorField):
            raise ErrorV2Error("ErrorField required")

        if not isinstance(self.knowledge, ErrorKnowledge):
            raise ErrorV2Error("ErrorKnowledge required")

        if self.value is not None and not isinstance(self.value, str):
            raise ErrorV2Error("Field value must be text or None")

        if self.value is None and self.knowledge is ErrorKnowledge.EXPLICIT:
            raise ErrorV2Error("Explicit field cannot be empty")

    def as_report(self):
        return {
            "field": str(self.name),
            "value": self.value,
            "knowledge": str(self.knowledge),
            "note": self.note,
        }


@dataclass(frozen=True, slots=True)
class ErrorLocation:
    """A statement position, validated and preserved.

    ``position`` is 1-based, counted in characters (not bytes), matching the
    PostgreSQL protocol. It is only meaningful against the SQL that produced
    the error; when that SQL is unavailable the position is unresolved.
    """

    position: int | None = None
    internal_position: int | None = None
    resolved: bool = False

    def __post_init__(self):
        for name in ("position", "internal_position"):
            value = getattr(self, name)

            if value is not None and (type(value) is not int or value < 1):
                raise ErrorV2Error(f"Invalid {name}")

        if type(self.resolved) is not bool:
            raise ErrorV2Error("Invalid location resolved flag")

    def as_report(self):
        return {
            "position": self.position,
            "internal_position": self.internal_position,
            "resolved": self.resolved,
        }


@dataclass(frozen=True, slots=True)
class ErrorRecord:
    """A parsed error: typed fields plus location and source."""

    values: tuple[TypedValue, ...]
    source: ErrorSource
    location: ErrorLocation = field(default_factory=ErrorLocation)
    conflicts: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        if not isinstance(self.values, tuple) or not all(
            isinstance(item, TypedValue) for item in self.values
        ):
            raise ErrorV2Error("Invalid error values")

        if not isinstance(self.source, ErrorSource):
            raise ErrorV2Error("ErrorSource required")

        if not isinstance(self.location, ErrorLocation):
            raise ErrorV2Error("ErrorLocation required")

        if not isinstance(self.conflicts, tuple) or not all(
            isinstance(item, tuple) and len(item) == 2
            for item in self.conflicts
        ):
            raise ErrorV2Error("Invalid conflicts")

    def value_of(self, error_field):
        for item in self.values:
            if item.name is error_field:
                return item

        return None

    def text_of(self, error_field):
        item = self.value_of(error_field)

        return None if item is None else item.value

    def identity_key(self):
        """Deterministic key over the typed values and source."""

        return (
            str(self.source),
            tuple(
                (str(item.name), item.value or "", str(item.knowledge))
                for item in self.values
            ),
            self.location.position,
            self.location.internal_position,
        )

    def as_report(self):
        return {
            "source": str(self.source),
            "fields": [item.as_report() for item in self.values],
            "location": self.location.as_report(),
            "conflicts": [
                {"field": item[0], "note": item[1]}
                for item in self.conflicts
            ],
        }


@dataclass(frozen=True, slots=True)
class ErrorParseLimits:
    """Bounds for parsing one error input."""

    max_bytes: int = 65536
    max_characters: int = 65536
    max_lines: int = 256
    max_field_bytes: int = 8192
    max_fields: int = 13
    max_identifiers: int = 16
    max_work: int = 100000
    #: When true, values after ``Key (...) =`` in DETAIL are redacted. It is
    #: conservative: it removes the literal value a duplicate-key report
    #: echoes, not every possible secret. Set false to preserve raw text.
    minimize_detail_values: bool = True

    def __post_init__(self):
        if type(self.minimize_detail_values) is not bool:
            raise ErrorV2Error("Invalid minimize_detail_values flag")

        for name in (
            "max_bytes", "max_characters", "max_lines", "max_field_bytes",
            "max_fields", "max_identifiers", "max_work",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise ErrorV2Error(f"Invalid parse limit: {name}")

        if self.max_bytes < 1 or self.max_fields < 1:
            raise ErrorV2Error("Parse limits must be positive")


@dataclass(frozen=True, slots=True)
class ErrorParseCoverage:
    """Whether the parse examined the whole input."""

    complete: bool
    reasons: tuple[str, ...] = ()
    bytes_read: int = 0
    lines_read: int = 0

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise ErrorV2Error("Invalid parse completeness")

        if self.complete and self.reasons:
            raise ErrorV2Error("Complete parse cannot carry a reason")

        if not self.complete and not self.reasons:
            raise ErrorV2Error("Incomplete parse requires a reason")

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "bytes_read": self.bytes_read,
            "lines_read": self.lines_read,
        }


@dataclass(frozen=True, slots=True)
class ErrorParseReport:
    """The Core 01 result envelope."""

    record: ErrorRecord | None
    coverage: ErrorParseCoverage
    limitations: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.record is not None and not isinstance(
            self.record, ErrorRecord
        ):
            raise ErrorV2Error("ErrorRecord required")

        if not isinstance(self.coverage, ErrorParseCoverage):
            raise ErrorV2Error("ErrorParseCoverage required")

    def to_payload(self):
        return {
            "core": "error_parsing",
            "record": None if self.record is None else self.record.as_report(),
            "coverage": self.coverage.as_report(),
            "limitations": list(self.limitations),
            "resources": dict(self.resources),
            "sql_executed": False,
            "database_modified": False,
        }


__all__ = [
    "FIELD_ORDER",
    "ErrorField",
    "ErrorKnowledge",
    "ErrorLocation",
    "ErrorParseCoverage",
    "ErrorParseLimits",
    "ErrorParseReport",
    "ErrorRecord",
    "ErrorSeverity",
    "ErrorSource",
    "TypedValue",
]
