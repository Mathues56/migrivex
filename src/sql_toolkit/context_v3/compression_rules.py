"""Compression rules: what may be dropped, merged or kept (Core 04).

Rules are conservative data. Each one either keeps a fact or records exactly
what was lost. Nothing here decides that two *different* facts are
equivalent: deduplication only removes a fact whose normalized key repeats.

The five information classes:

- ``PROTECTED``    must appear in the rendering at any mode that renders
                   facts; dropping it is a loss with a mandatory reason.
- ``COMPRESSIBLE`` may be shortened or merged when it adds no fact.
- ``REFERENCEABLE`` may be replaced by a pointer when evidence exists.
- ``OPTIONAL``     may be omitted without reporting a loss.
- ``UNKNOWN``      is kept but marked; absence is never turned into a value.
"""

from . import structural_normalizer
from .compression_model import (
    CompressionLimits,
    CompressionLoss,
    CompressionMode,
    InformationClass,
    SemanticFact,
)


class CompressionRuleError(ValueError):
    """An invalid rule input."""


def classify_tasks(classification):
    """Intents a compression run must protect facts for."""

    if classification is None:
        return ()

    return tuple(str(item.intent) for item in classification.intents)


def mandatory_requirement_ids(classification):
    """MANDATORY requirement ids, by ``TaskPriority``."""

    from .task_model import TaskPriority

    if classification is None:
        return frozenset()

    return frozenset(
        requirement.requirement_id
        for requirement in classification.requirements
        if requirement.priority is TaskPriority.MANDATORY
    )


def unit_is_protected(unit, mandatory_ids):
    """A unit carrying a MANDATORY requirement link is protected."""

    return bool(mandatory_ids.intersection(unit.requirement_ids))


def choose_mode(unit, *, protected, mode):
    """Resolve the rendering mode for one unit.

    The caller's mode is a ceiling, not an override of protection: a protected
    unit is never rendered below ``STRUCTURED_FULL`` unless the caller
    explicitly asked for a narrower mode *and* accepted the loss record. Here
    a protected unit is always rendered in full, because the point of
    protection is that a mandatory fact survives.
    """

    if mode is None:
        return (
            CompressionMode.STRUCTURED_FULL
            if protected else CompressionMode.COMPACT
        )

    if protected and mode is not CompressionMode.STRUCTURED_FULL:
        return CompressionMode.STRUCTURED_FULL

    return mode


def deduplicate_facts(facts, limitations=None):
    """Remove facts whose normalized key *and* origin repeat.

    Returns ``(kept, losses)``. The first occurrence wins — declarations come
    in migration order, so the earliest is the one that introduced the fact.
    A second engine establishing the same fact is kept: it has its own
    provenance and is not a duplicate. Conflicting facts (same
    subject/attribute, different value on a single-valued attribute) are also
    kept, as a preserved conflict. Set-valued attributes — several roles on
    one policy, several keys on one table — are not conflicts.
    """

    kept = []
    seen = {}
    losses = []

    for fact in facts:
        signature = (fact.key(), fact.origin)

        if signature in seen:
            losses.append((
                fact, "duplicate_fact_removed",
                (
                    f"{fact.render()} already established by "
                    f"{seen[signature]}"
                ),
            ))
            continue

        seen[signature] = fact.origin
        kept.append(fact)

    for group in structural_normalizer.conflicting_values(kept):
        losses.append((
            group[0], "conflicting_fact_preserved",
            f"{group[0].attribute} has more than one declared value",
        ))

    return tuple(kept), tuple(losses)


def losses_for_mode(unit, mode, kept_facts, all_facts):
    """Losses implied by rendering one unit at ``mode``."""

    losses = []
    dropped = len(all_facts) - len(kept_facts)

    if mode is CompressionMode.STRUCTURED_FULL:
        if dropped:
            losses.append((
                unit, "compressed_representation",
                f"{dropped} fact(s) not rendered",
            ))
        return tuple(losses)

    if mode is CompressionMode.IDENTITY_ONLY:
        losses.append((
            unit, "identity_only_rendering",
            f"{len(all_facts)} fact(s) reduced to identity",
        ))
        return tuple(losses)

    if mode is CompressionMode.REFERENCE:
        losses.append((
            unit, "referenced_to_origin",
            f"{len(all_facts)} fact(s) available only at the evidence site",
        ))
        return tuple(losses)

    # COMPACT
    if dropped:
        losses.append((
            unit, "compressed_representation",
            f"{dropped} duplicate fact(s) not repeated",
        ))

    return tuple(losses)


def protected_facts_rendered(facts, mode):
    """True when every PROTECTED fact appears at this mode."""

    if mode in (
        CompressionMode.STRUCTURED_FULL, CompressionMode.COMPACT,
    ):
        return True

    # REFERENCE and IDENTITY_ONLY do not render facts; the caller decides
    # whether that is acceptable for a protected unit (it is not, which is
    # why ``choose_mode`` keeps protected units in full).
    return not any(
        item.classification is InformationClass.PROTECTED
        for item in facts
    )


def output_budget_exceeded(content, limits):
    if not isinstance(limits, CompressionLimits):
        raise CompressionRuleError("CompressionLimits required")

    return len(content.encode("utf-8")) > limits.max_output_bytes


def truncate_to_bytes(text, max_bytes):
    """Cut ``text`` to ``max_bytes`` UTF-8 bytes on a character boundary.

    Kept only for callers that need raw text; the engine does **not** use it,
    because cutting at a character boundary is not cutting at a *semantic*
    boundary: an identifier or fact can still be split in half. The engine
    admits whole units instead (see ``admit_by_bytes``).
    """

    encoded = text.encode("utf-8")

    if len(encoded) <= max_bytes:
        return text, False

    if max_bytes <= 0:
        return "", True

    cut = encoded[:max_bytes]

    while cut:
        try:
            return cut.decode("utf-8"), True
        except UnicodeDecodeError:
            cut = cut[:-1]

    return "", True


def admit_by_bytes(units, blocks, max_bytes):
    """Admit whole unit blocks while they fit, atomically.

    ``units`` and ``blocks`` are parallel sequences: one rendered block per
    unit, in the same order. Blocks are joined by the renderer with two
    newlines, so the separator of an admitted block is charged too. A block
    that does not fit is not cut: it is skipped whole, and every later block
    that is smaller may still be admitted, so one oversized mandatory unit
    does not silence the rest.

    Returns ``(admitted_indices, text, dropped_indices, truncated)``. The
    text is a prefix-compatible re-join of the admitted blocks, so a renderer
    and this function agree on the bytes.
    """

    sizes = [len(block.encode("utf-8")) for block in blocks]

    admitted = []
    dropped = []
    used = 0

    for index, size in enumerate(sizes):
        separator = 0 if not admitted else len(b"\n\n")

        if used + size + separator <= max_bytes:
            admitted.append(index)
            used += size + separator
            continue

        dropped.append(index)

    text = "\n\n".join(blocks[index] for index in admitted)

    return (
        tuple(admitted),
        text,
        tuple(dropped),
        bool(dropped),
    )


def block_bytes(block):
    return len(block.encode("utf-8"))


def loss_record(identity_key, unit_or_fact, kind, detail):
    """Build a :class:`CompressionLoss` from a rule outcome."""

    return CompressionLoss(
        identity_key=identity_key,
        kind=kind,
        detail=detail,
    )


def fact_limit_reached(count, limits):
    return count >= limits.max_facts


def sorted_facts(facts):
    """Deterministic ordering used before rendering and hashing."""

    return tuple(sorted(
        facts,
        key=lambda item: (
            item.kind,
            item.ordinal if item.ordinal >= 0 else 2**31,
            item.attribute,
            item.value,
        ),
    ))


def fact_signature(fact):
    """Stable signature of one fact, for comparison and deduplication."""

    if not isinstance(fact, SemanticFact):
        raise CompressionRuleError("SemanticFact required")

    return fact.key()


__all__ = [
    "CompressionRuleError",
    "admit_by_bytes",
    "block_bytes",
    "choose_mode",
    "classify_tasks",
    "deduplicate_facts",
    "fact_limit_reached",
    "fact_signature",
    "loss_record",
    "losses_for_mode",
    "mandatory_requirement_ids",
    "output_budget_exceeded",
    "protected_facts_rendered",
    "sorted_facts",
    "truncate_to_bytes",
    "unit_is_protected",
]
