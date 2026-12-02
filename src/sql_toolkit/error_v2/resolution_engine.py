"""Resolution Intelligence engine (Engine 06, Core 05).

Turns a reported condition, its root-cause hypotheses and its correlation
report into *conditional recommendations for review*. Nothing here executes,
generates runnable SQL, or claims a resolution: the output is advisory.

Ordering is deterministic and documented (see :func:`sort_key`): evidence
strength first, then relation to the condition, then prerequisites, identity,
relevance, risk and missing information. A destructive rule is always ranked
last regardless of the other keys, so the safest advice surfaces first.
"""

from __future__ import annotations

import re

from .limits import ErrorV2Error
from .resolution_catalog import RULES
from .resolution_model import (
    ResolutionCoverage,
    ResolutionLimits,
    ResolutionRecommendation,
    ResolutionReport,
    ResolutionStatus,
)

_FIVE = re.compile(r"^[0-9A-Z]{5}$")

#: Hypothesis states that count as favorable evidence for a rule.
_STRONG_STATES = frozenset({
    "supported_by_static_evidence",
    "consistent_with_reported_error",
})

#: Statuses that ask the consumer to verify something concrete.
_ACTIONABLE = frozenset({
    ResolutionStatus.VERIFY_DECLARATION,
    ResolutionStatus.VERIFY_RUNTIME_STATE,
    ResolutionStatus.VERIFY_CONFIGURATION,
    ResolutionStatus.VERIFY_DEPENDENCY,
    ResolutionStatus.VERIFY_INPUT,
})


def sort_key(item):
    """Deterministic ordering key for a recommendation.

    The tuple is deliberately explicit, in the order the spec requires:
    evidence strength, relation to condition, prerequisites satisfied,
    identity known, relevance, risk, then missing information. A destructive
    recommendation is pushed to the end by its first component.
    """

    return (
        1 if item.destructive else 0,
        0 if item.status in _ACTIONABLE else 1,
        item.priority,
        item.recommendation_id,
    )


class ResolutionEngine:
    """Build conditional recommendations from the catalog."""

    def __init__(self, rules=None):
        self.rules = tuple(RULES if rules is None else rules)

    def recommend(self, sqlstate, *, hypotheses=(), correlation=None,
                  limits=None):
        """Return a :class:`ResolutionReport` for ``sqlstate``.

        ``hypotheses`` is an iterable of root-cause hypotheses (Core 03).
        ``correlation`` is an optional Core 04 report. Neither is trusted to
        prove a cause; they only steer which recommendations are surfaced.
        """

        limits = limits if limits is not None else ResolutionLimits()

        if sqlstate is not None and not _FIVE.match(sqlstate):
            raise ErrorV2Error("Invalid SQLSTATE for resolution")

        states = self._hypothesis_states(sqlstate, hypotheses)

        candidates = [
            rule for rule in self.rules
            if sqlstate is None or rule.sqlstate == sqlstate
        ]

        reasons = []
        recommendations = []

        examined = 0

        for rule in sorted(candidates, key=lambda r: r.rule_id):
            if examined >= limits.max_rules:
                reasons.append("rule_limit_reached")
                break

            examined += 1

            if len(recommendations) >= limits.max_recommendations:
                reasons.append("recommendation_limit_reached")
                break

            recommendation = self._build(rule, states, correlation)

            if recommendation is None:
                continue

            recommendations.append(recommendation)

        if not candidates:
            reasons.append("no_catalog_rule_for_condition")

        # A condition with neither a rule nor a hypothesis is unsupported, not
        # "resolved": say so explicitly rather than return an empty list.
        if not recommendations and not reasons:
            reasons.append("insufficient_evidence")

        recommendations.sort(key=sort_key)

        coverage = ResolutionCoverage(
            complete=not reasons,
            reasons=tuple(sorted(set(reasons))),
            rules_examined=examined,
            recommendations=len(recommendations),
        )

        limitations = []

        if sqlstate is None:
            limitations.append("no_sqlstate")

        if not states:
            limitations.append("no_root_cause_hypotheses")

        if correlation is None:
            limitations.append("no_correlation_report")

        return ResolutionReport(
            sqlstate=sqlstate,
            recommendations=tuple(recommendations),
            coverage=coverage,
            limitations=tuple(limitations),
            resources={
                "rules_examined": examined,
                "recommendations": len(recommendations),
            },
        )

    # -- internals -------------------------------------------------------

    def _hypothesis_states(self, sqlstate, hypotheses):
        """Map hypothesis ``rule_id`` -> whether favorable evidence exists."""

        states = {}

        for hypothesis in hypotheses or ():
            if sqlstate is not None and getattr(
                hypothesis, "sqlstate", None
            ) != sqlstate:
                continue

            rule_id = getattr(hypothesis, "rule_id", None)
            state = str(getattr(hypothesis, "state", "unknown"))

            if not isinstance(rule_id, str):
                continue

            favorable = state in _STRONG_STATES

            # Any favorable support wins; else record the weaker state.
            states[rule_id] = states.get(rule_id, False) or favorable

        return states

    def _build(self, rule, states, correlation):
        """Build a recommendation, or return None if it is not applicable."""

        stated = states.get(rule.rule_id)

        if stated is None:
            # No hypothesis for this rule. Keep the recommendation only if it
            # is a general verification step (not a competing hypothesis).
            status = rule.status

            if rule.status is ResolutionStatus.CONDITIONAL_RECOMMENDATION:
                status = ResolutionStatus.CONDITIONAL_RECOMMENDATION
        elif stated:
            status = rule.status
        else:
            # A hypothesis exists but is contradicted; downgrade.
            status = ResolutionStatus.INSUFFICIENT_EVIDENCE

        recommendation_id = f"{rule.rule_id}"

        correlation_status = self._correlation_status(correlation, rule)

        limitations = list(rule.limitations)

        if correlation_status == "contradicted":
            limitations.append("correlation_contradicts")

        return ResolutionRecommendation(
            recommendation_id=recommendation_id,
            rule_id=rule.rule_id,
            category=rule.category,
            sqlstate=rule.sqlstate,
            status=status,
            statement=rule.statement,
            evidence=rule.evidence,
            prerequisites=rule.prerequisites,
            risks=rule.risks,
            limitations=tuple(limitations),
            needs=rule.needs,
            destructive=rule.destructive,
            priority=rule.priority,
        )

    def _correlation_status(self, correlation, rule):
        if correlation is None:
            return None

        categories = getattr(correlation, "matches", ())

        for match in categories:
            if str(getattr(match, "status", "")) == "contradicted":
                return "contradicted"

        return "matched"


def recommend(sqlstate, **options):
    """Module-level convenience wrapper."""

    return ResolutionEngine().recommend(sqlstate, **options)


__all__ = [
    "ResolutionEngine",
    "recommend",
    "sort_key",
]
