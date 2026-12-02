"""Conservative object security diagnostics."""

from dataclasses import dataclass

from .model import (
    Confidence,
    FindingKind,
    SecurityFinding,
    Severity,
)
from .object_adapter import ObjectSecurityAstAdapter
from .object_security import SearchPathMode

LIMITATIONS = (
    "historical_declarations_only",
    "schema_trust_not_verified",
    "effective_permissions_not_verified",
    "object_dependencies_not_verified",
    "live_database_not_verified",
    "function_body_not_analyzed",
)


@dataclass(frozen=True, slots=True)
class ObjectDiagnosticReport:
    findings: tuple[SecurityFinding, ...]
    examined: int
    complete: bool
    reasons: tuple[str, ...]
    effective_permissions_verified: bool = False
    live_database_verified: bool = False
    sql_executed: bool = False
    database_modified: bool = False


def object_findings(state):
    def finding(rule_id, message, severity, kind):
        return SecurityFinding(
            rule_id=rule_id,
            identity=state.identity,
            kind=kind,
            severity=severity,
            confidence=Confidence.STATIC_EVIDENCE,
            message=message,
            evidence=(
                (
                    state.definer_evidence
                    or state.evidence,
                )
                if rule_id == "SEC-FUNC-001"
                else tuple(dict.fromkeys((
                    state.definer_evidence
                    or state.evidence,
                    state.search_path_evidence
                    or state.evidence,
                )))
                if rule_id in {
                    "SEC-FUNC-002",
                    "SEC-FUNC-003",
                }
                else (
                    state.invoker_evidence
                    or state.evidence,
                )
                if rule_id == "SEC-VIEW-001"
                else (
                    state.creation_evidence
                    or state.evidence,
                )
            ),
            limitations=LIMITATIONS,
        )

    if state.identity.kind == "function":
        if state.security_definer is True:
            yield finding(
                "SEC-FUNC-001",
                "SECURITY DEFINER is declared; review privileges.",
                Severity.MEDIUM,
                FindingKind.POTENTIAL_RISK,
            )

            if state.search_path_mode != SearchPathMode.EXPLICIT:
                yield finding(
                    "SEC-FUNC-002",
                    "No explicit search_path value was resolved.",
                    Severity.HIGH,
                    FindingKind.POTENTIAL_RISK,
                )

            else:
                yield finding(
                    "SEC-FUNC-003",
                    "Explicit search_path requires trust review.",
                    Severity.INFO,
                    FindingKind.OBSERVATION,
                )

    elif (
        state.identity.kind == "view"
        and state.security_invoker is False
    ):
        yield finding(
            "SEC-VIEW-001",
            "View is not declared security_invoker.",
            Severity.MEDIUM,
            FindingKind.POTENTIAL_RISK,
        )

    elif state.identity.kind == "materialized_view":
        yield finding(
            "SEC-VIEW-002",
            "Review access to stored materialized view data.",
            Severity.INFO,
            FindingKind.OBSERVATION,
        )


class ObjectSecurityValidator:

    def __init__(self, adapter, diagnostic_budget=None):
        if not isinstance(adapter, ObjectSecurityAstAdapter):
            raise TypeError("ObjectSecurityAstAdapter required")

        self.adapter = adapter
        self.diagnostic_budget = (
            adapter.budget
            if diagnostic_budget is None
            else diagnostic_budget
        )

    def validate(
        self,
        max_examined=10000,
        max_findings=1000,
    ):
        for value in (max_examined, max_findings):
            if type(value) is not int or value < 0:
                raise ValueError("Invalid validation limit")

        reasons = set(
            self.adapter.budget.truncation_reasons
        )

        findings = []
        examined = 0

        if self.adapter._stream_blocked or reasons:
            reasons.add("historical_stream_incomplete")

            return ObjectDiagnosticReport(
                (), 0, False, tuple(sorted(reasons))
            )

        if self.adapter.objects.active_count > max_examined:
            return ObjectDiagnosticReport(
                (), 0, False, ("object_examination_limit",)
            )

        stopped = False

        for state in self.adapter.objects.iter_active():
            examined += 1

            for finding in object_findings(state):
                if len(findings) >= max_findings:
                    reasons.add("object_finding_limit")
                    stopped = True
                    break

                if not self.diagnostic_budget.reserve_many(
                    findings=1,
                    evidence=len(finding.evidence),
                ):
                    reasons.update(
                        self.diagnostic_budget.truncation_reasons
                    )

                    stopped = True
                    break

                findings.append(finding)

            if stopped:
                break

        return ObjectDiagnosticReport(
            findings=tuple(findings),
            examined=examined,
            complete=not reasons,
            reasons=tuple(sorted(reasons)),
        )
