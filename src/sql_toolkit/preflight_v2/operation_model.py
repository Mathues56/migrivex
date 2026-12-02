"""Immutable contracts for semantic operation classification.

An operation record separates four things that must never be conflated:

- what the statement *declares* (``declared_changes``),
- what may *potentially* follow from it (``potential_effects``),
- what the analysis *does not know* (``unknowns``),
- what could not be *recognized* at all (``UNRECOGNIZED`` kind).

Recognition is syntactic. Nothing here proves the statement would succeed,
nor its effect on a live database.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class OperationV2Error(ValueError):
    """An operation value is malformed."""


class OperationCategory(StrEnum):
    """Non-exclusive characteristics of an operation."""

    STRUCTURAL = "structural"
    DESTRUCTIVE = "destructive"
    DATA_MANIPULATION = "data_manipulation"
    CONSTRAINT = "constraint"
    INDEX = "index"
    TRANSACTION = "transaction"
    SECURITY = "security"
    MAINTENANCE = "maintenance"
    UNKNOWN = "unknown"


class OperationKind(StrEnum):
    CREATE_SCHEMA = "CREATE_SCHEMA"
    CREATE_TABLE = "CREATE_TABLE"
    ALTER_TABLE = "ALTER_TABLE"
    DROP_TABLE = "DROP_TABLE"
    ADD_COLUMN = "ADD_COLUMN"
    DROP_COLUMN = "DROP_COLUMN"
    RENAME_COLUMN = "RENAME_COLUMN"
    RENAME_OBJECT = "RENAME_OBJECT"
    ALTER_COLUMN_TYPE = "ALTER_COLUMN_TYPE"
    SET_DEFAULT = "SET_DEFAULT"
    DROP_DEFAULT = "DROP_DEFAULT"
    SET_NOT_NULL = "SET_NOT_NULL"
    DROP_NOT_NULL = "DROP_NOT_NULL"
    INSERT = "INSERT"
    UPDATE = "UPDATE"
    DELETE = "DELETE"
    TRUNCATE = "TRUNCATE"
    ADD_CONSTRAINT = "ADD_CONSTRAINT"
    DROP_CONSTRAINT = "DROP_CONSTRAINT"
    VALIDATE_CONSTRAINT = "VALIDATE_CONSTRAINT"
    CREATE_INDEX = "CREATE_INDEX"
    DROP_INDEX = "DROP_INDEX"
    REINDEX = "REINDEX"
    GRANT = "GRANT"
    REVOKE = "REVOKE"
    CREATE_POLICY = "CREATE_POLICY"
    ALTER_POLICY = "ALTER_POLICY"
    DROP_POLICY = "DROP_POLICY"
    ENABLE_RLS = "ENABLE_RLS"
    DISABLE_RLS = "DISABLE_RLS"
    FORCE_RLS = "FORCE_RLS"
    NO_FORCE_RLS = "NO_FORCE_RLS"
    TRANSACTION_CONTROL = "TRANSACTION_CONTROL"
    LOCK_TABLE = "LOCK_TABLE"
    SET_CONFIG = "SET_CONFIG"
    VACUUM = "VACUUM"
    ANALYZE = "ANALYZE"
    REFRESH_MATERIALIZED_VIEW = "REFRESH_MATERIALIZED_VIEW"
    OTHER_DDL = "OTHER_DDL"
    UNRECOGNIZED = "UNRECOGNIZED"


class KnowledgeLevel(StrEnum):
    """How far the record's meaning is established."""

    RECOGNIZED = "recognized"
    PARTIAL = "partial"
    UNRECOGNIZED = "unrecognized"


class TransactionContext(StrEnum):
    """Where the statement sits, as *declared in the text*.

    None of these assert how a migration runner will execute the file.
    """

    INSIDE_BLOCK = "inside_declared_block"
    OUTSIDE_BLOCK = "outside_declared_block"
    UNKNOWN = "unknown"
    EXTERNAL_REQUIRED = "external_unmodelled"


@dataclass(frozen=True, slots=True)
class OperationEvidence:
    file: str
    line: int
    column: int
    offset: int
    statement_type: str
    statement_index: int

    def __post_init__(self):
        if not isinstance(self.file, str) or not self.file:
            raise OperationV2Error("Evidence file required")

        if not isinstance(self.statement_type, str) or (
            not self.statement_type
        ):
            raise OperationV2Error("Evidence statement type required")

        if type(self.line) is not int or self.line < 1:
            raise OperationV2Error("Invalid evidence line")

        if type(self.column) is not int or self.column < 1:
            raise OperationV2Error("Invalid evidence column")

        if type(self.offset) is not int or self.offset < 0:
            raise OperationV2Error("Invalid evidence offset")

        if type(self.statement_index) is not int or self.statement_index < 0:
            raise OperationV2Error("Invalid statement index")

    def as_report(self):
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "offset": self.offset,
            "statement_type": self.statement_type,
            "statement_index": self.statement_index,
        }


@dataclass(frozen=True, slots=True)
class OperationRecord:
    """One classified operation (or one sub-action of a statement)."""

    kind: OperationKind
    categories: tuple[OperationCategory, ...]
    ast_type: str
    target: str | None
    target_identity: str | None
    declared_changes: tuple[str, ...] = ()
    potential_effects: tuple[str, ...] = ()
    unknowns: tuple[str, ...] = ()
    evidence: OperationEvidence | None = None
    knowledge: KnowledgeLevel = KnowledgeLevel.RECOGNIZED
    transaction: TransactionContext = TransactionContext.UNKNOWN
    postgres_version: int | None = None
    version_dependent: tuple[str, ...] = ()
    #: Declared target type for type-changing operations (Core 04 needs it to
    #: compare against the previous declared type). ``None`` when the
    #: operation does not declare a type or the type was not captured.
    declared_type: str | None = None
    #: ``True`` when the statement supplied an explicit ``USING`` expression.
    explicit_conversion: bool = False
    #: Additional objects the operation also touches (for example the
    #: referenced table of a foreign key, or every relation of a LOCK). Never
    #: invented: only objects the parser named are listed.
    related_targets: tuple[str, ...] = ()
    #: Statement-specific declared flags (``concurrent``, ``full``,
    #: ``not_valid``, ``local``, ``session``). Sorted and deduplicated.
    flags: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.kind, OperationKind):
            raise OperationV2Error("OperationKind required")

        if not isinstance(self.categories, tuple) or not self.categories:
            raise OperationV2Error("At least one category required")

        if not all(
            isinstance(item, OperationCategory)
            for item in self.categories
        ):
            raise OperationV2Error("Invalid category")

        for name in ("declared_changes", "potential_effects", "unknowns",
                     "version_dependent"):
            value = getattr(self, name)

            if not isinstance(value, tuple):
                raise OperationV2Error(f"{name} must be immutable")

            if not all(isinstance(item, str) for item in value):
                raise OperationV2Error(f"Invalid {name}")

        if not isinstance(self.knowledge, KnowledgeLevel):
            raise OperationV2Error("Invalid knowledge level")

        if not isinstance(self.transaction, TransactionContext):
            raise OperationV2Error("Invalid transaction context")

        if self.postgres_version is not None and (
            type(self.postgres_version) is not int
            or self.postgres_version < 100000
        ):
            raise OperationV2Error("Invalid postgres version")

        if self.declared_type is not None and (
            not isinstance(self.declared_type, str) or not self.declared_type
        ):
            raise OperationV2Error("Invalid declared type")

        if type(self.explicit_conversion) is not bool:
            raise OperationV2Error("Invalid explicit conversion flag")

        for name in ("related_targets", "flags"):
            value = getattr(self, name)

            if not isinstance(value, tuple):
                raise OperationV2Error(f"{name} must be immutable")

            if not all(isinstance(item, str) for item in value):
                raise OperationV2Error(f"Invalid {name}")

    def has(self, category):
        return category in self.categories

    def as_report(self):
        return {
            "kind": str(self.kind),
            "categories": [str(item) for item in self.categories],
            "ast_type": self.ast_type,
            "target": self.target,
            "target_identity": self.target_identity,
            "declared_changes": list(self.declared_changes),
            "potential_effects": list(self.potential_effects),
            "unknowns": list(self.unknowns),
            "knowledge": str(self.knowledge),
            "transaction": str(self.transaction),
            "postgres_version": self.postgres_version,
            "version_dependent": list(self.version_dependent),
            "declared_type": self.declared_type,
            "explicit_conversion": self.explicit_conversion,
            "related_targets": list(self.related_targets),
            "flags": list(self.flags),
            "evidence": (
                None if self.evidence is None else self.evidence.as_report()
            ),
        }


@dataclass(frozen=True, slots=True)
class OperationReport:
    operations: tuple[OperationRecord, ...] = ()
    parse_failed: bool = False
    statements_seen: int = 0
    reasons: tuple[str, ...] = ()
    complete: bool = False
    resources: dict = field(default_factory=dict)
    sql_executed: bool = False
    database_modified: bool = False
    live_database_verified: bool = False
    effective_schema_verified: bool = False

    def __post_init__(self):
        if not isinstance(self.operations, tuple):
            raise OperationV2Error("Operations must be immutable")

        if not all(
            isinstance(item, OperationRecord) for item in self.operations
        ):
            raise OperationV2Error("Invalid operations")

        if not isinstance(self.reasons, tuple):
            raise OperationV2Error("Reasons must be immutable")

    def by_kind(self, kind):
        return tuple(item for item in self.operations if item.kind == kind)

    def count(self):
        return len(self.operations)

    def to_payload(self):
        return {
            "tool": "sql-toolkit-operation-intelligence",
            "scope": "historical_migrations",
            "statements_seen": self.statements_seen,
            "operations": [item.as_report() for item in self.operations],
            "parse_failed": self.parse_failed,
            "complete": self.complete,
            "reasons": list(self.reasons),
            "resources": self.resources,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
            "effective_schema_verified": False,
        }


__all__ = [
    "KnowledgeLevel",
    "OperationCategory",
    "OperationEvidence",
    "OperationKind",
    "OperationRecord",
    "OperationReport",
    "OperationV2Error",
    "TransactionContext",
]
