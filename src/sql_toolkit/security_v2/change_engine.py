"""Bounded historical security transition analysis."""

from itertools import chain

from .change_model import (
    ChangeLimits,
    SecurityChangeReport,
)
from .change_rules import (
    membership_changes,
    object_changes,
    policy_changes,
    privilege_changes,
    relation_changes,
    role_changes,
)
from .object_adapter import ObjectSecurityAstAdapter


class SecurityChangeEngine:
    """Analyze recorded transitions without replaying SQL."""

    def __init__(self, adapter, diagnostic_budget=None):
        if not isinstance(
            adapter, ObjectSecurityAstAdapter
        ):
            raise TypeError(
                "ObjectSecurityAstAdapter required"
            )

        self.adapter = adapter
        self.diagnostic_budget = (
            adapter.budget
            if diagnostic_budget is None
            else diagnostic_budget
        )

    def _groups(self):
        return (
            (
                self.adapter.registry._history,
                relation_changes,
            ),
            (
                self.adapter.authorization._role_history,
                role_changes,
            ),
            (
                self.adapter.authorization._membership_history,
                membership_changes,
            ),
            (
                self.adapter.privileges._history,
                privilege_changes,
            ),
            (
                self.adapter.policies._history,
                policy_changes,
            ),
            (
                self.adapter.objects._history,
                object_changes,
            ),
        )

    @staticmethod
    def _report(changes, examined, reasons):
        return SecurityChangeReport(
            changes=tuple(changes),
            examined=examined,
            complete=not reasons,
            reasons=tuple(sorted(reasons)),
        )

    def review(self, limits=None):
        if limits is None:
            limits = ChangeLimits()

        if not isinstance(limits, ChangeLimits):
            raise TypeError("ChangeLimits required")

        changes = []
        examined = 0

        reasons = set(
            self.adapter.budget.truncation_reasons
        )

        if self.adapter._stream_blocked or reasons:
            reasons.add(
                "historical_stream_incomplete"
            )

            return self._report(
                changes, examined, reasons
            )

        groups = self._groups()

        available = sum(
            len(history)
            for history, _rule in groups
        )

        sources = chain.from_iterable(
            (
                (item, rule)
                for item in history
            )
            for history, rule in groups
        )

        while examined < min(
            available, limits.max_examined
        ):
            item, rule = next(sources)
            examined += 1

            for event in rule(item):
                if len(changes) >= limits.max_findings:
                    reasons.add(
                        "change_finding_limit"
                    )

                    return self._report(
                        changes, examined, reasons
                    )

                if not self.diagnostic_budget.reserve_many(
                    findings=1,
                    evidence=len(event.finding.evidence),
                ):
                    reasons.update(
                        self.diagnostic_budget.truncation_reasons
                    )

                    return self._report(
                        changes, examined, reasons
                    )

                changes.append(event)

        if examined < available:
            reasons.add(
                "change_examination_limit"
            )

        return self._report(
            changes, examined, reasons
        )

    def accounting(self):
        return {
            "scope": "historical_migrations",
            "model": "declared_transitions",
            "global_order_verified": False,
            "default_privilege_changes_supported": False,
            "effective_permissions_verified": False,
            "live_database_verified": False,
            "sql_executed": False,
            "database_modified": False,
        }
