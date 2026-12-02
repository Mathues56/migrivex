"""Deterministic rendering catalogue for Core 04.

A rendering is text an agent reads. It is never SQL: no statement here would
parse, and none is intended to. Each mode is a different amount of the *same*
facts.

The baseline used for a reduction percentage is the same admitted units
rendered at ``STRUCTURED_FULL`` — not the source migrations. Comparing against
the source would credit the compressor for facts the engines never extracted
and would exclude report metadata; comparing full-vs-rendered measures only
what the rendering itself changed.
"""

from .compression_model import CompressionMode

#: Attribute labels, in the order a compact fact is shown. Unknown attributes
#: fall through to their raw name.
_ATTRIBUTE_ORDER = {
    "kind": 0,
    "name": 1,
    "schema": 2,
    "subobject": 3,
    "signature": 4,
    "generation": 5,
    "knowledge": 6,
    "quoted": 7,
    "column": 10,
    "column_name": 11,
    "column_type": 12,
    "type": 13,
    "not_null": 14,
    "default": 15,
    "constraint": 20,
    "constraint_name": 21,
    "constraint_reference": 22,
    "foreign_key": 23,
    "foreign_key_column": 24,
    "table": 25,
    "method": 26,
    "unique": 27,
    "expression_index": 28,
    "predicate": 29,
    "on_table": 30,
    "command": 31,
    "permissive": 32,
    "role": 33,
    "policy_role": 34,
    "using": 35,
    "with_check": 36,
    "rls": 37,
    "acl": 38,
    "ownership": 39,
    "security": 40,
    "search_path": 41,
    "returns": 42,
    "argument_type": 43,
    "return_type": 44,
    "language": 45,
    "dependency": 50,
}


def _attribute_rank(attribute):
    base = attribute.split(".")[0]
    return (_ATTRIBUTE_ORDER.get(base, 100), attribute)


def _facts_for(unit, mode):
    """Facts a mode renders for one unit."""

    ordered = unit.ordered_facts()

    if mode is CompressionMode.STRUCTURED_FULL:
        return ordered

    if mode is CompressionMode.COMPACT:
        return tuple(
            fact for fact in ordered
            if not _is_identity_duplicate(fact)
        )

    return ()


def _is_identity_duplicate(fact):
    """``identity.kind``/``identity.name`` repeat the unit header."""

    return (
        fact.kind == "identity"
        and fact.attribute in ("kind", "name")
    )


def render_unit(unit, mode=None):
    """Render one unit at ``mode`` (default: the unit's own mode)."""

    mode = unit.mode if mode is None else mode

    header = f"{unit.identity.label()}"

    if mode is CompressionMode.IDENTITY_ONLY:
        return header

    if mode is CompressionMode.REFERENCE:
        evidence = _evidence_text(unit)

        if evidence:
            return f"{header} @ {evidence}"

        return header

    facts = _facts_for(unit, mode)

    if not facts:
        return header

    lines = [header]

    if mode is CompressionMode.STRUCTURED_FULL:
        for fact in sorted(
            facts,
            key=lambda item: (_attribute_rank(item.attribute),
                              item.ordinal, item.value),
        ):
            lines.append(f"  {fact.kind}.{fact.render()}")

        return "\n".join(lines)

    # COMPACT: identity facts move into the header, so they are not repeated
    # under every line. Every remaining fact is still shown; only the
    # ``kind.attribute =`` wrapper is dropped.
    for fact in sorted(
        (item for item in facts if item.kind != "identity"),
        key=lambda item: (_attribute_rank(item.attribute),
                          item.ordinal, item.value),
    ):
        lines.append(f"  {_compact_fact(fact)}")

    return "\n".join(lines)


def _compact_fact(fact):
    """Short rendering of one non-identity fact.

    Constraints keep their ordinal so two constraints of one type stay
    distinct. Nothing protected is shortened away.
    """

    if fact.kind == "column":
        return fact.value

    if fact.kind == "constraint":
        return (
            f"{fact.value} #{fact.ordinal}"
            if fact.ordinal >= 0 else fact.value
        )

    return fact.render()


def _evidence_text(unit):
    if not unit.evidence:
        return ""

    first = unit.evidence[0]

    text = f"{first.file}:{first.line}:{first.column}"

    if len(unit.evidence) > 1:
        text = f"{text} (+{len(unit.evidence) - 1})"

    return text


def render_content(units):
    """Render every unit at its own mode, one block each, stable order."""

    blocks = [render_unit(unit) for unit in units]

    return "\n\n".join(block for block in blocks if block)


def render_structured_full(units):
    """Render every unit at ``STRUCTURED_FULL`` — the byte baseline."""

    blocks = [
        render_unit(unit, CompressionMode.STRUCTURED_FULL)
        for unit in units
    ]

    return "\n\n".join(block for block in blocks if block)


def estimate_full_bytes(units):
    """UTF-8 length of the structured baseline."""

    return len(render_structured_full(units).encode("utf-8"))


__all__ = [
    "render_content",
    "render_structured_full",
    "render_unit",
]
