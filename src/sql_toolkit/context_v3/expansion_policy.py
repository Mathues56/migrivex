"""Task-aware expansion policies for Core 03.

A policy is *data*: a direction, a set of relation names and a depth bound.
The engine applies policies; it never decides an edge type from a score.

Policies are chosen by the intents Core 01 established. Several intents are
combined conservatively: the union of the directions, the union of the
relation names and the **smallest** depth, so a second intent can widen what
is looked at but never deepen the walk past what the first intent needed.
"""

from .context_graph_model import ExpansionDirection, ExpansionPolicy
from .limits import TaskV3Error
from .task_model import TaskIntent

#: Relations that connect one object to another object (as opposed to the
#: seed's own columns or constraints).
_OBJECT_RELATIONS = (
    "foreign_key",
    "view_references",
    "materialized_view_references",
    "policy_on",
    "policy_expression_reference",
    "trigger_on",
    "trigger_calls",
    "function_reference",
    "sequence_reference",
    "partition_of",
    "inherits_from",
    "type_reference",
)


def _policy(name, direction, relations, depth, description):
    return ExpansionPolicy(
        name=name,
        direction=ExpansionDirection(direction),
        relations=tuple(relations),
        max_depth=depth,
        description=description,
    )


#: Policy per intent. Keys are Core 01 intents; values are the policies that
#: intent contributes. A depth of 0 means "the request asks about this object
#: itself, add nothing related".
_POLICIES_BY_INTENT = {
    TaskIntent.RLS_REVIEW: (
        _policy(
            "rls_review",
            "dependents",
            (
                "policy_on",
                "policy_expression_reference",
                "policy_role",
                "rls_enabled",
                "rls_disabled",
                "rls_forced",
                "rls_unforced",
                "acl_declaration",
                "ownership",
                "role_reference",
            ),
            1,
            "Policies, roles and declared RLS state that attach to the "
            "target table.",
        ),
    ),
    TaskIntent.SECURITY_REVIEW: (
        _policy(
            "security_review",
            "bidirectional",
            (
                "policy_on",
                "policy_expression_reference",
                "policy_role",
                "acl_declaration",
                "ownership",
                "role_reference",
                "function_reference",
            ),
            1,
            "Grants and policies reachable in either direction from the "
            "target.",
        ),
    ),
    TaskIntent.AUTHORIZATION_REVIEW: (
        _policy(
            "authorization_review",
            "bidirectional",
            (
                "policy_on",
                "policy_role",
                "acl_declaration",
                "role_reference",
                "ownership",
            ),
            1,
            "Authorization declarations touching the target.",
        ),
    ),
    TaskIntent.DEPENDENCY_ANALYSIS: (
        _policy(
            "dependency_analysis",
            "bidirectional",
            _OBJECT_RELATIONS,
            2,
            "Direct and one further level of dependencies and dependents.",
        ),
    ),
    TaskIntent.MIGRATION_PREFLIGHT: (
        _policy(
            "migration_preflight",
            "dependents",
            (
                "foreign_key",
                "view_references",
                "materialized_view_references",
                "trigger_on",
                "constraint_reference",
            ),
            2,
            "Objects that could be affected by a migration of the target, "
            "and the constraints that reference it.",
        ),
    ),
    TaskIntent.INTEGRITY_REVIEW: (
        _policy(
            "integrity_review",
            "bidirectional",
            (
                "foreign_key",
                "foreign_key_column",
                "constraint_on",
                "constraint_reference",
                "index_on",
                "index_column",
            ),
            1,
            "Keys, constraints and indexes attached to the target.",
        ),
    ),
    TaskIntent.ERROR_INVESTIGATION: (
        _policy(
            "error_investigation",
            "bidirectional",
            _OBJECT_RELATIONS,
            1,
            "The objects most directly related to the failing object.",
        ),
    ),
    TaskIntent.STRUCTURAL_INSPECTION: (
        _policy(
            "structural_inspection",
            "dependents",
            _OBJECT_RELATIONS,
            1,
            "The objects declared against the target.",
        ),
    ),
    TaskIntent.COMPATIBILITY_REVIEW: (
        _policy(
            "compatibility_review",
            "dependents",
            _OBJECT_RELATIONS,
            1,
            "Objects whose shape a compatibility change could break.",
        ),
    ),
    TaskIntent.HISTORICAL_INSPECTION: (
        _policy(
            "historical_inspection",
            "dependents",
            ("foreign_key", "view_references", "policy_on"),
            1,
            "A single level of declaration relationships for history "
            "questions.",
        ),
    ),
}

#: Intents that contribute no structural expansion by themselves.
_NO_EXPANSION = frozenset({
    TaskIntent.CONTEXT_RETRIEVAL,
    TaskIntent.LOCK_RISK_REVIEW,
    TaskIntent.GENERAL_QUERY,
    TaskIntent.UNKNOWN,
})

_DIRECTION_ORDER = (
    "dependencies",
    "dependents",
    "bidirectional",
    "none",
    "unknown",
)


def _merge_direction(directions):
    values = set(directions)

    if not values or values == {"unknown"}:
        return ExpansionDirection("unknown")

    if values == {"none"}:
        return ExpansionDirection("none")

    if values == {"dependencies"}:
        return ExpansionDirection("dependencies")

    if values == {"dependents"}:
        return ExpansionDirection("dependents")

    return ExpansionDirection("bidirectional")


def policies_for(classification):
    """Return the combined expansion policy for one classification.

    The result is a single :class:`ExpansionPolicy` built from every policy
    the task's intents contribute. It is deterministic: intents are read in
    Core 01's stable order and merged by union, never by preference.
    """

    if classification is None or not classification.intents:
        raise TaskV3Error("Task classification required")

    contributed = []

    for match in classification.intents:
        if match.intent in _NO_EXPANSION:
            continue

        for policy in _POLICIES_BY_INTENT.get(match.intent, ()):
            contributed.append(policy)

    if not contributed:
        return _policy(
            "no_expansion",
            "none",
            (),
            0,
            "No intent in this task implies structural expansion.",
        )

    direction = _merge_direction(
        policy.direction.value for policy in contributed
    )

    relations = tuple(sorted({
        relation
        for policy in contributed
        for relation in policy.relations
    }))

    # Conservative depth: the *smallest* depth wins. A broader intent widens
    # the relation set, it does not deepen another intent's walk.
    depth = min(policy.max_depth for policy in contributed)

    if direction.value == "none":
        depth = 0

    return ExpansionPolicy(
        name="+".join(sorted(policy.name for policy in contributed)),
        direction=direction,
        relations=relations,
        max_depth=depth,
        description="Combined policy: "
        + "; ".join(
            policy.description for policy in contributed
            if policy.description
        ),
    )


def policy_for_task(task=None):
    """Apply :func:`policies_for` to a classification or ``None``."""

    if task is None:
        return _policy(
            "no_expansion",
            "unknown",
            (),
            0,
            "No task supplied; expansion is not attempted.",
        )

    return policies_for(task)


def expansion_enabled(policy):
    return policy.direction.value not in ("none", "unknown")


def depth_bound(classification, policy, requested=None):
    """Effective depth for one run.

    ``requested`` can only lower the policy's bound; raising it would bypass
    the task-aware limit.
    """

    if requested is None:
        return policy.max_depth

    if type(requested) is not int or requested < 0:
        raise TaskV3Error("Invalid requested expansion depth")

    return min(int(requested), policy.max_depth)


__all__ = [
    "depth_bound",
    "expansion_enabled",
    "policies_for",
    "policy_for_task",
]
