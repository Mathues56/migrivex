"""Conservative composition of declared RLS predicates."""

from dataclasses import dataclass
from enum import StrEnum

from .authorization import PrincipalKind
from .policy_adapter import PolicyAstAdapter
from .rls import ExpressionKind, PolicyCommand, PolicyMode


class PredicateResult(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"
    NOT_ENFORCED = "not_enforced"


class PolicyPhase(StrEnum):
    USING = "using"
    WITH_CHECK = "with_check"


VALID_PHASES = {
    PolicyCommand.SELECT: (PolicyPhase.USING,),
    PolicyCommand.DELETE: (PolicyPhase.USING,),
    PolicyCommand.INSERT: (PolicyPhase.WITH_CHECK,),
    PolicyCommand.UPDATE: (
        PolicyPhase.USING,
        PolicyPhase.WITH_CHECK,
    ),
}


@dataclass(frozen=True, slots=True)
class CompositionResult:
    result: PredicateResult
    examined: int
    matched: int
    complete: bool
    reasons: tuple[str, ...]
    effective_permissions_verified: bool = False
    tenant_isolation_verified: bool = False


def logical_or(first, second):
    if PredicateResult.PASS in (first, second):
        return PredicateResult.PASS

    if PredicateResult.UNKNOWN in (first, second):
        return PredicateResult.UNKNOWN

    return PredicateResult.FAIL


def logical_and(first, second):
    if PredicateResult.FAIL in (first, second):
        return PredicateResult.FAIL

    if PredicateResult.UNKNOWN in (first, second):
        return PredicateResult.UNKNOWN

    return PredicateResult.PASS


def classify_predicate(expression):
    if expression in (
        ExpressionKind.ABSENT,
        ExpressionKind.CONSTANT_TRUE,
    ):
        return PredicateResult.PASS

    if expression in (
        ExpressionKind.CONSTANT_FALSE,
        ExpressionKind.CONSTANT_NULL,
    ):
        return PredicateResult.FAIL

    return PredicateResult.UNKNOWN


def phase_expression(policy, phase):
    if phase == PolicyPhase.USING:
        return policy.using

    if (
        policy.with_check == ExpressionKind.ABSENT
        and policy.command in (
            PolicyCommand.ALL,
            PolicyCommand.UPDATE,
        )
    ):
        return policy.using

    return policy.with_check


def public_applicability(policy):
    return any(
        principal.kind == PrincipalKind.PUBLIC
        for principal in policy.principals
    )


class PolicyCompositionEngine:
    """Compose one policy command and one predicate phase."""

    def __init__(self, adapter):
        if not isinstance(adapter, PolicyAstAdapter):
            raise TypeError("PolicyAstAdapter required")

        self.adapter = adapter

    @staticmethod
    def _result(
        result,
        examined=0,
        matched=0,
        complete=True,
        reasons=(),
    ):
        return CompositionResult(
            result=result,
            examined=examined,
            matched=matched,
            complete=complete,
            reasons=tuple(sorted(set(reasons))),
        )

    def compose(
        self,
        schema,
        table,
        command,
        phase,
        max_examined=10000,
    ):
        if not isinstance(command, PolicyCommand):
            raise ValueError("Invalid policy command")

        if not isinstance(phase, PolicyPhase):
            raise ValueError("Invalid policy phase")

        if phase not in VALID_PHASES.get(command, ()):
            raise ValueError("Unsupported command phase")

        if (
            type(max_examined) is not int
            or max_examined < 0
        ):
            raise ValueError("Invalid examination limit")

        if (
            self.adapter._stream_blocked
            or not self.adapter.budget.complete
        ):
            return self._result(
                PredicateResult.UNKNOWN,
                complete=False,
                reasons=("historical_stream_incomplete",),
            )

        relation = self.adapter.registry.lookup(
            schema, table
        )

        if relation is None:
            return self._result(
                PredicateResult.UNKNOWN,
                complete=False,
                reasons=("relation_unknown",),
            )

        if relation.rls_enabled is False:
            return self._result(
                PredicateResult.NOT_ENFORCED,
            )

        if relation.rls_enabled is not True:
            return self._result(
                PredicateResult.UNKNOWN,
                complete=False,
                reasons=("rls_state_unknown",),
            )

        permissive = PredicateResult.FAIL
        restrictive = PredicateResult.PASS

        examined = 0
        matched = 0
        reasons = set()

        # Iterate without copying the entire registry.
        policies = self.adapter.policies._active

        if len(policies) > max_examined:
            return self._result(
                PredicateResult.UNKNOWN,
                complete=False,
                reasons=("examination_limit",),
            )

        for policy in policies.values():
            examined += 1

            if policy.identity.relation != relation.identity:
                continue

            if policy.command not in (
                PolicyCommand.ALL,
                command,
            ):
                continue

            matched += 1

            expression = phase_expression(policy, phase)
            predicate = classify_predicate(expression)

            if predicate == PredicateResult.UNKNOWN:
                reasons.add("expression_unclassified")

            if not public_applicability(policy):
                reasons.add("role_applicability_unknown")

                # A named policy may or may not apply.
                # Preserve the neutral contribution when
                # that uncertainty cannot affect the result.
                if policy.mode == PolicyMode.PERMISSIVE:
                    if predicate != PredicateResult.FAIL:
                        predicate = PredicateResult.UNKNOWN
                elif predicate != PredicateResult.PASS:
                    predicate = PredicateResult.UNKNOWN

            if policy.mode == PolicyMode.PERMISSIVE:
                permissive = logical_or(
                    permissive,
                    predicate,
                )
            else:
                restrictive = logical_and(
                    restrictive,
                    predicate,
                )

        result = logical_and(
            permissive,
            restrictive,
        )

        return self._result(
            result,
            examined=examined,
            matched=matched,
            complete=not reasons,
            reasons=reasons,
        )
