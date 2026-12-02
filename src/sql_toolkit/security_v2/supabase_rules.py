"""Defensive diagnostics over declared Supabase configuration."""

from .model import (
    Confidence,
    FindingKind,
    SecurityFinding,
    Severity,
)
from .supabase_context import (
    API_ROLES,
    MANAGED_SCHEMAS,
)

LIMITATIONS = (
    "historical_declarations_only",
    "environment_not_verified",
    "effective_permissions_not_verified",
    "api_configuration_not_verified",
    "tenant_isolation_not_verified",
    "live_database_not_verified",
)


def make_finding(
    rule_id,
    identity,
    evidence,
    message,
    severity=Severity.INFO,
    kind=FindingKind.OBSERVATION,
    confidence=Confidence.STATIC_EVIDENCE,
):
    return SecurityFinding(
        rule_id=rule_id,
        identity=identity,
        kind=kind,
        severity=severity,
        confidence=confidence,
        message=message,
        evidence=(evidence,),
        limitations=LIMITATIONS,
    )


def relation_findings(state, context):
    if not context.is_supabase:
        return

    identity = state.identity

    if identity.schema in MANAGED_SCHEMAS:
        yield make_finding(
            "SEC-MANAGED-001",
            identity,
            state.evidence,
            "Review compatibility with managed schema objects.",
        )

    if (
        context.schema_exposed(identity.schema) is True
        and state.rls_enabled is False
    ):
        yield make_finding(
            "SEC-API-001",
            identity,
            state.evidence,
            "Review RLS for this declared API schema.",
            Severity.MEDIUM,
            FindingKind.POTENTIAL_RISK,
        )

    if (
        identity.schema == "storage"
        and identity.name == "objects"
    ):
        yield make_finding(
            "SEC-STORAGE-001",
            identity,
            state.evidence,
            "Review Storage authorization configuration.",
        )

    if (
        identity.schema == "realtime"
        and identity.name == "messages"
    ):
        yield make_finding(
            "SEC-RT-001",
            identity,
            state.evidence,
            "Review Broadcast and Presence authorization.",
        )


def role_findings(state, context):
    if not context.is_supabase:
        return

    identity = state.identity

    if identity.name not in API_ROLES:
        return

    yield make_finding(
        "SEC-ROLE-001",
        identity,
        state.evidence,
        "Review declared platform role configuration.",
    )


def policy_findings(policy, context):
    if not context.is_supabase:
        return

    identity = policy.identity.relation

    if (
        identity.schema == "storage"
        and identity.name == "objects"
    ):
        yield make_finding(
            "SEC-STORAGE-002",
            identity,
            policy.evidence,
            "Storage policy requires application-context review.",
        )

    elif (
        identity.schema == "realtime"
        and identity.name == "messages"
    ):
        yield make_finding(
            "SEC-RT-002",
            identity,
            policy.evidence,
            "Realtime policy requires channel-context review.",
        )

    yield make_finding(
        "SEC-TENANT-001",
        identity,
        policy.evidence,
        "Tenant isolation requires application-specific validation.",
        kind=FindingKind.INCONCLUSIVE,
        confidence=Confidence.UNKNOWN,
    )


def object_findings(state, context):
    if not context.is_supabase:
        return

    identity = state.identity

    if identity.schema in MANAGED_SCHEMAS:
        yield make_finding(
            "SEC-MANAGED-002",
            identity,
            state.evidence,
            "Review changes to platform-managed objects.",
        )


def privilege_findings(declaration, context):
    if not context.is_supabase:
        return

    if declaration.target.schema in MANAGED_SCHEMAS:
        yield make_finding(
            "SEC-MANAGED-003",
            declaration.target,
            declaration.evidence,
            "Review privilege declarations on managed objects.",
        )
