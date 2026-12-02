"""Reciprocal Rank Fusion for Context Optimizer V3, Core 02.

RRF combines rankings that share no common score scale:

    RRF(d) = sum over rankings of 1 / (k + rank(d))

``k = 60`` is the value from the published RRF work. Only positions are used:
BM25 scores and PageRank scores are never added to each other, because a
BM25 score is not a probability and a PageRank score is a share of a random
walk's mass.

Identities appear in one ranking at most; a duplicate is an error rather than
a silent double count. Identities missing from a ranking simply contribute
nothing from it, which is the intended behaviour.
"""

import math

from .relevance_model import RankingSignal


class RankFusionError(ValueError):
    """An invalid fusion input."""


def validate_k(k=60):
    if isinstance(k, bool) or not isinstance(k, (int, float)):
        raise RankFusionError("k must be a number")

    if not math.isfinite(k):
        raise RankFusionError("k must be finite")

    if k < 0:
        raise RankFusionError("k must be non-negative")

    return float(k)


def reciprocal_rank_fusion(rankings, k=60, *, max_rankings=4,
                           max_comparisons=200000):
    """Fuse ``rankings`` into ``(ordered keys, score pairs, statistics)``.

    ``rankings`` is an iterable of sequences of identity keys. Each key may
    appear at most once per ranking.
    """

    k = validate_k(k)

    rankings = tuple(rankings)

    if len(rankings) > max_rankings:
        raise RankFusionError("Too many rankings to fuse")

    scores = {}
    comparisons = 0
    seen_keys = set()

    for raw_ranking in rankings:
        seen = set()

        for position, key in enumerate(tuple(raw_ranking), start=1):
            if not isinstance(key, tuple):
                raise RankFusionError(
                    "Ranking entries must be identity keys"
                )

            if key in seen:
                raise RankFusionError("duplicate identity in ranking")

            seen.add(key)
            seen_keys.add(key)
            comparisons += 1

            if comparisons > max_comparisons:
                raise RankFusionError("Ranking work exceeds the limit")

            scores[key] = scores.get(key, 0.0) + 1.0 / (k + position)

    ordered = sorted(
        scores.items(),
        key=lambda item: (-item[1], item[0]),
    )

    return (
        tuple(key for key, _ in ordered),
        tuple((key, value) for key, value in ordered),
        {
            "k": k,
            "rankings": len(rankings),
            "identities": len(seen_keys),
            "comparisons": comparisons,
        },
    )


def signal_from_ranking(name, ranking, scores=None, parameters=(), notes=()):
    """Build a :class:`RankingSignal` from one algorithm's output.

    ``ranking`` entries may be graph nodes or identity keys; both are accepted
    because the engine converts graph nodes to identity keys before fusion.
    The signal is stored with the same keys it will be fused with.
    """

    return RankingSignal(
        name=name,
        ranking=tuple(ranking),
        scores=tuple(scores or ()),
        parameters=tuple(parameters),
        notes=tuple(notes),
    )


__all__ = [
    "RankFusionError",
    "reciprocal_rank_fusion",
    "signal_from_ranking",
    "validate_k",
]
