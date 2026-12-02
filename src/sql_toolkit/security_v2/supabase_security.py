"""Bounded Supabase security review of historical declarations."""

from dataclasses import dataclass
from itertools import chain

from .model import SecurityFinding
from .object_adapter import ObjectSecurityAstAdapter
from .supabase_context import SupabaseContext
from .supabase_rules import (
    object_findings,
    policy_findings,
    privilege_findings,
    relation_findings,
    role_findings,
)


@dataclass(frozen=True, slots=True)
class SupabaseReviewLimits:
    max_examined: int = 10000
    max_findings: int = 1000

    def __post_init__(self):
        for value in (
            self.max_examined,
            self.max_findings,
        ):
            if type(value) is not int or value < 0:
                raise ValueError("Invalid review limit")


@dataclass(frozen=True, slots=True)
class SupabaseReviewReport:
    findings: tuple[SecurityFinding, ...]
    examined: int
    complete: bool
    reasons: tuple[str, ...]
    environment_verified: bool = False
    api_configuration_verified: bool = False
    effective_permissions_verified: bool = False
    tenant_isolation_verified: bool = False
    storage_authorization_verified: bool = False
    realtime_authorization_verified: bool = False
    live_database_verified: bool = False
    sql_executed: bool = False
    database_modified: bool = False


class SupabaseSecurityEngine:
    """Review configuration without live access claims."""

    def __init__(self, adapter, context, diagnostic_budget=None):
        if not isinstance(
            adapter, ObjectSecurityAstAdapter
        ):
            raise TypeError("ObjectSecurityAstAdapter required")

        if not isinstance(context, SupabaseContext):
            raise TypeError("SupabaseContext required")

        self.adapter = adapter
        self.diagnostic_budget = (
            adapter.budget
            if diagnostic_budget is None
            else diagnostic_budget
        )
        self.context = context

    @staticmethod
    def _report(findings, examined, reasons):
        return SupabaseReviewReport(
            findings=tuple(findings),
            examined=examined,
            complete=not reasons,
            reasons=tuple(sorted(reasons)),
        )

    def _policy_current(self, policy):
        identity = policy.identity.relation

        relation = self.adapter.registry.lookup(
            identity.schema,
            identity.name,
        )

        return (
            relation is not None
            and relation.identity == identity
        )

    def _sources(self):
        relations = self.adapter.registry._active.values()
        roles = self.adapter.authorization._roles.values()
        policies = self.adapter.policies._active.values()
        objects = self.adapter.objects.iter_active()
        privileges = self.adapter.privileges._history

        return chain(
            (
                (item, relation_findings)
                for item in relations
            ),
            (
                (item, role_findings)
                for item in roles
            ),
            (
                (item, policy_findings)
                for item in policies
            ),
            (
                (item, object_findings)
                for item in objects
            ),
            (
                (item, privilege_findings)
                for item in privileges
            ),
        )

    def review(self, limits=None):
        if limits is None:
            limits = SupabaseReviewLimits()

        if not isinstance(
            limits, SupabaseReviewLimits
        ):
            raise TypeError("SupabaseReviewLimits required")

        findings = []
        examined = 0

        reasons = set(
            self.adapter.budget.truncation_reasons
        )

        if self.adapter._stream_blocked or reasons:
            reasons.add("historical_stream_incomplete")

            return self._report(
                findings, examined, reasons
            )

        if not self.context.is_supabase:
            reasons.add("supabase_profile_not_declared")

            return self._report(
                findings, examined, reasons
            )

        if self.context.api_enabled is None:
            reasons.add("api_state_unknown")

        if (
            self.context.api_enabled is not False
            and self.context.exposed_schemas is None
        ):
            reasons.add("api_schemas_unknown")

        reasons.update({
            "storage_runtime_configuration_unverified",
            "realtime_runtime_configuration_unverified",
            "tenant_model_not_verified",
        })

        source = self._sources()

        while examined < limits.max_examined:
            try:
                item, rule = next(source)
            except StopIteration:
                break

            examined += 1

            if (
                rule is policy_findings
                and not self._policy_current(item)
            ):
                continue

            for finding in rule(item, self.context):
                if len(findings) >= limits.max_findings:
                    reasons.add("supabase_finding_limit")

                    return self._report(
                        findings, examined, reasons
                    )

                if not self.diagnostic_budget.reserve_many(
                    findings=1,
                    evidence=len(finding.evidence),
                ):
                    reasons.update(
                        self.diagnostic_budget.truncation_reasons
                    )

                    return self._report(
                        findings, examined, reasons
                    )

                findings.append(finding)

        else:
            reasons.add("supabase_examination_limit")

        return self._report(
            findings, examined, reasons
        )

    def accounting(self):
        result = self.adapter.accounting()

        result.update({
            "environment": self.context.accounting(),
            "supabase_security_model": (
                "historical_declaration_review"
            ),
            "storage_authorization_verified": False,
            "realtime_authorization_verified": False,
            "tenant_isolation_verified": False,
        })

        return result
