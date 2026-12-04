"""Metrics for the evaluation framework.

Every function returns a :class:`~evaluation.model.Metric` (or a tuple of
them) and handles the empty-denominator case explicitly: a metric with no
samples is *not applicable* (``value is None``), never a fabricated ``0.0`` or
``1.0``.

Formulas used (documented in docs/evaluation/METRICS.md):

    Precision = TP / (TP + FP)
    Recall    = TP / (TP + FN)
    F1        = 2 * P * R / (P + R)
    Coverage  = evaluated / eligible
    Evidence retention = retained required evidence / expected required evidence
    Determinism = identical canonical outputs / repeated executions
"""

from .model import Metric


def _ratio(numerator, denominator):
    if denominator <= 0:
        return None
    return numerator / denominator


def precision(tp, fp, name="precision"):
    denominator = tp + fp
    return Metric(name=name, value=_ratio(tp, denominator),
                  samples=denominator, detail={"tp": tp, "fp": fp})


def recall(tp, fn, name="recall"):
    denominator = tp + fn
    return Metric(name=name, value=_ratio(tp, denominator),
                  samples=denominator, detail={"tp": tp, "fn": fn})


def f1(tp, fp, fn, name="f1"):
    p = _ratio(tp, tp + fp)
    r = _ratio(tp, tp + fn)
    if p is None or r is None or (p + r) == 0:
        value = None
    else:
        value = 2 * p * r / (p + r)
    return Metric(
        name=name, value=value, samples=tp + fp + fn,
        detail={"tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r},
    )


def coverage(evaluated, eligible, name="coverage"):
    return Metric(
        name=name, value=_ratio(evaluated, eligible), samples=eligible,
        detail={"evaluated": evaluated, "eligible": eligible},
    )


def evidence_retention(retained, expected, name="evidence_retention"):
    return Metric(
        name=name, value=_ratio(retained, expected), samples=expected,
        detail={"retained": retained, "expected": expected},
    )


def determinism(identical, repetitions, name="determinism"):
    return Metric(
        name=name, value=_ratio(identical, repetitions), samples=repetitions,
        detail={"identical": identical, "repetitions": repetitions},
    )


def set_prf(expected, observed, name="set"):
    """Precision/recall/F1 over two sets, treating them as unordered.

    ``expected`` and ``observed`` are iterables of hashable facts. Returns the
    three :class:`Metric` values for the same sample set.
    """

    expected_set = set(expected)
    observed_set = set(observed)

    tp = len(expected_set & observed_set)
    fp = len(observed_set - expected_set)
    fn = len(expected_set - observed_set)

    return (
        precision(tp, fp, name=f"{name}_precision"),
        recall(tp, fn, name=f"{name}_recall"),
        f1(tp, fp, fn, name=f"{name}_f1"),
    )


__all__ = [
    "coverage",
    "determinism",
    "evidence_retention",
    "f1",
    "precision",
    "recall",
    "set_prf",
]
