"""Semantic deduplication across the engines (Core 04).

Two records are merged only when they describe the same *fact*: the same
structural identity, the same fact kind, attribute, value and ordinal. The
origins of both are preserved — a fact that Motor 01 and Motor 02 both
established keeps both provenance labels.

What is *never* merged:

- the same name under two schemas;
- two generations of one name;
- two function overloads (different signatures);
- two policies with different declarations;
- two facts that disagree on a single-valued attribute (same attribute,
  different value): both stay, with a ``conflicting_fact_preserved`` loss.

Set-valued attributes — several roles on one policy, several foreign keys on
one table — are several true statements, not a disagreement, and produce no
conflict.

Merging by name similarity alone is not deduplication, it is guessing.
"""

from . import structural_normalizer
from .compression_model import CompressionIdentity, FactOrigin


class DeduplicationError(ValueError):
    """Invalid deduplication input."""


def identity_of(unit):
    return CompressionIdentity.from_unit(unit.identity)


def merge_records(records):
    """Merge records that share a structural identity key.

    ``records`` is an iterable of ``(unit, facts)`` pairs, in deterministic
    order. A record with no facts still produces a unit record.

    Returns ``(units_by_key, merged_counts)`` where ``units_by_key`` maps an
    identity key to ``(identity, unit, facts, origins, evidence, knowledge,
    requirement_ids, protected, external_signals)``.
    """

    merged = {}

    for unit, facts in records:
        identity = identity_of(unit)
        key = identity.key()

        entry = merged.get(key)

        if entry is None:
            merged[key] = {
                "identity": identity,
                "unit": unit,
                "facts": list(facts),
                "origins": _origins_of(unit),
                "evidence": list(unit.evidence),
                "knowledge": unit.knowledge,
                "requirement_ids": set(
                    getattr(unit, "requirement_ids", ()) or ()
                ),
                "protected": bool(getattr(unit, "protected", False)),
                "external_signals": set(
                    getattr(unit, "external_signals", ()) or ()
                ),
                "limitations": set(
                    getattr(unit, "limitations", ()) or ()
                ),
                "fact_origins": {},
            }

            _note_fact_origins(merged[key]["fact_origins"], facts)
            continue

        # Same identity: merge facts, keeping both origins and every site.
        existing = {
            (fact.key(), fact.origin) for fact in entry["facts"]
        }

        for fact in facts:
            signature = (fact.key(), fact.origin)

            if signature in existing:
                continue

            entry["facts"].append(fact)
            existing.add(signature)

        entry["origins"].update(_origins_of(unit))
        entry["requirement_ids"].update(
            getattr(unit, "requirement_ids", ()) or ()
        )
        entry["protected"] = entry["protected"] or bool(
            getattr(unit, "protected", False)
        )
        entry["external_signals"].update(
            getattr(unit, "external_signals", ()) or ()
        )
        entry["limitations"].update(
            getattr(unit, "limitations", ()) or ()
        )

        for item in unit.evidence:
            if item.key() not in {
                each.key() for each in entry["evidence"]
            }:
                entry["evidence"].append(item)

        if entry["knowledge"] == "unknown" and unit.knowledge != "unknown":
            entry["knowledge"] = unit.knowledge

        _note_fact_origins(entry["fact_origins"], facts)

    return merged


def _origins_of(unit):
    """Engines a Core 02 unit records, mapped to ``FactOrigin`` values."""

    names = (getattr(unit, "origin", None),)
    result = set()

    for name in names:
        if name == "dependency_graph":
            result.add(FactOrigin.GRAPH)
        elif name == "structural_state":
            result.add(FactOrigin.AST)
        elif name == "task":
            result.add(FactOrigin.TASK)

    return result or {FactOrigin.AST}


def _note_fact_origins(registry, facts):
    for fact in facts:
        registry.setdefault(fact.key(), set()).add(fact.origin)


def conflicts_in(entry):
    """Groups of facts that disagree on a single-valued attribute."""

    return structural_normalizer.conflicting_values(entry["facts"])


def merged_facts(entry, limits=None):
    """Facts of one merged entry, deduplicated on key *and* origin.

    Two engines establishing the same fact are both kept: the origins differ,
    so each record has its own provenance. Only a repeated (fact, origin)
    pair is a duplicate.
    """

    result = []
    seen = set()

    for fact in entry["facts"]:
        signature = (fact.key(), fact.origin)

        if signature in seen:
            continue

        seen.add(signature)
        result.append(fact)

    return tuple(result)


def deduplicate_across(fact_sets):
    """Deduplicate a flat sequence of fact sequences by key.

    Returns ``(unique_facts, removed)``. ``removed`` is the number of facts
    that repeated an earlier key. Used where units are already merged and only
    fact duplication remains.
    """

    unique = []
    seen = set()
    removed = 0

    for facts in fact_sets:
        for fact in facts:
            key = (fact.key(), fact.origin)

            if key in seen:
                removed += 1
                continue

            seen.add(key)
            unique.append(fact)

    return tuple(unique), removed


def fact_key_set(facts):
    return frozenset((fact.key(), fact.origin) for fact in facts)


def same_identity(a, b):
    """True only for an identical structural identity."""

    return identity_of(a).key() == identity_of(b).key()


__all__ = [
    "DeduplicationError",
    "conflicts_in",
    "deduplicate_across",
    "fact_key_set",
    "identity_of",
    "merge_records",
    "merged_facts",
    "same_identity",
]
