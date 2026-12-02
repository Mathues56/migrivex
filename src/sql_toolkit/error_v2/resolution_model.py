"""Resolution Intelligence contracts (Engine 06, Core 05).

A resolution is a *conditional recommendation for review* — never an
executable fix, never a guarantee. Every recommendation states its evidence,
prerequisites, risks and what additional information would make it more
certain. None is applied automatically.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .limits import ErrorV2Error


class ResolutionStatus(StrEnum):
    """What a recommendation asks the consumer to do."""

    REVIEW_REQUIRED = "review_required"
    VERIFY_DECLARATION = "verify_declaration"
    VERIFY_RUNTIME_STATE = "verify_runtime_state"
    VERIFY_CONFIGURATION = "verify_configuration"
    VERIFY_DEPENDENCY = "verify_dependency"
    VERIFY_INPUT = "verify_input"
    CONDITIONAL_RECOMMENDATION = "conditional_recommendation"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class ResolutionPrerequisite:
    """Information needed before a recommendation can be acted on."""

    name: str
    reason: str

    def __post_init__(self):
        for value in (self.name, self.reason):
            if not isinstance(value, str) or not value:
                raise ErrorV2Error("Prerequisite fields required")

    def as_report(self):
        return {"name": self.name, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class ResolutionRisk:
    """A risk a careless application of the recommendation could cause."""

    name: str
    detail: str

    def __post_init__(self):
        for value in (self.name, self.detail):
            if not isinstance(value, str) or not value:
                raise ErrorV2Error("Risk fields required")

    def as_report(self):
        return {"name": self.name, "detail": self.detail}


@dataclass(frozen=True, slots=True)
class ResolutionRecommendation:
    """One conditional recommendation."""

    recommendation_id: str
    rule_id: str
    category: str
    sqlstate: str
    status: ResolutionStatus
    statement: str
    evidence: tuple[str, ...] = ()
    prerequisites: tuple[ResolutionPrerequisite, ...] = ()
    risks: tuple[ResolutionRisk, ...] = ()
    limitations: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    destructive: bool = False
    priority: int = 100

    def __post_init__(self):
        for name in (
            "recommendation_id", "rule_id", "category", "sqlstate",
            "statement",
        ):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise ErrorV2Error(f"Recommendation {name} required")

        if not isinstance(self.status, ResolutionStatus):
            raise ErrorV2Error("ResolutionStatus required")

        if type(self.destructive) is not bool:
            raise ErrorV2Error("Invalid destructive flag")

        if type(self.priority) is not int:
            raise ErrorV2Error("Invalid priority")

    def key(self):
        return (self.recommendation_id, self.sqlstate)

    def as_report(self):
        return {
            "id": self.recommendation_id,
            "rule": self.rule_id,
            "category": self.category,
            "sqlstate": self.sqlstate,
            "status": str(self.status),
            "statement": self.statement,
            "evidence": list(self.evidence),
            "prerequisites": [
                item.as_report() for item in self.prerequisites
            ],
            "risks": [item.as_report() for item in self.risks],
            "limitations": list(self.limitations),
            "needs": list(self.needs),
            "destructive": self.destructive,
        }


@dataclass(frozen=True, slots=True)
class ResolutionLimits:
    """Bounds for one resolution run."""

    max_rules: int = 64
    max_recommendations: int = 32
    max_work: int = 100000

    def __post_init__(self):
        for name in ("max_rules", "max_recommendations", "max_work"):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise ErrorV2Error(f"Invalid resolution limit: {name}")


@dataclass(frozen=True, slots=True)
class ResolutionCoverage:
    """Whether resolution examined every rule for the condition."""

    complete: bool
    reasons: tuple[str, ...] = ()
    rules_examined: int = 0
    recommendations: int = 0

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise ErrorV2Error("Invalid coverage completeness")

        if self.complete and self.reasons:
            raise ErrorV2Error("Complete coverage cannot carry a reason")

        if not self.complete and not self.reasons:
            raise ErrorV2Error("Incomplete coverage requires a reason")

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "rules_examined": self.rules_examined,
            "recommendations": self.recommendations,
        }


@dataclass(frozen=True, slots=True)
class ResolutionReport:
    """The Core 05 envelope."""

    sqlstate: str | None
    recommendations: tuple[ResolutionRecommendation, ...]
    coverage: ResolutionCoverage
    limitations: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.recommendations, tuple) or not all(
            isinstance(item, ResolutionRecommendation)
            for item in self.recommendations
        ):
            raise ErrorV2Error("Invalid recommendations")

        if not isinstance(self.coverage, ResolutionCoverage):
            raise ErrorV2Error("ResolutionCoverage required")

    def to_payload(self):
        return {
            "core": "resolution_intelligence",
            "sqlstate": self.sqlstate,
            "recommendations": [
                item.as_report() for item in self.recommendations
            ],
            "coverage": self.coverage.as_report(),
            "limitations": list(self.limitations),
            "resources": dict(self.resources),
            "recommendations_executed": False,
            "automatic_fix": False,
            "sql_executed": False,
            "database_modified": False,
        }


__all__ = [
    "ResolutionCoverage",
    "ResolutionLimits",
    "ResolutionPrerequisite",
    "ResolutionRecommendation",
    "ResolutionReport",
    "ResolutionRisk",
    "ResolutionStatus",
]
