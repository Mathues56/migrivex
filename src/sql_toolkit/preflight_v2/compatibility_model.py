"""Immutable contracts for structural compatibility analysis.

Compatibility is multi-dimensional. A positive verdict must name the
dimension and the conditions it rests on; there is deliberately no single
global boolean. A conversion PostgreSQL permits never proves that existing
data or external consumers remain compatible.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class CompatibilityV2Error(ValueError):
    """A compatibility value is malformed."""


class CompatibilityDimension(StrEnum):
    """Independent axes along which compatibility is assessed."""

    STRUCTURAL = "structural"
    TYPE_CONVERSION = "type_conversion"
    DATA = "data"
    DEPENDENT_OBJECTS = "dependent_objects"
    EXTERNAL_APPLICATIONS = "external_applications"
    POSTGRES_VERSION = "postgres_version"


class CompatibilityStatus(StrEnum):
    """The conclusion for one dimension. None of these asserts safety."""

    COMPATIBLE_WITHIN_MODEL = "compatible_within_model"
    POTENTIALLY_INCOMPATIBLE = "potentially_incompatible"
    DECLARED_CONTRACT_CHANGED = "declared_contract_changed"
    EXPLICIT_CONVERSION_REQUIRED = "explicit_conversion_required"
    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"
    NOT_APPLICABLE = "not_applicable"


class CompatibilityKnowledge(StrEnum):
    KNOWN = "known"
    INFERRED = "inferred"
    INCONCLUSIVE = "inconclusive"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class CompatibilityEvidence:
    """Where a compatibility judgment's input came from."""

    file: str
    line: int
    column: int
    statement_kind: str | None
    origin: str = "historical"

    def __post_init__(self):
        if not isinstance(self.file, str) or not self.file:
            raise CompatibilityV2Error("Evidence file required")

        if type(self.line) is not int or self.line < 1:
            raise CompatibilityV2Error("Invalid evidence line")

        if type(self.column) is not int or self.column < 1:
            raise CompatibilityV2Error("Invalid evidence column")

        if self.origin not in ("historical", "candidate"):
            raise CompatibilityV2Error("Invalid evidence origin")

    def as_report(self):
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "statement_kind": self.statement_kind,
            "origin": self.origin,
        }


@dataclass(frozen=True, slots=True)
class TypeCompatibility:
    """The relationship between a previous and a proposed declared type."""

    previous: str | None
    proposed: str | None
    family: str
    status: CompatibilityStatus
    knowledge: CompatibilityKnowledge
    changes: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()
    #: ``True`` when PostgreSQL would require an explicit ``USING`` cast for
    #: an assignment conversion (documented behaviour only).
    explicit_conversion_required: bool = False
    #: ``True`` only when the change can be metadata-only *within the model*
    #: (for example int4 -> int8 widening). Never a data guarantee.
    capacity_preserved: bool = False
    unknowns: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.status, CompatibilityStatus):
            raise CompatibilityV2Error("Invalid compatibility status")

        if not isinstance(self.knowledge, CompatibilityKnowledge):
            raise CompatibilityV2Error("Invalid compatibility knowledge")

        for name in ("changes", "conditions", "unknowns"):
            value = getattr(self, name)

            if not isinstance(value, tuple):
                raise CompatibilityV2Error(f"{name} must be immutable")

    def as_report(self):
        return {
            "previous": self.previous,
            "proposed": self.proposed,
            "family": self.family,
            "status": str(self.status),
            "knowledge": str(self.knowledge),
            "changes": list(self.changes),
            "conditions": list(self.conditions),
            "explicit_conversion_required":
                self.explicit_conversion_required,
            "capacity_preserved": self.capacity_preserved,
            "unknowns": list(self.unknowns),
        }


@dataclass(frozen=True, slots=True)
class CompatibilityFinding:
    """One rule outcome for one operation on one dimension."""

    rule_id: str
    dimension: CompatibilityDimension
    status: CompatibilityStatus
    knowledge: CompatibilityKnowledge
    operation_kind: str
    target: str | None
    statement_index: int
    message: str
    conditions: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    evidence: tuple[CompatibilityEvidence, ...] = ()
    type_compatibility: TypeCompatibility | None = None

    def __post_init__(self):
        if not isinstance(self.rule_id, str) or not self.rule_id:
            raise CompatibilityV2Error("Rule id required")

        if not isinstance(self.dimension, CompatibilityDimension):
            raise CompatibilityV2Error("Invalid dimension")

        if not isinstance(self.status, CompatibilityStatus):
            raise CompatibilityV2Error("Invalid status")

        for name in ("conditions", "limitations", "evidence"):
            if not isinstance(getattr(self, name), tuple):
                raise CompatibilityV2Error(f"{name} must be immutable")

    def as_report(self):
        return {
            "rule_id": self.rule_id,
            "dimension": str(self.dimension),
            "status": str(self.status),
            "knowledge": str(self.knowledge),
            "operation": self.operation_kind,
            "target": self.target,
            "statement_index": self.statement_index,
            "message": self.message,
            "conditions": list(self.conditions),
            "limitations": list(self.limitations),
            "evidence": [item.as_report() for item in self.evidence],
            "type_compatibility": (
                None if self.type_compatibility is None
                else self.type_compatibility.as_report()
            ),
        }


@dataclass(frozen=True, slots=True)
class CompatibilityLimits:
    max_operations: int = 20000
    max_comparisons: int = 50000
    max_rules: int = 200000
    max_evidence: int = 200000
    max_findings: int = 100000
    max_work: int = 500000

    def __post_init__(self):
        for name in (
            "max_operations", "max_comparisons", "max_rules",
            "max_evidence", "max_findings", "max_work",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise CompatibilityV2Error(f"Invalid limit: {name}")


@dataclass(frozen=True, slots=True)
class CompatibilityCoverage:
    complete: bool
    reasons: tuple[str, ...] = ()
    operations_examined: int = 0

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise CompatibilityV2Error("Invalid coverage completeness")

        if not isinstance(self.reasons, tuple):
            raise CompatibilityV2Error("Reasons must be immutable")

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "operations_examined": self.operations_examined,
        }


@dataclass(frozen=True, slots=True)
class CompatibilityReport:
    findings: tuple[CompatibilityFinding, ...] = ()
    coverage: CompatibilityCoverage | None = None
    resources: dict = field(default_factory=dict)
    skipped_operations: int = 0
    historical_state_unknown: bool = False
    sql_executed: bool = False
    database_modified: bool = False
    live_database_verified: bool = False
    effective_schema_verified: bool = False

    def __post_init__(self):
        if not isinstance(self.findings, tuple):
            raise CompatibilityV2Error("Findings must be immutable")

        if not all(
            isinstance(item, CompatibilityFinding)
            for item in self.findings
        ):
            raise CompatibilityV2Error("Invalid findings")

    @property
    def truncated(self):
        return self.coverage is not None and not self.coverage.complete

    def by_dimension(self, dimension):
        return tuple(
            item for item in self.findings
            if item.dimension == dimension
        )

    def has_incompatibility(self):
        """True only when a finding is not clearly compatible."""

        return any(
            item.status not in (
                CompatibilityStatus.COMPATIBLE_WITHIN_MODEL,
                CompatibilityStatus.NOT_APPLICABLE,
            )
            for item in self.findings
        )

    def to_payload(self):
        return {
            "tool": "sql-toolkit-compatibility",
            "scope": "historical_migrations",
            "findings": [item.as_report() for item in self.findings],
            "coverage": (
                None if self.coverage is None
                else self.coverage.as_report()
            ),
            "resources": self.resources,
            "skipped_operations": self.skipped_operations,
            "historical_state_unknown": self.historical_state_unknown,
            "same_schema_verified": False,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
            "effective_schema_verified": False,
        }


__all__ = [
    "CompatibilityCoverage",
    "CompatibilityDimension",
    "CompatibilityEvidence",
    "CompatibilityFinding",
    "CompatibilityKnowledge",
    "CompatibilityLimits",
    "CompatibilityReport",
    "CompatibilityStatus",
    "CompatibilityV2Error",
    "TypeCompatibility",
]
