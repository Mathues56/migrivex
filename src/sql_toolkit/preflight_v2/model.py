"""Immutable contracts for historical migration state reconstruction.

Every type here is frozen and hashable. A value describes a *declared*
state read from migration text only; nothing in this module implies the
state of a running database. ``schema is None`` means "the schema was not
stated", which is deliberately different from an explicit ``public``.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class MigrationV2Error(ValueError):
    """A migration-state operation could not be performed."""


class SupportState(StrEnum):
    """How completely one declaration was understood."""

    SUPPORTED = "supported"
    PARTIAL = "partial"
    UNSUPPORTED = "unsupported"


class DomainState(StrEnum):
    """Whether a structural domain is reliably known.

    ``KNOWN`` means every declaration touching the domain was understood.
    ``UNKNOWN`` means unsupported input in that domain may have changed it,
    so the domain can no longer be reported as if the history were whole.
    """

    KNOWN = "known"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ObjectIdentity:
    """A declared object identity, independent of any live catalog.

    ``schema is None`` means "not stated"; it is not ``public``.
    ``quoted`` records that at least one identifier part was quoted, so a
    case-sensitive or unusual name is never folded into a plain one.
    """

    kind: str
    schema: str | None
    name: str
    generation: int = 1
    quoted: bool = False

    def __post_init__(self):
        if not isinstance(self.kind, str) or not self.kind.strip():
            raise MigrationV2Error("Object kind required")

        if not isinstance(self.name, str) or not self.name:
            raise MigrationV2Error("Object name required")

        if self.schema is not None and (
            not isinstance(self.schema, str) or not self.schema
        ):
            raise MigrationV2Error("Invalid schema")

        if type(self.generation) is not int or self.generation < 1:
            raise MigrationV2Error("Invalid generation")

        if not isinstance(self.quoted, bool):
            raise MigrationV2Error("Invalid quoted flag")

    def with_generation(self, generation):
        if type(generation) is not int or generation < 1:
            raise MigrationV2Error("Invalid generation")

        return ObjectIdentity(
            kind=self.kind,
            schema=self.schema,
            name=self.name,
            generation=generation,
            quoted=self.quoted,
        )

    def qualify(self, schema):
        """Return this identity with an explicit schema."""

        return ObjectIdentity(
            kind=self.kind,
            schema=schema,
            name=self.name,
            generation=self.generation,
            quoted=self.quoted,
        )

    def qualified_name(self):
        if self.schema is None:
            return self.name

        return f"{self.schema}.{self.name}"

    def label(self):
        return f"{self.kind}:{self.qualified_name()}"


@dataclass(frozen=True, slots=True)
class StructuralEvidence:
    """Where a declaration was found."""

    file: str
    line: int
    column: int
    offset: int
    statement_type: str
    detail: str = ""

    def __post_init__(self):
        if not isinstance(self.file, str) or not self.file:
            raise MigrationV2Error("Evidence file required")

        if not isinstance(self.statement_type, str) or (
            not self.statement_type
        ):
            raise MigrationV2Error("Evidence statement type required")

        if type(self.line) is not int or self.line < 1:
            raise MigrationV2Error("Invalid evidence line")

        if type(self.column) is not int or self.column < 1:
            raise MigrationV2Error("Invalid evidence column")

        if type(self.offset) is not int or self.offset < 0:
            raise MigrationV2Error("Invalid evidence offset")

        if not isinstance(self.detail, str):
            raise MigrationV2Error("Invalid evidence detail")


@dataclass(frozen=True, slots=True)
class TypeReference:
    """A declared column type with its modifiers and array bounds."""

    names: tuple[str, ...]
    modifiers: tuple[str, ...] = ()
    array_bounds: tuple[int, ...] = ()

    def __post_init__(self):
        if not isinstance(self.names, tuple) or not self.names:
            raise MigrationV2Error("Type name required")

        if not all(isinstance(part, str) and part for part in self.names):
            raise MigrationV2Error("Invalid type name")

        if not isinstance(self.modifiers, tuple):
            raise MigrationV2Error("Type modifiers must be immutable")

        if not isinstance(self.array_bounds, tuple):
            raise MigrationV2Error("Array bounds must be immutable")

    def label(self):
        text = ".".join(self.names)

        if self.modifiers:
            text = f"{text}({','.join(self.modifiers)})"

        for _ in self.array_bounds:
            text += "[]"

        return text


@dataclass(frozen=True, slots=True)
class ColumnState:
    name: str
    type: TypeReference | None
    not_null: bool | None = None
    default: str | None = None
    constraint_coverage: SupportState = SupportState.SUPPORTED
    evidence: StructuralEvidence | None = None

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise MigrationV2Error("Column name required")

        if self.type is not None and not isinstance(
            self.type, TypeReference
        ):
            raise MigrationV2Error("Invalid column type")

        if self.not_null is not None and type(self.not_null) is not bool:
            raise MigrationV2Error("Invalid not_null state")

        if self.default is not None and not isinstance(self.default, str):
            raise MigrationV2Error("Invalid default")

        if not isinstance(self.constraint_coverage, SupportState):
            raise MigrationV2Error("Invalid constraint coverage")


@dataclass(frozen=True, slots=True)
class TableState:
    identity: ObjectIdentity
    columns: tuple[ColumnState, ...] = ()
    evidence: StructuralEvidence | None = None
    active: bool = True

    def __post_init__(self):
        if not isinstance(self.identity, ObjectIdentity):
            raise MigrationV2Error("Table identity required")

        if self.identity.kind != "table":
            raise MigrationV2Error("Table identity must be a table")

        if not isinstance(self.columns, tuple):
            raise MigrationV2Error("Columns must be immutable")

        if not all(isinstance(item, ColumnState) for item in self.columns):
            raise MigrationV2Error("Invalid columns")

        if not isinstance(self.active, bool):
            raise MigrationV2Error("Invalid active flag")

    def column(self, name):
        for column in self.columns:
            if column.name == name:
                return column

        return None

    def with_column(self, column):
        if not isinstance(column, ColumnState):
            raise MigrationV2Error("ColumnState required")

        replaced = False
        result = []

        for current in self.columns:
            if current.name == column.name:
                result.append(column)
                replaced = True
            else:
                result.append(current)

        if not replaced:
            result.append(column)

        return _replace_table(self, columns=tuple(result))

    def without_column(self, name):
        remaining = tuple(
            column for column in self.columns
            if column.name != name
        )

        return _replace_table(self, columns=remaining)


def _replace_table(table, **changes):
    return TableState(
        identity=table.identity,
        columns=changes.get("columns", table.columns),
        evidence=changes.get("evidence", table.evidence),
        active=changes.get("active", table.active),
    )


@dataclass(frozen=True, slots=True)
class SchemaState:
    """The declared structural state for one analyzed project."""

    tables: tuple[TableState, ...] = ()
    schemas: tuple[str, ...] = ()
    coverage: dict = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.tables, tuple):
            raise MigrationV2Error("Tables must be immutable")

        if not all(isinstance(item, TableState) for item in self.tables):
            raise MigrationV2Error("Invalid tables")

        if not isinstance(self.schemas, tuple):
            raise MigrationV2Error("Schemas must be immutable")

    @property
    def active_tables(self):
        return tuple(table for table in self.tables if table.active)

    def table(self, identity):
        for table in self.tables:
            if (
                table.identity.schema == identity.schema
                and table.identity.name == identity.name
            ):
                return table

        return None


@dataclass(frozen=True, slots=True)
class StructuralTransition:
    """One historical change and the state it moved between."""

    operation: str
    identity: ObjectIdentity
    before: object
    after: object
    evidence: StructuralEvidence
    position: int
    coverage: SupportState = SupportState.SUPPORTED

    def __post_init__(self):
        if not isinstance(self.operation, str) or not self.operation:
            raise MigrationV2Error("Transition operation required")

        if not isinstance(self.identity, ObjectIdentity):
            raise MigrationV2Error("Transition identity required")

        if not isinstance(self.evidence, StructuralEvidence):
            raise MigrationV2Error("Transition evidence required")

        if type(self.position) is not int or self.position < 0:
            raise MigrationV2Error("Invalid transition position")

        if not isinstance(self.coverage, SupportState):
            raise MigrationV2Error("Invalid transition coverage")


@dataclass(frozen=True, slots=True)
class CoverageState:
    """Explicit statement of what the reconstruction does and does not know."""

    complete: bool
    reasons: tuple[str, ...] = ()
    domains: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise MigrationV2Error("Invalid coverage completeness")

        if not isinstance(self.reasons, tuple):
            raise MigrationV2Error("Reasons must be immutable")

        if not all(isinstance(item, str) for item in self.reasons):
            raise MigrationV2Error("Invalid reasons")

    def domain_unknown(self, name):
        for domain, state in self.domains:
            if domain == name:
                return state == DomainState.UNKNOWN

        return False

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "domains": [
                {"domain": domain, "state": str(state)}
                for domain, state in self.domains
            ],
        }


@dataclass(frozen=True, slots=True)
class MigrationStateReport:
    """Result of proposing one candidate migration over a history."""

    historical_state: SchemaState
    proposed_state: SchemaState
    transitions: tuple[StructuralTransition, ...] = ()
    coverage: CoverageState | None = None
    resources: dict = field(default_factory=dict)
    candidate_isolated: bool = True
    sql_executed: bool = False
    database_modified: bool = False
    live_database_verified: bool = False
    effective_schema_verified: bool = False

    def __post_init__(self):
        if not isinstance(self.historical_state, SchemaState):
            raise MigrationV2Error("Historical state required")

        if not isinstance(self.proposed_state, SchemaState):
            raise MigrationV2Error("Proposed state required")

        if not isinstance(self.transitions, tuple):
            raise MigrationV2Error("Transitions must be immutable")

        if not all(
            isinstance(item, StructuralTransition)
            for item in self.transitions
        ):
            raise MigrationV2Error("Invalid transitions")

    @property
    def truncated(self):
        return self.coverage is not None and not self.coverage.complete

    def to_payload(self):
        """JSON-ready summary. Never claims live or effective state."""

        return {
            "tool": "sql-toolkit-migration-state",
            "scope": "historical_migrations",
            "candidate_isolated": self.candidate_isolated,
            "historical_tables": len(self.historical_state.tables),
            "proposed_tables": len(self.proposed_state.tables),
            "active_historical_tables": len(
                self.historical_state.active_tables
            ),
            "active_proposed_tables": len(
                self.proposed_state.active_tables
            ),
            "transitions": len(self.transitions),
            "coverage": (
                None
                if self.coverage is None
                else self.coverage.as_report()
            ),
            "resources": self.resources,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
            "effective_schema_verified": False,
        }
