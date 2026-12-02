"""Priority-ordered, group-aware selection for Core 05.

Selection is a bounded greedy pass with three properties:

- **Mandatory first, never cut.** Every mandatory unit is admitted before any
  other unit is considered. If one does not fit, it is reported as a
  shortfall; it is never partially rendered.
- **Groups are indivisible.** A policy needs its table; a foreign key needs
  the object it references. A group is admitted whole or not at all, and a
  partially-admitted group is never produced.
- **Adaptive before omitted.** When a unit does not fit at its current mode,
  a narrower mode is tried (COMPACT, then REFERENCE, then IDENTITY_ONLY) and
  the change is recorded. Only a unit that does not fit even at
  ``IDENTITY_ONLY`` is omitted.

The only ordering score is the budget-priority band; inside a band the order
falls back to the deterministic identity key. No relevance score is mixed
with a cost.
"""

from .token_model import PRIORITY_ORDER, BudgetPriority


class SelectionError(ValueError):
    """Invalid selection input."""


def group_key(identity):
    """Group that must be admitted together, or ``None``.

    Membership is structural, never inferred: a policy, column, constraint or
    index belongs with the table it is attached to. The parent is taken from
    ``subobject`` when present; when it is not, :func:`group_key_for` reads it
    from the unit's own facts.
    """

    kind = identity.kind

    if kind in (
        "policy", "trigger", "column", "constraint", "index",
    ) and identity.subobject is not None:
        return ("parent", identity.schema, identity.subobject)

    return None


def group_key_for(unit):
    """Group key for a unit, reading the parent from its facts if needed.

    The parent table of a policy is a fact the engines established; it is
    used here to keep the policy and its table together. No parent is
    invented when no such fact exists.
    """

    direct = group_key(unit.identity)

    if direct is not None:
        return direct

    if unit.identity.kind not in (
        "policy", "trigger", "constraint", "index",
    ):
        return None

    for fact in unit.facts:
        if fact.kind in ("policy", "attachment", "constraint") and (
            fact.attribute in ("on_table", "policy_on", "constraint_on")
        ):
            parent = fact.value

            if parent.startswith("table:"):
                parent = parent.split(":", 1)[1]

            parts = parent.split(".")

            if len(parts) == 2:
                return ("parent", parts[0], parts[1])

    return None


def build_groups(units_by_key):
    """Map group key -> member identity keys, in deterministic order.

    A group contains its children (policy, column, constraint, index) **and**
    the parent table, because a policy without its table is a misleading
    claim. A group with one member is dropped: a lone child whose parent is
    absent must not be forced to fail.
    """

    groups = {}
    parents = set()

    for key, unit in units_by_key.items():
        group = group_key_for(unit)

        if group is None:
            continue

        groups.setdefault(group, []).append(key)
        parents.add((group[1], group[2]))

    # Include the table itself when it is one of the admitted units.
    for key, unit in units_by_key.items():
        if unit.identity.kind != "table":
            continue

        pair = (unit.identity.schema, unit.identity.name)

        if pair in parents:
            group = ("parent", pair[0], pair[1])

            if key not in groups.get(group, []):
                groups.setdefault(group, []).append(key)

    return {
        group: tuple(sorted(members))
        for group, members in sorted(groups.items())
        if len(members) > 1
    }


def select(candidates, costs, budget, *, modes=None, groups=None):
    """Select units in priority order within ``budget``.

    ``candidates`` is a sequence of ``(identity_key, priority)`` in
    deterministic order. ``costs`` maps ``(identity_key, mode)`` to a cost in
    bytes and, when available, tokens. ``budget`` gives the byte and token
    ceilings. ``groups`` maps a group key to its identity keys.

    Returns ``(selected, decisions, stats)``.
    """

    byte_limit = budget["bytes"]
    token_limit = budget.get("tokens")

    used_bytes = 0
    used_tokens = 0

    selected = []
    decisions = []
    stats = {
        "selected": 0,
        "omitted": 0,
        "downgraded": 0,
        "mandatory_shortfall": 0,
        "bytes_used": 0,
        "tokens_used": 0,
        "token_limit_checked": token_limit is not None,
        "groups_incomplete": 0,
    }

    group_of = _group_index(groups)
    decided = set()

    for key, priority in sorted(
        candidates,
        key=lambda item: (
            PRIORITY_ORDER.index(item[1]),
            item[0],
        ),
    ):
        if key in decided:
            continue

        members = _group_members(key, group_of)

        if len(members) > 1:
            usage = _decide_group(
                members, priority, costs, modes,
                used_bytes, used_tokens, byte_limit, token_limit,
                selected, decisions, decided, stats,
            )

            used_bytes += usage[0]
            used_tokens += usage[1]
            continue

        chosen = _choose(
            key, priority, costs, modes,
            used_bytes, used_tokens, byte_limit, token_limit,
        )

        if chosen is None:
            _omit(key, priority, decisions, stats, "does_not_fit")
            decided.add(key)
            continue

        mode, spent_bytes, spent_tokens = chosen

        if mode != "structured_full" and modes is not None:
            stats["downgraded"] += 1

        used_bytes += spent_bytes

        if spent_tokens is not None:
            used_tokens += spent_tokens

        selected.append((key, mode))
        stats["selected"] += 1
        decided.add(key)

        decisions.append({
            "identity_key": key,
            "priority": priority,
            "selected": True,
            "mode": mode,
            "bytes": spent_bytes,
            "tokens": spent_tokens,
            "reason": "fits",
        })

    stats["bytes_used"] = used_bytes
    stats["tokens_used"] = used_tokens

    return tuple(selected), tuple(decisions), stats


def _group_index(groups):
    index = {}

    for group, members in (groups or {}).items():
        for member in members:
            index[member] = group

    return index


def _group_members(key, group_of):
    group = group_of.get(key)

    if group is None:
        return (key,)

    return tuple(
        member for member in group_of
        if group_of[member] == group
    )


def _decide_group(members, priority, costs, modes, used_bytes, used_tokens,
                  byte_limit, token_limit, selected, decisions, decided,
                  stats):
    """Admit a whole group, or none of it. Returns ``(bytes, tokens)`` used."""

    plan = []

    for member in members:
        # Plan each member at its cheapest mode; the *group* total is tested
        # against the budget below, so a group is admitted whole or not at
        # all rather than one member at a time.
        chosen = _choose(member, priority, costs, modes)

        if chosen is None:
            plan = None
            break

        plan.append((member, chosen))

    if plan is None:
        stats["groups_incomplete"] += 1

        for member in members:
            _omit(
                member, priority, decisions, stats,
                "group_incomplete_does_not_fit",
            )
            decided.add(member)

        return (0, 0)

    total_bytes = sum(item[1][1] for item in plan)
    total_tokens = sum(
        item[1][2] for item in plan if item[1][2] is not None
    )

    if used_bytes + total_bytes > byte_limit:
        _reject_group(members, priority, decisions, decided, stats)
        return (0, 0)

    if (
        token_limit is not None
        and used_tokens + total_tokens > token_limit
    ):
        _reject_group(members, priority, decisions, decided, stats)
        return (0, 0)

    for member, (mode, spent_bytes, spent_tokens) in plan:
        selected.append((member, mode))
        stats["selected"] += 1
        decided.add(member)

        if mode != "structured_full" and modes is not None:
            stats["downgraded"] += 1

        decisions.append({
            "identity_key": member,
            "priority": priority,
            "selected": True,
            "mode": mode,
            "bytes": spent_bytes,
            "tokens": spent_tokens,
            "reason": "fits",
        })

    return (total_bytes, total_tokens)


def _reject_group(members, priority, decisions, decided, stats):
    stats["groups_incomplete"] += 1

    for member in members:
        _omit(member, priority, decisions, stats, "group_does_not_fit")
        decided.add(member)


def _choose(key, priority, costs, modes, used_bytes=None, used_tokens=None,
            byte_limit=None, token_limit=None):
    """Cheapest working mode for one unit that fits the running budget.

    ``None`` when no mode fits. ``used_bytes`` may be ``None`` for a
    cost-only query (used by group planning), in which case the fit check is
    left to the caller.
    """

    for mode in _modes_for(key, priority, modes):
        cost = costs.get((key, mode))

        if cost is None:
            continue

        if used_bytes is not None and (
            used_bytes + cost["bytes"] > byte_limit
        ):
            continue

        if (
            used_bytes is not None
            and token_limit is not None
            and cost.get("tokens") is not None
            and used_tokens + cost["tokens"] > token_limit
        ):
            continue

        return (mode, cost["bytes"], cost.get("tokens"))

    return None


def _omit(key, priority, decisions, stats, reason):
    stats["omitted"] += 1

    if priority is BudgetPriority.MANDATORY:
        stats["mandatory_shortfall"] += 1

    decisions.append({
        "identity_key": key,
        "priority": priority,
        "selected": False,
        "mode": "",
        "bytes": 0,
        "tokens": None,
        "reason": reason,
    })


def _modes_for(key, priority, modes):
    """Modes to try, widest first.

    A mandatory unit is never offered a mode below ``structured_full``:
    protection means its facts stay visible. A non-mandatory unit degrades.
    """

    from .compression_model import CompressionMode

    order = (
        CompressionMode.STRUCTURED_FULL,
        CompressionMode.COMPACT,
        CompressionMode.REFERENCE,
        CompressionMode.IDENTITY_ONLY,
    )

    if priority is BudgetPriority.MANDATORY:
        return (CompressionMode.STRUCTURED_FULL,)

    return order


def utility_density(relevance_score, cost):
    """``relevance / max(1, cost)``; ``None`` when either is missing.

    Provided for a caller that wants to rank *optional* units; the engine's
    own ordering does not use it, because relevance scores and token costs
    are in different units and mixing them would imply a preference the data
    does not support.
    """

    if relevance_score is None or cost is None:
        return None

    if not isinstance(relevance_score, (int, float)):
        return None

    if not isinstance(cost, int) or cost < 0:
        return None

    return relevance_score / max(1, cost)


__all__ = [
    "SelectionError",
    "build_groups",
    "group_key",
    "group_key_for",
    "select",
    "utility_density",
]
