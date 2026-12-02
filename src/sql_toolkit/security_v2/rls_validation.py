"""Evidence-based diagnostics for declared RLS configuration."""

from dataclasses import dataclass

from .authorization import PrincipalKind
from .model import (
    Confidence,
    FindingKind,
    SecurityFinding,
    Severity,
)
from .policy_adapter import PolicyAstAdapter
from .rls import ExpressionKind, PolicyMode

LIMITATIONS = (
    "historical_declarations_only",
    "effective_permissions_not_verified",
    "live_database_not_verified",
    "tenant_isolation_not_verified",
    "role_applicability_not_verified",
    "combined_policy_predicates_not_verified",
    "object_access_privileges_not_verified",
    "owner_and_bypass_behavior_not_verified",
)


@dataclass(frozen=True, slots=True)
class ValidationLimits:
    max_examined: int = 10000
    max_findings: int = 1000

    def __post_init__(self):
        for value in (
            self.max_examined,
            self.max_findings,
        ):
            if type(value) is not int or value < 0:
                raise ValueError("Invalid validation limit")


@dataclass(frozen=True, slots=True)
class RlsValidationReport:
    findings: tuple[SecurityFinding, ...]
    examined: int
    complete: bool
    reasons: tuple[str, ...]
    effective_permissions_verified: bool = False
    tenant_isolation_verified: bool = False
    live_database_verified: bool = False
    sql_executed: bool = False
    database_modified: bool = False


class RlsSemanticValidator:
    """Produce conservative findings from declared state."""

    def __init__(self, adapter, diagnostic_budget=None):
        if not isinstance(adapter, PolicyAstAdapter):
            raise TypeError("PolicyAstAdapter required")

        self.adapter = adapter
        self.diagnostic_budget = (
            adapter.budget
            if diagnostic_budget is None
            else diagnostic_budget
        )

    @staticmethod
    def _finding(
        rule_id,
        identity,
        severity,
        kind,
        message,
        evidence,
        confidence=Confidence.STATIC_EVIDENCE,
    ):
        return SecurityFinding(
            rule_id=rule_id,
            identity=identity,
            kind=kind,
            severity=severity,
            confidence=confidence,
            message=message,
            evidence=tuple(evidence),
            limitations=LIMITATIONS,
        )

    def _report(self, findings, examined, reasons):
        return RlsValidationReport(
            findings=tuple(findings),
            examined=examined,
            complete=not reasons,
            reasons=tuple(sorted(reasons)),
        )

    def _emit(self, findings, finding, limits, reasons):
        if len(findings) >= limits.max_findings:
            reasons.add("validation_finding_limit")
            return False

        if not self.diagnostic_budget.reserve_many(
            findings=1,
            evidence=len(finding.evidence),
        ):
            reasons.update(
                self.diagnostic_budget.truncation_reasons
            )

            return False

        findings.append(finding)

        return True

    def validate(self, schema, table, limits=None):
        if limits is None:
            limits = ValidationLimits()

        if not isinstance(limits, ValidationLimits):
            raise TypeError("ValidationLimits required")

        findings = []
        reasons = set(
            self.adapter.budget.truncation_reasons
        )

        examined = 0

        relation = self.adapter.registry.lookup(
            schema, table
        )

        if relation is None:
            reasons.add("relation_unknown")

            return self._report(
                findings, examined, reasons
            )

        identity = relation.identity

        if self.adapter._stream_blocked or reasons:
            reasons.add("historical_stream_incomplete")

            finding = self._finding(
                "SEC-RLS-006",
                identity,
                Severity.INFO,
                FindingKind.INCONCLUSIVE,
                "Historical security coverage is incomplete.",
                (relation.evidence,),
                Confidence.UNKNOWN,
            )

            self._emit(
                findings, finding, limits, reasons
            )

            return self._report(
                findings, examined, reasons
            )

        if relation.rls_enabled is None:
            reasons.add("rls_state_unknown")

            finding = self._finding(
                "SEC-RLS-008",
                identity,
                Severity.INFO,
                FindingKind.INCONCLUSIVE,
                "Declared RLS state is unknown.",
                (relation.evidence,),
                Confidence.UNKNOWN,
            )

            self._emit(
                findings, finding, limits, reasons
            )

            return self._report(
                findings, examined, reasons
            )

        active = self.adapter.policies._active

        if len(active) > limits.max_examined:
            reasons.add("validation_examination_limit")

            return self._report(
                findings, examined, reasons
            )

        policies = []

        for policy in active.values():
            examined += 1

            if policy.identity.relation == identity:
                policies.append(policy)

        if relation.rls_enabled is False:
            finding = self._finding(
                "SEC-RLS-001",
                identity,
                Severity.MEDIUM,
                FindingKind.POTENTIAL_RISK,
                "RLS is declared disabled for this table.",
                (relation.evidence,),
            )

            if not self._emit(
                findings, finding, limits, reasons
            ):
                return self._report(
                    findings, examined, reasons
                )

            if policies:
                finding = self._finding(
                    "SEC-RLS-003",
                    identity,
                    Severity.MEDIUM,
                    FindingKind.POTENTIAL_RISK,
                    "Policies exist while RLS is disabled.",
                    (
                        relation.evidence,
                        policies[0].evidence,
                    ),
                )

                self._emit(
                    findings, finding, limits, reasons
                )

            return self._report(
                findings, examined, reasons
            )

        if not policies:
            finding = self._finding(
                "SEC-RLS-002",
                identity,
                Severity.LOW,
                FindingKind.OBSERVATION,
                "RLS is enabled without registered policies.",
                (relation.evidence,),
            )

            self._emit(
                findings, finding, limits, reasons
            )

            return self._report(
                findings, examined, reasons
            )

        if all(
            policy.mode == PolicyMode.RESTRICTIVE
            for policy in policies
        ):
            finding = self._finding(
                "SEC-RLS-007",
                identity,
                Severity.LOW,
                FindingKind.OBSERVATION,
                "Only restrictive policies are registered.",
                (
                    relation.evidence,
                    policies[0].evidence,
                ),
            )

            if not self._emit(
                findings, finding, limits, reasons
            ):
                return self._report(
                    findings, examined, reasons
                )

        for policy in policies:
            expressions = (
                policy.using,
                policy.with_check,
            )

            if ExpressionKind.UNCLASSIFIED in expressions:
                reasons.add("expression_unclassified")

                finding = self._finding(
                    "SEC-RLS-005",
                    identity,
                    Severity.INFO,
                    FindingKind.INCONCLUSIVE,
                    "A policy expression is unclassified.",
                    (policy.evidence,),
                    Confidence.UNKNOWN,
                )

                if not self._emit(
                    findings, finding, limits, reasons
                ):
                    break

            is_public = any(
                principal.kind == PrincipalKind.PUBLIC
                for principal in policy.principals
            )

            if (
                is_public
                and policy.mode == PolicyMode.PERMISSIVE
                and ExpressionKind.CONSTANT_TRUE in expressions
            ):
                finding = self._finding(
                    "SEC-RLS-004",
                    identity,
                    Severity.MEDIUM,
                    FindingKind.POTENTIAL_RISK,
                    "A public permissive policy has a true predicate.",
                    (policy.evidence,),
                )

                if not self._emit(
                    findings, finding, limits, reasons
                ):
                    break

        return self._report(
            findings, examined, reasons
        )
