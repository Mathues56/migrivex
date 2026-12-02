"""Exact identity matching for Context Optimizer V3, Core 02.

An exact match is structural identity, not text similarity:

- ``public.orders`` matches only the table ``public.orders``;
- ``billing.orders`` and ``public.order_items`` do not;
- a schema-less target matches the same name only when it is unique, and is
  otherwise reported as ambiguous rather than guessed;
- a quoted identifier keeps its exact spelling, so ``"Orders"`` is not
  ``orders``.

A partial textual match is never promoted to identity here; that is what the
lexical ranker is for, and the two signals stay separate so a reader can see
which one fired.
"""

from .relevance_model import UNIT_KINDS
from .task_model import TaskTarget

#: Target kind -> acceptable unit kinds. ``None`` means the target's kind
#: restricts nothing beyond ``UNKNOWN``.
_KIND_COMPATIBILITY = {
    "table": ("table",),
    "view": ("view",),
    "materialized_view": ("materialized_view",),
    "function": ("function",),
    "index": ("index",),
    "constraint": ("constraint",),
    "policy": ("policy",),
    "schema": ("schema",),
    "role": ("role",),
    "sequence": ("sequence",),
    "type": ("type",),
    "trigger": ("trigger",),
    "column": ("column",),
    "unknown": UNIT_KINDS,
}


def _fold(value):
    return value if value is None else value.lower()


def match_target(target, units):
    """Return ``(matches, reason)`` for one task target.

    ``matches`` are unit identity keys in corpus order. ``reason`` is one of
    ``"exact"``, ``"schema_not_stated"``, ``"ambiguous"`` or ``"none"``.
    """

    if not isinstance(target, TaskTarget):
        raise TypeError("TaskTarget required")

    if target.column is not None:
        return _match_column(target, units)

    allowed = _KIND_COMPATIBILITY.get(target.kind.value, UNIT_KINDS)

    wanted_name = target.name if target.quoted else _fold(target.name)

    exact = [
        unit for unit in units
        if unit.identity.kind in allowed
        and _same(unit.identity.name, wanted_name, target.quoted)
        and (
            target.schema is None
            or _same(unit.identity.schema, target.schema, target.quoted)
        )
    ]

    if not exact:
        return (), "none"

    if target.schema is None:
        schemas = {
            unit.identity.schema for unit in exact
            if unit.identity.schema is not None
        }

        if len(schemas) > 1:
            # Two different objects share the name; selecting one would be a
            # guess. Every candidate is returned so a later core can show the
            # choice rather than hide it.
            return (
                tuple(unit.identity_key() for unit in exact),
                "ambiguous",
            )

        return (
            tuple(unit.identity_key() for unit in exact),
            "schema_not_stated",
        )

    return tuple(unit.identity_key() for unit in exact), "exact"


def _match_column(target, units):
    table = target.name if target.quoted else _fold(target.name)
    column = target.column if target.quoted else _fold(target.column)

    exact = [
        unit for unit in units
        if unit.identity.kind == "column"
        and _same(unit.identity.name, column, target.quoted)
        and _same(unit.identity.subobject, table, target.quoted)
        and (
            target.schema is None
            or _same(unit.identity.schema, target.schema, target.quoted)
        )
    ]

    if not exact:
        return (), "none"

    if target.schema is None:
        schemas = {
            unit.identity.schema for unit in exact
            if unit.identity.schema is not None
        }

        if len(schemas) > 1:
            return (
                tuple(unit.identity_key() for unit in exact),
                "ambiguous",
            )

        return (
            tuple(unit.identity_key() for unit in exact),
            "schema_not_stated",
        )

    return tuple(unit.identity_key() for unit in exact), "exact"


def _same(value, wanted, quoted):
    if value is None or wanted is None:
        return False

    if quoted:
        return value == wanted

    return value == wanted or value.lower() == wanted.lower()


def exact_ranking(classification, units):
    """Return ``(ranking, scores, matches_by_target)``.

    The ranking keeps corpus order inside one target group and groups by the
    order the request mentioned the targets, so the result is deterministic
    and explains itself.
    """

    ranking = []
    seen = set()
    matches_by_target = {}

    for target in classification.targets:
        matches, reason = match_target(target, units)

        matches_by_target[target.qualified_name()] = {
            "reason": reason,
            "count": len(matches),
        }

        for key in matches:
            if key in seen:
                continue

            seen.add(key)
            ranking.append(key)

    scores = tuple(
        (key, 1.0 / (index + 1))
        for index, key in enumerate(ranking)
    )

    return tuple(ranking), scores, matches_by_target


def exact_keys(classification, units):
    """Identity keys matched exactly, without ordering metadata."""

    return exact_ranking(classification, units)[0]


def annotate(units, classification):
    """Attach ``exact_target_match`` facts to units, for reason reporting."""

    keys = set(exact_keys(classification, units))

    return frozenset(keys)


__all__ = [
    "annotate",
    "exact_keys",
    "exact_ranking",
    "match_target",
]
