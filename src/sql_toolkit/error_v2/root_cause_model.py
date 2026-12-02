"""Root Cause Analysis contracts (Engine 06, Core 03).

A hypothesis is a technical, evidence-bound *possibility*, never a confirmed
cause. Each one states what supports it, what contradicts it, and what is
still needed. Multiple hypotheses may remain valid; none is chosen as "the"
cause without evidence that this static engine cannot obtain.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .limits import ErrorV2Error


class HypothesisState(StrEnum):
    """How strongly a hypothesis is supported. Never a percentage."""

    SUPPORTED_BY_STATIC_EVIDENCE = "supported_by_static_evidence"
    CONSISTENT_WITH_REPORTED_ERROR = "consistent_with_reported_error"
    INFERRED = "inferred"
    UNKNOWN = "unknown"
    CONTRADICTED_BY_AVAILABLE_EVIDENCE = (
        "contradicted_by_available_evidence"
    )


@dataclass(frozen=True, slots=True)
class RootCauseEvidence:
    """One piece of evidence for or against a hypothesis."""

    kind: str
    detail: str
    source: str
    supports: bool = True

    def __post_init__(self):
        for name in ("kind", "detail", "source"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise ErrorV2Error(f"Evidence {name} required")

        if type(self.supports) is not bool:
            raise ErrorV2Error("Invalid evidence supports flag")

    def as_report(self):
        return {
            "kind": self.kind,
            "detail": self.detail,
            "source": self.source,
            "supports": self.supports,
        }


@dataclass(frozen=True, slots=True)
class RootCauseHypothesis:
    """One bounded explanation of a reported condition."""

    hypothesis_id: str
    rule_id: str
    category: str
    sqlstate: str
    statement: str
    state: HypothesisState
    evidence: tuple[RootCauseEvidence, ...] = ()
    contra_evidence: tuple[RootCauseEvidence, ...] = ()
    limitations: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    object_ref: str | None = None

    def __post_init__(self):
        for name in (
            "hypothesis_id", "rule_id", "category", "sqlstate", "statement",
        ):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise ErrorV2Error(f"Hypothesis {name} required")

        if not isinstance(self.state, HypothesisState):
            raise ErrorV2Error("HypothesisState required")

        for name in ("evidence", "contra_evidence"):
            value = getattr(self, name)

            if not isinstance(value, tuple) or not all(
                isinstance(item, RootCauseEvidence) for item in value
            ):
                raise ErrorV2Error(f"Invalid {name}")

    def key(self):
        return (self.hypothesis_id, self.sqlstate, self.object_ref or "")

    def as_report(self):
        return {
            "id": self.hypothesis_id,
            "rule": self.rule_id,
            "category": self.category,
            "sqlstate": self.sqlstate,
            "state": str(self.state),
            "statement": self.statement,
            "object": self.object_ref,
            "evidence": [item.as_report() for item in self.evidence],
            "contra_evidence": [
                item.as_report() for item in self.contra_evidence
            ],
            "limitations": list(self.limitations),
            "needs": list(self.needs),
        }


@dataclass(frozen=True, slots=True)
class RootCauseLimits:
    """Bounds for one root-cause run."""

    max_rules: int = 64
    max_hypotheses: int = 32
    max_evidence: int = 64
    max_comparisons: int = 4096
    max_work: int = 100000

    def __post_init__(self):
        for name in (
            "max_rules", "max_hypotheses", "max_evidence",
            "max_comparisons", "max_work",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise ErrorV2Error(f"Invalid root cause limit: {name}")


@dataclass(frozen=True, slots=True)
class RootCauseCoverage:
    """Whether analysis examined everything it could."""

    complete: bool
    reasons: tuple[str, ...] = ()
    rules_examined: int = 0
    hypotheses_produced: int = 0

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
            "hypotheses_produced": self.hypotheses_produced,
        }


@dataclass(frozen=True, slots=True)
class RootCauseReport:
    """The Core 03 envelope."""

    sqlstate: str | None
    hypotheses: tuple[RootCauseHypothesis, ...]
    coverage: RootCauseCoverage
    limitations: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.hypotheses, tuple) or not all(
            isinstance(item, RootCauseHypothesis) for item in self.hypotheses
        ):
            raise ErrorV2Error("Invalid hypotheses")

        if not isinstance(self.coverage, RootCauseCoverage):
            raise ErrorV2Error("RootCauseCoverage required")

    def to_payload(self):
        return {
            "core": "root_cause",
            "sqlstate": self.sqlstate,
            "hypotheses": [item.as_report() for item in self.hypotheses],
            "coverage": self.coverage.as_report(),
            "limitations": list(self.limitations),
            "resources": dict(self.resources),
            "root_cause_verified": False,
            "sql_executed": False,
            "database_modified": False,
        }


__all__ = [
    "HypothesisState",
    "RootCauseCoverage",
    "RootCauseEvidence",
    "RootCauseHypothesis",
    "RootCauseLimits",
    "RootCauseReport",
]
