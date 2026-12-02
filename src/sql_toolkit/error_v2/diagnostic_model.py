"""Diagnostic Assembly contracts (Engine 06, Core 07).

The diagnostic is the final, consolidated representation of an investigation.
It is assembled from the reports the six cores produced and it never adds a
fact: every evidence entry, hypothesis and recommendation in it already
existed in a stage report, and every reference in it must resolve.

``COMPLETE_WITHIN_MODEL`` means the diagnosis is internally complete for the
evidence supplied. It does not mean the root cause was confirmed and it does
not mean the live database was verified.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .limits import ErrorV2Error


class DiagnosticStatus(StrEnum):
    """Overall state of one diagnostic."""

    COMPLETE_WITHIN_MODEL = "complete_within_model"
    PARTIAL = "partial"
    UNSUPPORTED = "unsupported"
    INVALID_REQUEST = "invalid_request"
    RESOURCE_LIMIT = "resource_limit"
    EMPTY = "empty"


#: Section kinds, in the order they appear in an assembled diagnostic.
DIAGNOSTIC_SECTIONS = (
    "reported_condition",
    "classification",
    "identity",
    "hypotheses",
    "evidence",
    "contradictions",
    "recommendations",
    "required_information",
    "coverage",
    "limitations",
)


@dataclass(frozen=True, slots=True)
class DiagnosticIdentity:
    """Structural identity the diagnosis is about, if one was reported."""

    text: str
    kind: str | None = None
    schema: str | None = None
    name: str | None = None
    subobject: str | None = None
    generation: int | None = None

    def __post_init__(self):
        if not isinstance(self.text, str) or not self.text:
            raise ErrorV2Error("Diagnostic identity text required")

        if self.generation is not None and (
            type(self.generation) is not int or self.generation < 1
        ):
            raise ErrorV2Error("Invalid diagnostic identity generation")

    def qualified(self):
        return self.text

    def as_report(self):
        return {
            "text": self.text,
            "kind": self.kind,
            "schema": self.schema,
            "name": self.name,
            "subobject": self.subobject,
            "generation": self.generation,
        }


@dataclass(frozen=True, slots=True)
class DiagnosticEvidence:
    """One evidence item, addressable by a stable id."""

    evidence_id: str
    kind: str
    detail: str
    source: str
    supports: bool = True
    rule: str | None = None
    hypothesis: str | None = None

    def __post_init__(self):
        for name in ("evidence_id", "kind", "detail", "source"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise ErrorV2Error(f"Evidence {name} required")

        if type(self.supports) is not bool:
            raise ErrorV2Error("Invalid evidence supports flag")

    def as_report(self):
        return {
            "id": self.evidence_id,
            "kind": self.kind,
            "detail": self.detail,
            "source": self.source,
            "supports": self.supports,
            "rule": self.rule,
            "hypothesis": self.hypothesis,
        }


@dataclass(frozen=True, slots=True)
class DiagnosticHypothesis:
    """One hypothesis with its evidence linked by id."""

    hypothesis_id: str
    rule: str
    category: str
    statement: str
    state: str
    object_ref: str | None = None
    evidence_ids: tuple[str, ...] = ()
    contra_evidence_ids: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    rank: int = 0

    def __post_init__(self):
        for name in (
            "hypothesis_id", "rule", "category", "statement", "state",
        ):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise ErrorV2Error(f"Hypothesis {name} required")

        if type(self.rank) is not int:
            raise ErrorV2Error("Invalid hypothesis rank")

    def as_report(self):
        return {
            "id": self.hypothesis_id,
            "rule": self.rule,
            "category": self.category,
            "statement": self.statement,
            "state": self.state,
            "object": self.object_ref,
            "evidence": list(self.evidence_ids),
            "contra_evidence": list(self.contra_evidence_ids),
            "limitations": list(self.limitations),
            "needs": list(self.needs),
        }


@dataclass(frozen=True, slots=True)
class DiagnosticRecommendation:
    """One conditional recommendation with linked evidence."""

    recommendation_id: str
    rule: str
    category: str
    status: str
    statement: str
    hypothesis: str | None = None
    evidence_ids: tuple[str, ...] = ()
    prerequisites: tuple[tuple[str, str], ...] = ()
    risks: tuple[tuple[str, str], ...] = ()
    limitations: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    destructive: bool = False
    next_check: str = "review_before_acting"

    def __post_init__(self):
        for name in (
            "recommendation_id", "rule", "category", "status", "statement",
        ):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise ErrorV2Error(f"Recommendation {name} required")

        if type(self.destructive) is not bool:
            raise ErrorV2Error("Invalid recommendation destructive flag")

    def as_report(self):
        return {
            "id": self.recommendation_id,
            "rule": self.rule,
            "category": self.category,
            "status": self.status,
            "hypothesis": self.hypothesis,
            "statement": self.statement,
            "evidence": list(self.evidence_ids),
            "prerequisites": [
                {"name": name, "reason": reason}
                for name, reason in self.prerequisites
            ],
            "risks": [
                {"name": name, "detail": detail}
                for name, detail in self.risks
            ],
            "limitations": list(self.limitations),
            "needs": list(self.needs),
            "destructive": self.destructive,
            "next_check": self.next_check,
        }


@dataclass(frozen=True, slots=True)
class DiagnosticCoverage:
    """Per-dimension coverage, never collapsed into a percentage."""

    complete: bool
    reasons: tuple[str, ...] = ()
    dimensions: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise ErrorV2Error("Invalid diagnostic completeness")

        if self.complete and self.reasons:
            raise ErrorV2Error("Complete coverage cannot carry a reason")

        if not self.complete and not self.reasons:
            raise ErrorV2Error("Incomplete coverage requires a reason")

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "dimensions": dict(self.dimensions),
        }


@dataclass(frozen=True, slots=True)
class DiagnosticStatistics:
    """Counts actually present in the delivered diagnostic."""

    hypotheses: int = 0
    evidence: int = 0
    contradictions: int = 0
    recommendations: int = 0
    sections: int = 0
    omitted_evidence: int = 0
    omitted_hypotheses: int = 0
    omitted_recommendations: int = 0
    output_bytes: int = 0
    truncated: bool = False

    def __post_init__(self):
        for name in (
            "hypotheses", "evidence", "contradictions", "recommendations",
            "sections", "omitted_evidence", "omitted_hypotheses",
            "omitted_recommendations", "output_bytes",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise ErrorV2Error(f"Invalid statistic: {name}")

        if type(self.truncated) is not bool:
            raise ErrorV2Error("Invalid truncated flag")

    def as_report(self):
        return {
            "hypotheses": self.hypotheses,
            "evidence": self.evidence,
            "contradictions": self.contradictions,
            "recommendations": self.recommendations,
            "sections": self.sections,
            "omitted_evidence": self.omitted_evidence,
            "omitted_hypotheses": self.omitted_hypotheses,
            "omitted_recommendations": self.omitted_recommendations,
            "output_bytes": self.output_bytes,
            "truncated": self.truncated,
        }


@dataclass(frozen=True, slots=True)
class DiagnosticLimits:
    """Bounds for one diagnosis."""

    max_input_bytes: int = 65536
    max_evidence: int = 256
    max_hypotheses: int = 64
    max_recommendations: int = 64
    max_sections: int = 16
    max_work: int = 500000
    max_diagnostic_bytes: int = 190000
    max_response_bytes: int = 200000

    def __post_init__(self):
        for name in (
            "max_input_bytes", "max_evidence", "max_hypotheses",
            "max_recommendations", "max_sections", "max_work",
            "max_diagnostic_bytes", "max_response_bytes",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise ErrorV2Error(f"Invalid diagnostic limit: {name}")

        if self.max_response_bytes < self.max_diagnostic_bytes:
            raise ErrorV2Error(
                "Transport limit must not be below diagnostic limit"
            )


@dataclass(frozen=True, slots=True)
class DiagnosticOptions:
    """Caller-facing switches for a diagnosis."""

    include_raw_evidence: bool = True
    include_sections: bool = True
    max_output_bytes: int | None = None

    def __post_init__(self):
        if type(self.include_raw_evidence) is not bool:
            raise ErrorV2Error("Invalid include_raw_evidence flag")

        if type(self.include_sections) is not bool:
            raise ErrorV2Error("Invalid include_sections flag")

        if self.max_output_bytes is not None and (
            type(self.max_output_bytes) is not int
            or self.max_output_bytes < 512
        ):
            raise ErrorV2Error("Invalid max_output_bytes")


@dataclass(frozen=True, slots=True)
class DiagnosticRequest:
    """What was asked for. Used for provenance, never for inference."""

    sqlstate: str | None = None
    condition: str | None = None
    severity: str | None = None
    source: str = "unknown"
    identity: DiagnosticIdentity | None = None

    def as_report(self):
        return {
            "sqlstate": self.sqlstate,
            "condition": self.condition,
            "severity": self.severity,
            "source": self.source,
            "identity": (
                None if self.identity is None else self.identity.as_report()
            ),
        }


@dataclass(frozen=True, slots=True)
class DiagnosticSection:
    """One assembled section, already ordered."""

    kind: str
    title: str
    items: tuple[str, ...] = ()

    def __post_init__(self):
        for name in ("kind", "title"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise ErrorV2Error(f"Diagnostic section {name} required")

        if not isinstance(self.items, tuple):
            raise ErrorV2Error("Diagnostic section items must be a tuple")

    def as_report(self):
        return {
            "kind": self.kind,
            "title": self.title,
            "items": list(self.items),
        }


@dataclass(frozen=True, slots=True)
class DiagnosticResult:
    """The assembled diagnosis, before serialization."""

    status: DiagnosticStatus
    request: DiagnosticRequest
    hypotheses: tuple[DiagnosticHypothesis, ...] = ()
    evidence: tuple[DiagnosticEvidence, ...] = ()
    recommendations: tuple[DiagnosticRecommendation, ...] = ()
    contradictions: tuple[str, ...] = ()
    required_information: tuple[str, ...] = ()
    coverage: DiagnosticCoverage = field(
        default_factory=lambda: DiagnosticCoverage(
            complete=False, reasons=("not_assembled",),
        )
    )
    statistics: DiagnosticStatistics = field(
        default_factory=DiagnosticStatistics
    )
    limitations: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)
    sections: tuple[DiagnosticSection, ...] = ()
    classification: dict = field(default_factory=dict)
    reason: str | None = None

    def __post_init__(self):
        if not isinstance(self.status, DiagnosticStatus):
            raise ErrorV2Error("DiagnosticStatus required")

        for name in (
            "hypotheses", "evidence", "recommendations", "contradictions",
            "required_information", "limitations", "sections",
        ):
            if not isinstance(getattr(self, name), tuple):
                raise ErrorV2Error(f"Diagnostic {name} must be a tuple")

    def evidence_by_id(self):
        return {item.evidence_id: item for item in self.evidence}

    def to_payload(self):
        return {
            "core": "diagnostic_assembly",
            "status": str(self.status),
            "request": self.request.as_report(),
            "hypotheses": [item.as_report() for item in self.hypotheses],
            "evidence": [item.as_report() for item in self.evidence],
            "recommendations": [
                item.as_report() for item in self.recommendations
            ],
            "contradictions": list(self.contradictions),
            "required_information": list(self.required_information),
            "coverage": self.coverage.as_report(),
            "statistics": self.statistics.as_report(),
            "limitations": list(self.limitations),
            "resources": dict(self.resources),
            "sections": [item.as_report() for item in self.sections],
            "root_cause_verified": False,
            "evidence_validated": True,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
            "recommendations_executed": False,
        }


__all__ = [
    "DIAGNOSTIC_SECTIONS",
    "DiagnosticCoverage",
    "DiagnosticEvidence",
    "DiagnosticHypothesis",
    "DiagnosticIdentity",
    "DiagnosticLimits",
    "DiagnosticOptions",
    "DiagnosticRecommendation",
    "DiagnosticRequest",
    "DiagnosticResult",
    "DiagnosticSection",
    "DiagnosticStatistics",
    "DiagnosticStatus",
]
