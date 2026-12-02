"""Budget allocation for Core 05.

Allocation is priority-first, then category-weighted. It has three rules:

1. **Mandatory first.** Every token a mandatory unit needs is reserved before
   any optional unit competes. If the mandatory units do not fit the window,
   the run reports ``mandatory_budget_insufficient`` — it does not silently
   drop one and claim success.
2. **No universal percentages.** Category weights come from the task's
   intents. A task may define none, in which case categories share the
   remaining budget evenly.
3. **Unused capacity redistributes.** A category that needs less than its
   share returns the difference to a shared pool for the next priority band.

Token figures are ``None`` when no count is available; allocation then works
in bytes only, and the report says so.
"""

from .token_model import (
    PRIORITY_ORDER,
    BudgetAllocation,
    BudgetPriority,
    ContextBudget,
)

#: Task intent -> categories that intent cares about, with a relative weight.
#: Weights are relative within one task, not percentages of the window.
CATEGORY_WEIGHTS = {
    "rls_review": {
        "security_evidence": 4.0, "structural_facts": 3.0,
        "metadata": 1.0, "diagnostics": 1.0,
    },
    "security_review": {
        "security_evidence": 4.0, "structural_facts": 3.0,
        "metadata": 1.0, "diagnostics": 1.0,
    },
    "authorization_review": {
        "security_evidence": 4.0, "structural_facts": 2.0,
        "metadata": 1.0,
    },
    "dependency_analysis": {
        "dependencies": 4.0, "structural_facts": 3.0,
        "metadata": 1.0,
    },
    "migration_preflight": {
        "diagnostics": 4.0, "structural_facts": 3.0,
        "dependencies": 2.0, "operational_context": 2.0,
    },
    "integrity_review": {
        "integrity_evidence": 4.0, "structural_facts": 3.0,
        "dependencies": 2.0,
    },
    "error_investigation": {
        "diagnostics": 3.0, "structural_facts": 3.0,
        "dependencies": 2.0, "historical_context": 1.0,
    },
    "historical_inspection": {
        "historical_context": 4.0, "structural_facts": 2.0,
        "metadata": 1.0,
    },
}

#: Intent -> the unit kinds it mainly protects. Used to tag a unit with a
#: category so allocation can weigh it.
_KIND_CATEGORY = {
    "policy": "security_evidence",
    "role": "security_evidence",
    "table": "structural_facts",
    "view": "structural_facts",
    "materialized_view": "structural_facts",
    "column": "structural_facts",
    "index": "integrity_evidence",
    "constraint": "integrity_evidence",
    "function": "structural_facts",
    "trigger": "structural_facts",
    "sequence": "structural_facts",
    "type": "structural_facts",
    "schema": "metadata",
    "migration": "historical_context",
    "diagnostic": "diagnostics",
    "evidence": "metadata",
}


def category_of(identity):
    return _KIND_CATEGORY.get(identity.kind, "metadata")


def weights_for(intents):
    """Relative category weights for a task's intents.

    Multiple intents are summed and then normalized to sum 1.0, so a second
    intent redistributes the same budget instead of enlarging it.
    """

    combined = {}

    for intent in intents or ():
        for category, weight in CATEGORY_WEIGHTS.get(intent, {}).items():
            combined[category] = combined.get(category, 0.0) + weight

    if not combined:
        return {}

    total = sum(combined.values())

    return {
        category: weight / total
        for category, weight in sorted(combined.items())
    }


def reservations_for(budget):
    """Reservation records mirroring a :class:`ContextBudget`."""

    from .token_model import BudgetReservation

    records = []

    for purpose, value in (
        ("instructions", budget.instruction_reserve),
        ("history", budget.history_reserve),
        ("tools", budget.tool_reserve),
        ("response", budget.response_reserve),
        ("metadata", budget.metadata_reserve),
        ("safety_margin", budget.safety_margin),
    ):
        if value:
            records.append(BudgetReservation(purpose=purpose, tokens=value))

    return tuple(records)


def allocate(budget, units_by_priority, intents, costs):
    """Split the available token budget by priority and category.

    ``units_by_priority`` maps a ``BudgetPriority`` to unit identity keys.
    ``costs`` maps an identity key to its cost in tokens (``None`` when no
    token count is available).

    Returns ``(allocations, report)``. ``report`` carries the totals the
    engine needs: ``mandatory_shortfall`` is the number of mandatory units
    that could not be covered.
    """

    if not isinstance(budget, ContextBudget):
        raise ValueError("ContextBudget required")

    available = budget.available_tokens()

    allocations = []
    report = {
        "available_tokens": available,
        "mandatory_cost": 0,
        "mandatory_shortfall": 0,
        "allocated": 0,
        "unallocated": 0,
        "counts_available": available is not None,
    }

    if available is None:
        # No window: allocation only records category intent, never a token
        # number it cannot justify.
        for priority in PRIORITY_ORDER:
            keys = units_by_priority.get(priority, ())

            if not keys:
                continue

            allocations.append(BudgetAllocation(
                category=str(priority),
                priority=priority,
                tokens=None,
                units=len(keys),
            ))

        return tuple(allocations), report

    mandatory_keys = units_by_priority.get(BudgetPriority.MANDATORY, ())

    mandatory_cost = sum(
        cost for cost in (costs.get(key) for key in mandatory_keys)
        if cost is not None
    )

    report["mandatory_cost"] = mandatory_cost

    uncovered = [
        key for key in mandatory_keys
        if costs.get(key) is None or costs.get(key) > available
    ]

    report["mandatory_shortfall"] = len(uncovered)

    if mandatory_keys:
        allocations.append(BudgetAllocation(
            category="mandatory",
            priority=BudgetPriority.MANDATORY,
            tokens=min(mandatory_cost, available),
            units=len(mandatory_keys),
        ))

        report["allocated"] += min(mandatory_cost, available)

    remaining = max(0, available - mandatory_cost)

    weights = weights_for(intents)

    for priority in (
        BudgetPriority.HIGH_PRIORITY,
        BudgetPriority.SUPPORTING,
        BudgetPriority.OPTIONAL,
    ):
        keys = units_by_priority.get(priority, ())

        if not keys:
            continue

        if not weights:
            share = remaining // max(1, len(keys))

            allocations.append(BudgetAllocation(
                category=str(priority),
                priority=priority,
                tokens=min(remaining, share * len(keys)),
                units=len(keys),
            ))

            spent = min(remaining, share * len(keys))
            remaining -= spent
            report["allocated"] += spent
            continue

        by_category = {}

        for key in keys:
            category = key[0] if isinstance(key, tuple) else "metadata"
            by_category.setdefault(category, []).append(key)

        for category, category_keys in sorted(by_category.items()):
            weight = weights.get(category, 0.0)

            allocated = int(remaining * weight)

            if not weight:
                # A category the task does not weigh gets one fair share of
                # what is left, so a legitimate unit is never starved purely
                # because its kind is absent from the weighting table.
                allocated = remaining // max(1, len(by_category))

            spent = min(remaining, allocated)

            allocations.append(BudgetAllocation(
                category=category,
                priority=priority,
                tokens=spent,
                units=len(category_keys),
            ))

            remaining -= spent
            report["allocated"] += spent

    report["unallocated"] = remaining

    return tuple(allocations), report


def redistribute(spent, allocated):
    """Capacity a category did not use, returned to the shared pool."""

    if allocated is None or spent is None:
        return 0

    return max(0, allocated - spent)


__all__ = [
    "CATEGORY_WEIGHTS",
    "allocate",
    "category_of",
    "redistribute",
    "reservations_for",
    "weights_for",
]
