"""Immutable contracts for constraint and index integrity analysis.

Constraints and indexes are represented as *declared* history. Validation
state is what the migration declared (``NOT VALID`` vs validated), never
what a database actually enforced. No orphan rows, physical index state or
index readiness are ever inferred.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class IntegrityV2Error(ValueError):
    """An integrity value is malformed."""


class ConstraintKind(StrEnum):
    PRIMARY_KEY = "PRIMARY_KEY"
    FOREIGN_KEY = "FOREIGN_KEY"
    UNIQUE = "UNIQUE"
    CHECK = "CHECK"
    NOT_NULL = "NOT_NULL"
    EXCLUDE = "EXCLUDE"
    UNKNOWN = "UNKNOWN"


class ValidationState(StrEnum):
    """What the migration declared about existing-row validation."""

    VALID = "valid"
    NOT_VALID = "not_valid"
    VALIDATED_LATER = "validated_later"
    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"


class IntegrityKnowledge(StrEnum):
    KNOWN = "known"
    INFERRED = "inferred"
    INCONCLUSIVE = "inconclusive"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class IntegrityEvidence:
    file: str
    line: int
    column: int
    statement_kind: str | None
    origin: str = "historical"

    def __post_init__(self):
        if not isinstance(self.file, str) or not self.file:
            raise IntegrityV2Error("Evidence file required")

        if type(self.line) is not int or self.line < 1:
            raise IntegrityV2Error("Invalid evidence line")

        if type(self.column) is not int or self.column < 1:
            raise IntegrityV2Error("Invalid evidence column")

        if self.origin not in ("historical", "candidate"):
            raise IntegrityV2Error("Invalid evidence origin")

    def as_report(self):
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "statement_kind": self.statement_kind,
            "origin": self.origin,
        }


@dataclass(frozen=True, slots=True)
class ConstraintState:
    """One declared constraint.

    ``name`` is ``None`` when the migration did not name it: PostgreSQL then
    generates a name, and this model never invents what that name will be.
    """

    kind: ConstraintKind
    schema: str
    table: str
    name: str | None = None
    columns: tuple[str, ...] = ()
    referenced_schema: str | None = None
    referenced_table: str | None = None
    referenced_columns: tuple[str, ...] = ()
    validation: ValidationState = ValidationState.VALID
    deferrable: bool | None = None
    initially_deferred: bool | None = None
    match_type: str | None = None
    on_delete: str | None = None
    on_update: str | None = None
    generation: int = 1
    active: bool = True
    evidence: IntegrityEvidence | None = None
    coverage: str = "supported"

    def __post_init__(self):
        if not isinstance(self.kind, ConstraintKind):
            raise IntegrityV2Error("ConstraintKind required")

        if not isinstance(self.schema, str) or not self.schema:
            raise IntegrityV2Error("Explicit schema required")

        if not isinstance(self.table, str) or not self.table:
            raise IntegrityV2Error("Table required")

        if self.name is not None and (
            not isinstance(self.name, str) or not self.name
        ):
            raise IntegrityV2Error("Invalid constraint name")

        for name in ("columns", "referenced_columns"):
            value = getattr(self, name)

            if not isinstance(value, tuple):
                raise IntegrityV2Error(f"{name} must be immutable")

            if not all(isinstance(item, str) for item in value):
                raise IntegrityV2Error(f"Invalid {name}")

        if self.generation < 1:
            raise IntegrityV2Error("Invalid generation")

    def identity(self):
        """Stable identity string; uses the declared name when present."""

        label = self.name if self.name is not None else "<unnamed>"

        return f"{self.schema}.{self.table}.{label}"

    def as_report(self):
        return {
            "kind": str(self.kind),
            "schema": self.schema,
            "table": self.table,
            "name": self.name,
            "columns": list(self.columns),
            "referenced_schema": self.referenced_schema,
            "referenced_table": self.referenced_table,
            "referenced_columns": list(self.referenced_columns),
            "validation": str(self.validation),
            "deferrable": self.deferrable,
            "initially_deferred": self.initially_deferred,
            "match_type": self.match_type,
            "on_delete": self.on_delete,
            "on_update": self.on_update,
            "generation": self.generation,
            "active": self.active,
            "coverage": self.coverage,
            "evidence": (
                None if self.evidence is None else self.evidence.as_report()
            ),
        }


@dataclass(frozen=True, slots=True)
class IndexState:
    """One declared index."""

    schema: str
    table: str
    name: str | None = None
    columns: tuple[str, ...] = ()
    include_columns: tuple[str, ...] = ()
    method: str | None = None
    unique: bool = False
    partial: bool = False
    expression: bool = False
    generation: int = 1
    active: bool = True
    evidence: IntegrityEvidence | None = None

    def __post_init__(self):
        if not isinstance(self.schema, str) or not self.schema:
            raise IntegrityV2Error("Explicit schema required")

        if not isinstance(self.table, str) or not self.table:
            raise IntegrityV2Error("Table required")

        if self.generation < 1:
            raise IntegrityV2Error("Invalid generation")

    def identity(self):
        label = self.name if self.name is not None else "<unnamed>"

        return f"{self.schema}.{label}"

    def as_report(self):
        return {
            "schema": self.schema,
            "table": self.table,
            "name": self.name,
            "columns": list(self.columns),
            "include_columns": list(self.include_columns),
            "method": self.method,
            "unique": self.unique,
            "partial": self.partial,
            "expression": self.expression,
            "generation": self.generation,
            "active": self.active,
            "evidence": (
                None if self.evidence is None else self.evidence.as_report()
            ),
        }


@dataclass(frozen=True, slots=True)
class IntegrityFinding:
    rule_id: str
    dimension: str
    knowledge: IntegrityKnowledge
    operation_kind: str
    target: str | None
    statement_index: int
    message: str
    conditions: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    evidence: tuple[IntegrityEvidence, ...] = ()

    def __post_init__(self):
        if not isinstance(self.rule_id, str) or not self.rule_id:
            raise IntegrityV2Error("Rule id required")

        if not isinstance(self.conditions, tuple):
            raise IntegrityV2Error("Conditions must be immutable")

    def as_report(self):
        return {
            "rule_id": self.rule_id,
            "dimension": self.dimension,
            "knowledge": str(self.knowledge),
            "operation": self.operation_kind,
            "target": self.target,
            "statement_index": self.statement_index,
            "message": self.message,
            "conditions": list(self.conditions),
            "limitations": list(self.limitations),
            "evidence": [item.as_report() for item in self.evidence],
        }


@dataclass(frozen=True, slots=True)
class IntegrityLimits:
    max_constraints: int = 200000
    max_indexes: int = 200000
    max_columns: int = 200000
    max_relations: int = 200000
    max_operations: int = 20000
    max_comparisons: int = 200000
    max_rules: int = 200000
    max_transitions: int = 200000
    max_evidence: int = 200000
    max_findings: int = 200000
    max_work: int = 500000

    def __post_init__(self):
        for name in (
            "max_constraints", "max_indexes", "max_columns", "max_relations",
            "max_operations", "max_comparisons", "max_rules",
            "max_transitions", "max_evidence", "max_findings", "max_work",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise IntegrityV2Error(f"Invalid limit: {name}")


@dataclass(frozen=True, slots=True)
class IntegrityCoverage:
    complete: bool
    reasons: tuple[str, ...] = ()
    constraints_known: int = 0
    indexes_known: int = 0

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise IntegrityV2Error("Invalid coverage completeness")

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "constraints_known": self.constraints_known,
            "indexes_known": self.indexes_known,
        }


@dataclass(frozen=True, slots=True)
class IntegrityReport:
    constraints: tuple[ConstraintState, ...] = ()
    indexes: tuple[IndexState, ...] = ()
    findings: tuple[IntegrityFinding, ...] = ()
    coverage: IntegrityCoverage | None = None
    resources: dict = field(default_factory=dict)
    skipped_operations: int = 0
    sql_executed: bool = False
    database_modified: bool = False
    data_validated: bool = False
    index_state_observed: bool = False

    def __post_init__(self):
        if not isinstance(self.constraints, tuple):
            raise IntegrityV2Error("Constraints must be immutable")

        if not isinstance(self.indexes, tuple):
            raise IntegrityV2Error("Indexes must be immutable")

        if not isinstance(self.findings, tuple):
            raise IntegrityV2Error("Findings must be immutable")

    @property
    def truncated(self):
        return self.coverage is not None and not self.coverage.complete

    def constraints_for(self, schema, table):
        return tuple(
            item for item in self.constraints
            if item.schema == schema and item.table == table
            and item.active
        )

    def indexes_for(self, schema, table):
        return tuple(
            item for item in self.indexes
            if item.schema == schema and item.table == table
            and item.active
        )

    def to_payload(self):
        return {
            "tool": "sql-toolkit-integrity",
            "scope": "historical_migrations",
            "constraints": [
                item.as_report() for item in self.constraints
            ],
            "indexes": [item.as_report() for item in self.indexes],
            "findings": [item.as_report() for item in self.findings],
            "coverage": (
                None if self.coverage is None
                else self.coverage.as_report()
            ),
            "resources": self.resources,
            "skipped_operations": self.skipped_operations,
            "sql_executed": False,
            "database_modified": False,
            "data_validated": False,
            "index_state_observed": False,
        }


__all__ = [
    "ConstraintKind",
    "ConstraintState",
    "IndexState",
    "IntegrityCoverage",
    "IntegrityEvidence",
    "IntegrityFinding",
    "IntegrityKnowledge",
    "IntegrityLimits",
    "IntegrityReport",
    "IntegrityV2Error",
    "ValidationState",
]
