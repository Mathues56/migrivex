"""Requirement verification against facts (Core 06).

This is where defect B is fixed. Core 05 counted a requirement as satisfied
when a *unit linked by category* was selected. That is association, not
satisfaction. Here a requirement is satisfied only when a selected unit
carries the **fact** the requirement is about.

The fact each category needs is declared in ``REQUIREMENT_FACTS``. A
requirement whose category has no fact spec is ``UNSUPPORTED`` — the model
cannot verify it, which is different from it being satisfied.
"""

from .evidence_model import RequirementStatus

#: Category -> (fact kind, fact attribute) that establishes it, or a tuple of
#: acceptable (kind where the *value* must also carry a token) specs.
REQUIREMENT_FACTS = {
    # table identity: a column fact or the identity facts of a table.
    "table_definition": ("identity", "kind"),
    "object_identity": ("identity", "kind"),
    # RLS "state" is the enabled/disabled/forced fact, not the policy.
    "rls_state": ("security", "rls"),
    "policies": ("policy", "on_table"),
    "roles": ("authorization", "policy_role"),
    "grants": ("authorization", "acl"),
    "security_evidence": ("expression", "policy_expression"),
    "dependencies": ("dependency", "foreign_key"),
    "direct_dependencies": ("dependency", "foreign_key"),
    "constraints": ("constraint", "constraint"),
    "integrity_evidence": ("constraint", "constraint"),
    "columns": ("column", "column"),
    "indexes": ("index", "index_column"),
    "column_type": ("column_type", "type"),
}

#: Categories the model cannot verify from the selected facts.
_UNVERIFIABLE = frozenset({
    "graph_coverage",
    "budget_statement",
    "clarification",
    "postgres_version",
    "error_code",
    "migration_evidence",
    "migration_files",
    "migration_statements",
    "historical_state",
    "locks",
    "lock_modes",
    "operations",
    "compatibility",
    "compatibility_dimensions",
    "diagnostics",
    "consolidated_diagnostics",
    "rewrite_status",
    "scan_status",
    "transaction_context",
    "related_migration",
    "related_operation",
    "error_evidence",
    "error_target",
    "error_target_kind",
})


class VerificationError(ValueError):
    """Invalid verification input."""


def verify_requirement(requirement, facts_by_unit, selected_keys):
    """Check one requirement against the selected units' facts.

    ``facts_by_unit`` maps an identity key to its sequence of semantic facts
    (from the Core 04 units). ``selected_keys`` is the set of identity keys
    the final context contains.

    Returns an :class:`EvidenceRequirement`.
    """

    from .evidence_model import EvidenceRequirement

    category = requirement.category

    if category in _UNVERIFIABLE:
        return EvidenceRequirement(
            requirement_id=requirement.requirement_id,
            category=category,
            priority=str(requirement.priority),
            status=RequirementStatus.UNSUPPORTED,
            reason="category_is_not_verifiable_within_the_model",
            missing_facts=(f"verifier:{category}",),
        )

    spec = REQUIREMENT_FACTS.get(category)

    if spec is None:
        return EvidenceRequirement(
            requirement_id=requirement.requirement_id,
            category=category,
            priority=str(requirement.priority),
            status=RequirementStatus.UNSUPPORTED,
            reason="no_fact_spec_for_category",
            missing_facts=(f"spec:{category}",),
        )

    kind, attribute = spec

    supporting = []

    for key in selected_keys:
        for fact in facts_by_unit.get(key, ()):
            if fact.kind == kind and fact.attribute == attribute:
                supporting.append(key)
                break

    if not supporting:
        # Association without the fact is the case Core 05 got wrong.
        return EvidenceRequirement(
            requirement_id=requirement.requirement_id,
            category=category,
            priority=str(requirement.priority),
            status=RequirementStatus.UNSATISFIED,
            reason="linked_units_selected_but_no_supporting_fact",
            missing_facts=(f"{kind}.{attribute}",),
        )

    return EvidenceRequirement(
        requirement_id=requirement.requirement_id,
        category=category,
        priority=str(requirement.priority),
        status=RequirementStatus.SATISFIED,
        reason="supporting_fact_present_in_selected_context",
        supporting_units=tuple(sorted(supporting)),
    )


def verify_all(requirements, facts_by_unit, selected_keys, limits=None):
    """Verify a sequence of requirements, bounded by ``limits``."""

    selected = frozenset(selected_keys)

    results = []

    for requirement in requirements:
        if limits is not None and len(results) >= limits.max_requirements:
            break

        results.append(
            verify_requirement(requirement, facts_by_unit, selected)
        )

    return tuple(results)


def counts_by_status(results):
    """Tally each status, for coverage and metrics."""

    tally = {}

    for item in results:
        tally[item.status] = tally.get(item.status, 0) + 1

    return tally


__all__ = [
    "REQUIREMENT_FACTS",
    "VerificationError",
    "counts_by_status",
    "verify_all",
    "verify_requirement",
]
