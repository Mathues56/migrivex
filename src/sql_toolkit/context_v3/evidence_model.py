"""Evidence contracts for Context Optimizer V3, Core 06.

Core 06 answers four questions about the earlier cores' output:

1. Which evidence exists, with which provenance?
2. Which evidence survived selection, and which did not?
3. Does a requirement's *association* with a unit mean the requirement was
   actually *satisfied*?
4. Where, between the request and the final context, did information stop
   being available?

The answer to (3) is the important one: a category link is not proof. A
requirement is satisfied only when a unit carrying the fact it needs is
present, and the fact is declared with enough specificity to establish it.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .limits import TaskV3Error


class EvidenceKnowledge(StrEnum):
    """How strongly one evidence record supports its claim."""

    DIRECT_STATIC = "direct_static_evidence"
    DERIVED = "derived_from_declared_facts"
    INFERRED = "inferred"
    UNKNOWN = "unknown"
    UNAVAILABLE = "unavailable"


class RequirementStatus(StrEnum):
    """Outcome of checking one requirement against the selected context."""

    SATISFIED = "satisfied_within_model"
    PARTIAL = "partially_satisfied"
    UNSATISFIED = "unsatisfied"
    AMBIGUOUS = "ambiguous"
    UNSUPPORTED = "unsupported"
    NOT_APPLICABLE = "not_applicable"
    NOT_VERIFIED = "not_verified"


class CoverageState(StrEnum):
    COMPLETE = "complete_within_model"
    PARTIAL = "partial"
    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"
    NOT_RUN = "not_run"
    NOT_APPLICABLE = "not_applicable"


class Stage(StrEnum):
    """Where information stopped being available."""

    TASK = "task_intelligence"
    RANKING = "relevance_ranking"
    EXPANSION = "context_graph"
    COMPRESSION = "semantic_compression"
    BUDGET = "token_budget"
    EVIDENCE = "evidence_preservation"


class LossKind(StrEnum):
    SOURCE_UNAVAILABLE = "source_unavailable"
    RETRIEVAL_OMISSION = "retrieval_omission"
    EXPANSION_OMISSION = "expansion_omission"
    REPRESENTATION_OMISSION = "representation_omission"
    BUDGET_OMISSION = "budget_omission"
    MANDATORY_EVIDENCE_MISSING = "mandatory_evidence_missing"
    BROKEN_REFERENCE = "broken_reference"
    AMBIGUOUS_IDENTITY = "ambiguous_identity"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    UNSUPPORTED_FACT = "unsupported_fact"
    COVERAGE_INCOMPLETE = "coverage_incomplete"
    RESOURCE_LIMIT = "resource_limit"


#: Stage a loss belongs to, by kind. A loss is recorded at the stage where it
#: actually happened, never at every stage.
_LOSS_STAGE = {
    LossKind.SOURCE_UNAVAILABLE: Stage.TASK,
    LossKind.RETRIEVAL_OMISSION: Stage.RANKING,
    LossKind.EXPANSION_OMISSION: Stage.EXPANSION,
    LossKind.REPRESENTATION_OMISSION: Stage.COMPRESSION,
    LossKind.BUDGET_OMISSION: Stage.BUDGET,
    LossKind.MANDATORY_EVIDENCE_MISSING: Stage.EVIDENCE,
    LossKind.BROKEN_REFERENCE: Stage.EVIDENCE,
    LossKind.AMBIGUOUS_IDENTITY: Stage.EVIDENCE,
    LossKind.CONFLICTING_EVIDENCE: Stage.EVIDENCE,
    LossKind.UNSUPPORTED_FACT: Stage.EVIDENCE,
    LossKind.COVERAGE_INCOMPLETE: Stage.EVIDENCE,
    LossKind.RESOURCE_LIMIT: Stage.EVIDENCE,
}


@dataclass(frozen=True, slots=True)
class EvidenceIdentity:
    """Identity of one evidence site, distinct from the object identity."""

    file: str
    line: int
    column: int
    statement_kind: str | None = None
    offset: int | None = None
    engine: str = "unknown"

    def __post_init__(self):
        if not isinstance(self.file, str) or not self.file:
            raise TaskV3Error("Evidence file required")

        for name in ("line", "column"):
            value = getattr(self, name)

            if type(value) is not int or value < 1:
                raise TaskV3Error(f"Invalid evidence {name}")

        if self.offset is not None and (
            type(self.offset) is not int or self.offset < 0
        ):
            raise TaskV3Error("Invalid evidence offset")

        if not isinstance(self.engine, str) or not self.engine:
            raise TaskV3Error("Evidence engine required")

    def key(self):
        return (self.file, self.line, self.column, self.engine)

    def as_report(self):
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "statement_kind": self.statement_kind,
            "offset": self.offset,
            "engine": self.engine,
        }


@dataclass(frozen=True, slots=True)
class EvidenceSource:
    """Origin engine and whether the record is historical or candidate."""

    engine: str
    relation: str | None = None
    historical: bool = True
    rule_id: str | None = None

    def __post_init__(self):
        if not isinstance(self.engine, str) or not self.engine:
            raise TaskV3Error("Evidence source engine required")

        if self.relation is not None and (
            not isinstance(self.relation, str) or not self.relation
        ):
            raise TaskV3Error("Invalid evidence source relation")

        if type(self.historical) is not bool:
            raise TaskV3Error("Invalid evidence historical flag")

        if self.rule_id is not None and (
            not isinstance(self.rule_id, str) or not self.rule_id
        ):
            raise TaskV3Error("Invalid evidence rule id")

    def as_report(self):
        return {
            "engine": self.engine,
            "relation": self.relation,
            "historical": self.historical,
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class EvidenceRecord:
    """One evidence site, attached to one object identity."""

    identity_key: tuple
    evidence: tuple[EvidenceIdentity, ...]
    source: EvidenceSource
    knowledge: EvidenceKnowledge
    limitations: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.identity_key, tuple):
            raise TaskV3Error("Evidence identity key required")

        if not isinstance(self.evidence, tuple) or not all(
            isinstance(item, EvidenceIdentity) for item in self.evidence
        ):
            raise TaskV3Error("Invalid evidence records")

        if not isinstance(self.source, EvidenceSource):
            raise TaskV3Error("EvidenceSource required")

        if not isinstance(self.knowledge, EvidenceKnowledge):
            raise TaskV3Error("EvidenceKnowledge required")

        if not isinstance(self.limitations, tuple) or not all(
            isinstance(item, str) and item for item in self.limitations
        ):
            raise TaskV3Error("Invalid evidence limitations")

    def key(self):
        return (
            self.identity_key,
            tuple(item.key() for item in self.evidence),
            self.source.engine,
            self.knowledge.value,
        )

    def as_report(self):
        return {
            "identity_key": list(self.identity_key),
            "evidence": [item.as_report() for item in self.evidence],
            "source": self.source.as_report(),
            "knowledge": str(self.knowledge),
            "limitations": list(self.limitations),
        }


@dataclass(frozen=True, slots=True)
class EvidenceValidation:
    """Result of validating one reference against the registry."""

    reference: tuple
    resolved: bool
    reason: str
    resolved_key: tuple | None = None

    def __post_init__(self):
        if not isinstance(self.reference, tuple):
            raise TaskV3Error("Validation reference required")

        if type(self.resolved) is not bool:
            raise TaskV3Error("Invalid validation resolved flag")

        if not isinstance(self.reason, str) or not self.reason:
            raise TaskV3Error("Validation reason required")

    def as_report(self):
        return {
            "reference": list(self.reference),
            "resolved": self.resolved,
            "reason": self.reason,
            "resolved_key": (
                None if self.resolved_key is None
                else list(self.resolved_key)
            ),
        }


@dataclass(frozen=True, slots=True)
class EvidenceRequirement:
    """One requirement checked against the selected context."""

    requirement_id: str
    category: str
    priority: str
    status: RequirementStatus
    reason: str
    supporting_units: tuple = ()
    missing_facts: tuple[str, ...] = ()

    def __post_init__(self):
        for name in ("requirement_id", "category", "priority", "reason"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise TaskV3Error(f"Requirement {name} required")

        if not isinstance(self.status, RequirementStatus):
            raise TaskV3Error("RequirementStatus required")

        for name in ("supporting_units", "missing_facts"):
            if not isinstance(getattr(self, name), tuple):
                raise TaskV3Error(f"{name} must be immutable")

    def as_report(self):
        return {
            "requirement_id": self.requirement_id,
            "category": self.category,
            "priority": self.priority,
            "status": str(self.status),
            "reason": self.reason,
            "supporting_units": [list(key) for key in self.supporting_units],
            "missing_facts": list(self.missing_facts),
        }


@dataclass(frozen=True, slots=True)
class EvidenceLoss:
    """One loss, recorded at the stage where it happened."""

    identity_key: tuple | None
    kind: LossKind
    stage: Stage
    reason: str
    requirement_id: str | None = None
    consequence: str = ""

    def __post_init__(self):
        if self.identity_key is not None and not isinstance(
            self.identity_key, tuple
        ):
            raise TaskV3Error("Loss identity key must be a tuple")

        if not isinstance(self.kind, LossKind):
            raise TaskV3Error("LossKind required")

        if not isinstance(self.stage, Stage):
            raise TaskV3Error("Stage required")

        if not isinstance(self.reason, str) or not self.reason:
            raise TaskV3Error("Loss reason required")

        if self.requirement_id is not None and (
            not isinstance(self.requirement_id, str)
            or not self.requirement_id
        ):
            raise TaskV3Error("Invalid loss requirement id")

    def key(self):
        return (self.identity_key, self.kind, self.stage, self.reason)

    def as_report(self):
        return {
            "identity_key": (
                None if self.identity_key is None
                else list(self.identity_key)
            ),
            "kind": str(self.kind),
            "stage": str(self.stage),
            "reason": self.reason,
            "requirement_id": self.requirement_id,
            "consequence": self.consequence,
        }


@dataclass(frozen=True, slots=True)
class EvidenceConflict:
    """Two facts that disagree, kept together rather than resolved.

    A conflict is established by **two values** for one single-valued
    attribute. The origins list where those values came from; one engine that
    declared both across two migrations is a valid, single origin — the
    provenance is not invented to reach a count.
    """

    identity_key: tuple
    attribute: str
    values: tuple[str, ...]
    origins: tuple[str, ...]

    def __post_init__(self):
        if not isinstance(self.identity_key, tuple):
            raise TaskV3Error("Conflict identity key required")

        if not isinstance(self.attribute, str) or not self.attribute:
            raise TaskV3Error("Conflict attribute required")

        if not isinstance(self.values, tuple) or len(self.values) < 2:
            raise TaskV3Error("Conflict values needs at least two")

        if not isinstance(self.origins, tuple) or not self.origins:
            raise TaskV3Error("Conflict origin required")

    def as_report(self):
        return {
            "identity_key": list(self.identity_key),
            "attribute": self.attribute,
            "values": list(self.values),
            "origins": list(self.origins),
        }


@dataclass(frozen=True, slots=True)
class EvidenceCoverage:
    """Coverage of one dimension, kept separate from every other."""

    dimension: str
    state: CoverageState
    reasons: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.dimension, str) or not self.dimension:
            raise TaskV3Error("Coverage dimension required")

        if not isinstance(self.state, CoverageState):
            raise TaskV3Error("CoverageState required")

        if not isinstance(self.reasons, tuple) or not all(
            isinstance(item, str) and item for item in self.reasons
        ):
            raise TaskV3Error("Invalid coverage reasons")

        if self.state is CoverageState.COMPLETE and self.reasons:
            raise TaskV3Error("Complete coverage cannot carry a reason")

        if (
            self.state is not CoverageState.COMPLETE
            and not self.reasons
            and self.state is not CoverageState.NOT_RUN
            and self.state is not CoverageState.NOT_APPLICABLE
        ):
            raise TaskV3Error("Incomplete coverage requires a reason")

    def as_report(self):
        return {
            "dimension": self.dimension,
            "state": str(self.state),
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True, slots=True)
class EvidenceLimits:
    """One shared admission budget for the whole verification run."""

    max_evidence: int = 20000
    max_records: int = 20000
    max_references: int = 20000
    max_identities: int = 20000
    max_facts: int = 100000
    max_requirements: int = 200
    max_comparisons: int = 200000
    max_conflicts: int = 2000
    max_losses: int = 2000
    max_decisions: int = 20000
    max_bytes: int = 1_048_576
    max_results: int = 200
    max_work: int = 1_000_000

    def __post_init__(self):
        for name in (
            "max_evidence", "max_records", "max_references",
            "max_identities", "max_facts", "max_requirements",
            "max_comparisons", "max_conflicts", "max_losses",
            "max_decisions", "max_bytes", "max_results", "max_work",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid evidence limit: {name}")

        if self.max_results < 1:
            raise TaskV3Error("Evidence result limit must be positive")


@dataclass(frozen=True, slots=True)
class EvidenceReport:
    """The Core 06 result envelope."""

    records: tuple[EvidenceRecord, ...]
    requirements: tuple[EvidenceRequirement, ...]
    losses: tuple[EvidenceLoss, ...]
    conflicts: tuple[EvidenceConflict, ...]
    coverage: tuple[EvidenceCoverage, ...]
    validations: tuple[EvidenceValidation, ...] = ()
    original_evidence: int = 0
    preserved_evidence: int = 0
    omitted_evidence: int = 0
    unavailable_evidence: int = 0
    metrics: dict = field(default_factory=dict)
    resources: dict = field(default_factory=dict)
    limitations: tuple[str, ...] = ()
    duration_ms: int = 0
    task_intents: tuple[str, ...] = ()

    def __post_init__(self):
        for name, kind in (
            ("records", EvidenceRecord),
            ("requirements", EvidenceRequirement),
            ("losses", EvidenceLoss),
            ("conflicts", EvidenceConflict),
            ("coverage", EvidenceCoverage),
            ("validations", EvidenceValidation),
            ("limitations", str),
        ):
            value = getattr(self, name)

            if not isinstance(value, tuple) or not all(
                isinstance(item, kind) for item in value
            ):
                raise TaskV3Error(f"Invalid {name}")

        for name in (
            "original_evidence", "preserved_evidence", "omitted_evidence",
            "unavailable_evidence",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid {name}")

        for name in ("metrics", "resources"):
            if not isinstance(getattr(self, name), dict):
                raise TaskV3Error(f"{name} must be a mapping")

        if type(self.duration_ms) is not int or self.duration_ms < 0:
            raise TaskV3Error("Invalid duration")

    def to_payload(self):
        return {
            "engine": "context_optimizer_v3",
            "core": "evidence_preservation",
            "scope": "evidence_integrity_report",
            "task_intents": list(self.task_intents),
            "records": [item.as_report() for item in self.records],
            "requirements": [
                item.as_report() for item in self.requirements
            ],
            "losses": [item.as_report() for item in self.losses],
            "conflicts": [item.as_report() for item in self.conflicts],
            "coverage": [item.as_report() for item in self.coverage],
            "validations": [item.as_report() for item in self.validations],
            "original_evidence": self.original_evidence,
            "preserved_evidence": self.preserved_evidence,
            "omitted_evidence": self.omitted_evidence,
            "unavailable_evidence": self.unavailable_evidence,
            "metrics": self.metrics,
            "resources": self.resources,
            "limitations": list(self.limitations),
            "duration_ms": self.duration_ms,
            "context_selected": False,
            "compression_applied": True,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
        }


def loss_stage(kind):
    """The stage a loss kind belongs to, by the documented mapping."""

    return _LOSS_STAGE[kind]


__all__ = [
    "CoverageState",
    "EvidenceConflict",
    "EvidenceCoverage",
    "EvidenceIdentity",
    "EvidenceKnowledge",
    "EvidenceLimits",
    "EvidenceLoss",
    "EvidenceRecord",
    "EvidenceReport",
    "EvidenceRequirement",
    "EvidenceSource",
    "EvidenceValidation",
    "LossKind",
    "RequirementStatus",
    "Stage",
    "loss_stage",
]
