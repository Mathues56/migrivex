"""Evidence Validation contracts (Engine 06, Core 06).

This core does not produce new evidence. It checks the evidence produced by
Cores 01-05 for internal consistency: references resolve, identities agree,
a hypothesis is not contradicted by its own cited evidence, and finished
stages are not presented as complete when they were partial.

Each dimension reports its own state; a single "valid / invalid" verdict is
never produced.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .limits import ErrorV2Error


class EvidenceState(StrEnum):
    """Per-dimension validation state."""

    COMPLETE_WITHIN_MODEL = "complete_within_model"
    PARTIAL = "partial"
    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"
    NOT_RUN = "not_run"
    NOT_APPLICABLE = "not_applicable"


class EvidenceFindingKind(StrEnum):
    """Kinds of consistency defect a validator can raise."""

    BROKEN_REFERENCE = "broken_reference"
    INCOMPATIBLE_IDENTITY = "incompatible_identity"
    CONTRADICTORY_EVIDENCE = "contradictory_evidence"
    COVERAGE_OVERCLAIM = "coverage_overclaim"
    UNRESOLVED_IDENTITY = "unresolved_identity"
    MISSING_STAGE = "missing_stage"
    HISTORICAL_CANDIDATE_MIX = "historical_candidate_mix"
    UNSUPPORTED_CLAIM = "unsupported_claim"
    LIMIT_REACHED = "limit_reached"


#: The dimensions validated, reported separately, never merged.
EVIDENCE_DIMENSIONS = (
    "error_parsing",
    "sqlstate_classification",
    "structural_identity",
    "root_cause_hypotheses",
    "context_correlation",
    "resolution",
)


@dataclass(frozen=True, slots=True)
class EvidenceFinding:
    """One consistency defect, with the evidence it concerns."""

    kind: EvidenceFindingKind
    dimension: str
    detail: str
    reference: str | None = None

    def __post_init__(self):
        if not isinstance(self.kind, EvidenceFindingKind):
            raise ErrorV2Error("EvidenceFindingKind required")

        for name in ("dimension", "detail"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise ErrorV2Error(f"Evidence finding {name} required")

    def as_report(self):
        return {
            "kind": str(self.kind),
            "dimension": self.dimension,
            "detail": self.detail,
            "reference": self.reference,
        }


@dataclass(frozen=True, slots=True)
class EvidenceDimensionResult:
    """The result for one validated dimension."""

    dimension: str
    state: EvidenceState
    findings: tuple[EvidenceFinding, ...] = ()
    limitations: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.state, EvidenceState):
            raise ErrorV2Error("EvidenceState required")

        if not isinstance(self.findings, tuple) or not all(
            isinstance(item, EvidenceFinding) for item in self.findings
        ):
            raise ErrorV2Error("Invalid evidence findings")

        # A COMPLETE dimension cannot silently carry findings.
        if self.state is EvidenceState.COMPLETE_WITHIN_MODEL and self.findings:
            raise ErrorV2Error(
                "Complete dimension cannot carry findings"
            )

    def as_report(self):
        return {
            "dimension": self.dimension,
            "state": str(self.state),
            "findings": [item.as_report() for item in self.findings],
            "limitations": list(self.limitations),
        }


@dataclass(frozen=True, slots=True)
class EvidenceLimits:
    """Bounds for one validation run."""

    max_findings: int = 128
    max_dimensions: int = 16
    max_work: int = 100000

    def __post_init__(self):
        for name in ("max_findings", "max_dimensions", "max_work"):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise ErrorV2Error(f"Invalid evidence limit: {name}")


@dataclass(frozen=True, slots=True)
class EvidenceCoverage:
    """Which dimensions were validated and how many were complete."""

    complete: bool
    reasons: tuple[str, ...] = ()
    dimensions_complete: int = 0
    dimensions_total: int = 0

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise ErrorV2Error("Invalid evidence completeness")

        if self.complete and self.reasons:
            raise ErrorV2Error("Complete coverage cannot carry a reason")

        if not self.complete and not self.reasons:
            raise ErrorV2Error("Incomplete coverage requires a reason")

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "dimensions_complete": self.dimensions_complete,
            "dimensions_total": self.dimensions_total,
        }


@dataclass(frozen=True, slots=True)
class EvidenceReport:
    """The Core 06 envelope."""

    sqlstate: str | None
    dimensions: tuple[EvidenceDimensionResult, ...]
    coverage: EvidenceCoverage
    limitations: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.dimensions, tuple) or not all(
            isinstance(item, EvidenceDimensionResult)
            for item in self.dimensions
        ):
            raise ErrorV2Error("Invalid evidence dimensions")

        if not isinstance(self.coverage, EvidenceCoverage):
            raise ErrorV2Error("EvidenceCoverage required")

    def findings(self):
        """Flatten every finding in dimension order."""

        return tuple(
            finding
            for dimension in self.dimensions
            for finding in dimension.findings
        )

    def to_payload(self):
        return {
            "core": "evidence_validation",
            "sqlstate": self.sqlstate,
            "dimensions": [item.as_report() for item in self.dimensions],
            "coverage": self.coverage.as_report(),
            "limitations": list(self.limitations),
            "resources": dict(self.resources),
            "evidence_validated": True,
            "live_database_verified": False,
            "sql_executed": False,
            "database_modified": False,
        }


__all__ = [
    "EVIDENCE_DIMENSIONS",
    "EvidenceCoverage",
    "EvidenceDimensionResult",
    "EvidenceFinding",
    "EvidenceFindingKind",
    "EvidenceLimits",
    "EvidenceReport",
    "EvidenceState",
]
