"""Defensive review of declared security transitions."""

from .authorization import PrincipalKind
from .change_model import (
    ChangeDirection,
    SecurityChange,
)
from .model import (
    Confidence,
    FindingKind,
    SecurityFinding,
    Severity,
)
from .object_security import SearchPathMode
from .privileges import PrivilegeAction
from .rls import ExpressionKind, PolicyMode

LIMITATIONS = (
    "historical_declarations_only",
    "statement_execution_not_verified",
    "effective_permissions_not_verified",
    "tenant_isolation_not_verified",
    "global_transition_order_not_reconstructed",
    "policy_composition_not_verified",
    "live_database_not_verified",
)


WEAKENING = ChangeDirection.POTENTIAL_WEAKENING
STRENGTHENING = ChangeDirection.POTENTIAL_STRENGTHENING
REVIEW = ChangeDirection.REVIEW_REQUIRED


def change(
    rule_id,
    identity,
    evidence,
    message,
    direction=REVIEW,
    severity=Severity.INFO,
):
    kind = (
        FindingKind.POTENTIAL_RISK
        if direction == WEAKENING
        else FindingKind.OBSERVATION
    )

    return SecurityChange(
        direction=direction,
        finding=SecurityFinding(
            rule_id=rule_id,
            identity=identity,
            kind=kind,
            severity=severity,
            confidence=Confidence.STATIC_EVIDENCE,
            message=message,
            evidence=tuple(dict.fromkeys(evidence)),
            limitations=LIMITATIONS,
        ),
    )


def relation_changes(transition):
    before = transition.before
    after = transition.after

    if before is None or after is None:
        return

    if not after.active:
        return

    evidence = (
        before.evidence,
        transition.evidence,
    )

    if (
        before.rls_enabled is True
        and after.rls_enabled is False
    ):
        yield change(
            "SEC-CHANGE-001",
            after.identity,
            evidence,
            "RLS changed from enabled to disabled.",
            WEAKENING,
            Severity.HIGH,
        )

    elif (
        before.rls_enabled is False
        and after.rls_enabled is True
    ):
        yield change(
            "SEC-CHANGE-002",
            after.identity,
            evidence,
            "RLS changed from disabled to enabled.",
            STRENGTHENING,
        )

    if (
        before.rls_forced is True
        and after.rls_forced is False
    ):
        yield change(
            "SEC-CHANGE-003",
            after.identity,
            evidence,
            "Forced RLS was removed.",
            WEAKENING,
            Severity.MEDIUM,
        )


def policy_changes(transition):
    before = transition.before
    after = transition.after

    if before is None:
        return

    evidence = (
        before.evidence,
        transition.evidence,
    )

    identity = before.identity.relation

    if after is None:
        if before.mode == PolicyMode.RESTRICTIVE:
            yield change(
                "SEC-CHANGE-004",
                identity,
                evidence,
                "A restrictive policy was removed.",
                WEAKENING,
                Severity.MEDIUM,
            )

        else:
            yield change(
                "SEC-CHANGE-005",
                identity,
                evidence,
                "A permissive policy was removed.",
            )

        return

    before_public = any(
        item.kind == PrincipalKind.PUBLIC
        for item in before.principals
    )

    after_public = any(
        item.kind == PrincipalKind.PUBLIC
        for item in after.principals
    )

    if (
        not before_public
        and after_public
        and after.mode == PolicyMode.PERMISSIVE
    ):
        yield change(
            "SEC-CHANGE-006",
            identity,
            evidence,
            "A permissive policy now includes PUBLIC.",
            WEAKENING,
            Severity.MEDIUM,
        )

    pairs = (
        (before.using, after.using),
        (before.with_check, after.with_check),
    )

    if any(
        previous in (
            ExpressionKind.CONSTANT_FALSE,
            ExpressionKind.CONSTANT_NULL,
        )
        and current == ExpressionKind.CONSTANT_TRUE
        for previous, current in pairs
    ):
        yield change(
            "SEC-CHANGE-007",
            identity,
            evidence,
            "A false or null policy predicate became true.",
            WEAKENING,
            Severity.MEDIUM,
        )

    if (
        before.using != after.using
        or before.with_check != after.with_check
        or before.principals != after.principals
    ):
        yield change(
            "SEC-CHANGE-008",
            identity,
            evidence,
            "Policy declaration changed; review composition.",
        )

    elif ExpressionKind.UNCLASSIFIED in (
        after.using,
        after.with_check,
    ):
        yield change(
            "SEC-CHANGE-009",
            identity,
            evidence,
            "Policy alteration requires expression review.",
        )


def role_changes(transition):
    before = transition.before
    after = transition.after

    if before is None or after is None:
        return

    evidence = (
        before.evidence,
        transition.evidence,
    )

    if (
        before.attributes.bypass_rls is not True
        and after.attributes.bypass_rls is True
    ):
        yield change(
            "SEC-CHANGE-010",
            after.identity,
            evidence,
            "BYPASSRLS was explicitly enabled.",
            WEAKENING,
            Severity.HIGH,
        )

    if (
        before.attributes.superuser is not True
        and after.attributes.superuser is True
    ):
        yield change(
            "SEC-CHANGE-011",
            after.identity,
            evidence,
            "SUPERUSER was explicitly enabled.",
            WEAKENING,
            Severity.HIGH,
        )

    if (
        before.attributes.can_login is not True
        and after.attributes.can_login is True
    ):
        yield change(
            "SEC-CHANGE-012",
            after.identity,
            evidence,
            "Role login capability was enabled.",
        )


def membership_changes(declaration):
    yield change(
        "SEC-CHANGE-013",
        declaration.member_role,
        (declaration.evidence,),
        (
            "Role membership grant was declared."
            if declaration.is_grant
            else "Role membership revoke was declared."
        ),
    )


def privilege_changes(declaration):
    evidence = (declaration.evidence,)

    if declaration.action == PrivilegeAction.REVOKE:
        yield change(
            "SEC-CHANGE-014",
            declaration.target,
            evidence,
            "Privilege revocation was declared.",
        )

    elif declaration.principal.kind == PrincipalKind.PUBLIC:
        yield change(
            "SEC-CHANGE-015",
            declaration.target,
            evidence,
            "A privilege grant to PUBLIC was declared.",
            WEAKENING,
            Severity.MEDIUM,
        )

    else:
        yield change(
            "SEC-CHANGE-016",
            declaration.target,
            evidence,
            "A named role privilege grant was declared.",
        )


def object_changes(transition):
    before = transition.before
    after = transition.after

    if before is None or after is None:
        return

    evidence = (
        before.evidence,
        transition.evidence,
    )

    if (
        before.security_definer is not True
        and after.security_definer is True
    ):
        yield change(
            "SEC-CHANGE-017",
            after.identity,
            evidence,
            "Function changed to SECURITY DEFINER.",
            WEAKENING,
            Severity.MEDIUM,
        )

    if (
        after.security_definer is True
        and before.search_path_mode
        == SearchPathMode.EXPLICIT
        and after.search_path_mode
        != SearchPathMode.EXPLICIT
    ):
        yield change(
            "SEC-CHANGE-018",
            after.identity,
            evidence,
            "Explicit function search_path was removed.",
            WEAKENING,
            Severity.HIGH,
        )

    if (
        before.security_invoker is True
        and after.security_invoker is False
    ):
        yield change(
            "SEC-CHANGE-019",
            after.identity,
            evidence,
            "View security_invoker was disabled.",
            WEAKENING,
            Severity.MEDIUM,
        )

    if before.owner != after.owner:
        yield change(
            "SEC-CHANGE-020",
            after.identity,
            evidence,
            "Declared object owner changed.",
        )

    if (
        before.search_path != after.search_path
        and after.search_path_mode
        == SearchPathMode.EXPLICIT
    ):
        yield change(
            "SEC-CHANGE-021",
            after.identity,
            evidence,
            "Explicit function search_path changed.",
        )
