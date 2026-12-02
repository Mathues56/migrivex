"""Final budget verification for Core 05.

Selection estimates cost unit by unit. The final rendering is what actually
ships, and its cost can differ from the sum of parts — concatenation adds
separators, and a tokenizer is not additive across a joined text. So the
verifier measures the *rendered* content and, if it is over budget, removes
whole optional units and re-measures. The loop is bounded by ``max_recounts``
and never fragments a unit.
"""

from .token_model import TokenCountMode


class VerificationError(ValueError):
    """Invalid verification input."""


def verify(render, order, count, limits, groups=None):
    """Measure the final rendering and drop whole units until it fits.

    ``render`` is a callable taking a sequence of identity keys and returning
    the rendered text. ``order`` is the ordered sequence of
    ``(identity_key, priority, mandatory)`` from selection. ``count`` is a
    callable returning a :class:`TokenCount` for a string. ``groups`` maps a
    group key to its identity keys; a group is removed whole or kept whole.

    Returns ``(final_text, kept, dropped, counts, recount_count,
    within_limits)``.
    """

    if not callable(render) or not callable(count):
        raise VerificationError("render and count must be callable")

    max_bytes = limits["bytes"]
    max_tokens = limits.get("tokens")
    max_recounts = limits["max_recounts"]

    priority = {key: (band, mandatory) for key, band, mandatory in order}

    group_of = {}

    for group, members in (groups or {}).items():
        for member in members:
            group_of[member] = group

    kept = [key for key, _band, _mandatory in order]
    dropped = []
    recount = 0
    text = ""
    result = None

    while True:
        text = render(kept)
        result = count(text)
        recount += 1

        within_bytes = len(text.encode("utf-8")) <= max_bytes
        within_tokens = _within_tokens(result, max_tokens)

        if within_bytes and within_tokens:
            return (
                text, tuple(kept), tuple(dropped), result, recount, True,
            )

        if recount >= max_recounts:
            return (
                text, tuple(kept), tuple(dropped), result, recount, False,
            )

        victim = _victim(kept, priority, group_of)

        if victim is None:
            return (
                text, tuple(kept), tuple(dropped), result, recount, False,
            )

        for key in victim:
            kept.remove(key)
            dropped.append(key)


def _within_tokens(result, max_tokens):
    if max_tokens is None:
        return True

    if result.mode is TokenCountMode.EXACT:
        return (result.tokens or 0) <= max_tokens

    if result.mode is TokenCountMode.ESTIMATED:
        # An estimate must clear the limit and its documented upper spread,
        # otherwise a budget claim would rest on a guess.
        upper = result.spread[1] if result.spread else result.tokens or 0
        return upper <= max_tokens

    # UNAVAILABLE: no token limit can be verified.
    return False


def _victim(kept, priority, group_of):
    """The whole optional group/unit to drop, or ``None``.

    A group is returned as a tuple so the caller removes it atomically; a
    lone unit is a one-element tuple.
    """

    for key in sorted(kept, reverse=True):
        entry = priority.get(key)

        if entry is None:
            continue

        _band, mandatory = entry

        if mandatory:
            continue

        group = group_of.get(key)

        if group is None:
            return (key,)

        members = tuple(
            member for member in kept
            if group_of.get(member) == group
        )

        if any(priority.get(member, (None, True))[1] for member in members):
            # A mandatory member pins the whole group: drop nothing here.
            continue

        return members

    return None


__all__ = [
    "VerificationError",
    "verify",
]
