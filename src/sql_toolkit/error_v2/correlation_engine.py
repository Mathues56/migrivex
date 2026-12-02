"""Context Correlation engine (Engine 06, Core 04).

Correlates a reported error with optional reports from the earlier engines.
Every source is optional. A missing source is ``NOT_RUN``, never fabricated.
The engine never calls the other engines; it reads what the caller supplied.
"""

from . import correlation_adapter as adapter
from .correlation_model import (
    CORRELATION_DIMENSIONS,
    CorrelationCoverage,
    CorrelationMatch,
    CorrelationReport,
    CorrelationTarget,
)
from .correlation_policy import CorrelationPolicy
from .limits import ErrorV2Error

#: adapter name -> attribute that supplies its report on the input mapping.
_SOURCES = ("ast", "graph", "security", "preflight", "context")


class CorrelationEngine:
    """Correlate one target (or several) against supplied reports."""

    def __init__(self, policy=None):
        self.policy = policy if policy is not None else CorrelationPolicy()

    def correlate(self, sqlstate, targets, *, ast=None, graph=None,
                  security=None, preflight=None, context=None):
        """Return a :class:`CorrelationReport`.

        ``targets`` is a sequence of :class:`CorrelationTarget`. Each optional
        argument is a report the caller already has; a missing one is skipped.
        """

        if not isinstance(targets, tuple) or not all(
            isinstance(item, CorrelationTarget) for item in targets
        ):
            raise ErrorV2Error("Correlation targets required")

        supplied = {
            "ast": ast,
            "graph": graph,
            "security": security,
            "preflight": preflight,
            "context": context,
        }

        available = tuple(
            name for name, value in supplied.items() if value is not None
        )

        skipped, unavailable = self.policy.not_run(sqlstate, available)

        matches = []
        dimensions = []

        for dimension in CORRELATION_DIMENSIONS:
            if dimension not in self.policy.sources_for(sqlstate):
                dimensions.append((dimension, "not_run"))
                continue

            report = supplied.get(dimension)

            if report is None:
                dimensions.append((dimension, "not_run"))
                continue

            dimension_hit = False

            for target in targets:
                facts = self._facts(dimension, report, target)
                status, reason = adapter.match_status(target, facts)

                if facts:
                    dimension_hit = True

                matches.append(CorrelationMatch(
                    dimension=dimension,
                    target=target,
                    status=status,
                    reason=reason,
                    facts=facts,
                ))

            dimensions.append(
                (dimension, "complete" if dimension_hit else "partial")
            )

        reasons = set()

        if unavailable:
            reasons.add("source_unavailable")

        coverage = CorrelationCoverage(
            complete=not reasons,
            reasons=tuple(sorted(reasons)),
            dimensions=tuple(dimensions),
        )

        return CorrelationReport(
            sqlstate=sqlstate,
            targets=targets,
            matches=tuple(matches),
            coverage=coverage,
            sources_consulted=available,
            sources_not_run=tuple(list(skipped) + list(unavailable)),
            limitations=(
                ("some_sources_unavailable",) if unavailable else ()
            ),
            resources={
                "targets": len(targets),
                "matches": len(matches),
                "sources_consulted": len(available),
            },
        )

    def _facts(self, dimension, report, target):
        if dimension == "ast":
            return adapter.ast_facts(report, target)

        if dimension == "graph":
            return adapter.graph_facts(report, target)

        if dimension == "security":
            return adapter.security_facts(report, target)

        if dimension == "preflight":
            return adapter.preflight_facts(report, target)

        if dimension == "context":
            return adapter.context_facts(report, target)

        return ()


def correlate(sqlstate, targets, **options):
    """Module-level convenience wrapper."""

    return CorrelationEngine().correlate(sqlstate, targets, **options)


__all__ = [
    "CorrelationEngine",
    "correlate",
]
