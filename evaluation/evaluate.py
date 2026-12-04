"""Evaluate engine observations against ground truth.

Ground truth is loaded independently (manual reading of the SQL, verified
fixtures), never taken from the engine's own output. A label marked
``unverified`` or ``not-evaluable`` contributes to coverage counts but never
to a confirmed precision/recall numerator.

The comparison is conservative:

- Only labels with a comparable form (``table``, ``edge``, ``partition``,
  ``security_declaration``) are scored.
- A label with ``status = not-evaluable`` is recorded as *not evaluable*;
  it is neither a hit nor a miss.
- Ambiguous labels (``partial``) count toward the denominator but a miss is
  reported separately, so "we disagreed with a guess" is not the same as
  "we disagreed with confirmed truth".
"""

from . import metrics
from .model import TruthStatus

#: Ground-truth kinds the evaluator knows how to compare.
SCORED_KINDS = frozenset({
    "table", "edge", "partition", "security_declaration",
})


def _observed_tables(ast_observation):
    tables = set()

    for obj in ast_observation.facts.get("objects", []):
        if obj.get("kind") == "table" and obj.get("name"):
            # The engine reports unqualified names for unqualified DDL
            # (``create table employees``); normalize both sides with the
            # same rule so the comparison is about identity, not spelling.
            tables.add(_normalize_table(obj["name"]))

    return tables


def _observed_edges(graph_observation):
    edges = set()

    for edge in graph_observation.facts.get("edges", []):
        source = edge.get("source")
        target = edge.get("target")
        if source and target:
            edges.add(f"{source}->{target}")

    return edges


def _normalize_table(name):
    """Qualify an unqualified table name with the public schema."""

    if "." not in name:
        return f"public.{name}"
    return name


def evaluate_dataset(dataset_report, labels):
    """Score one dataset's engine observations against ``labels``.

    ``labels`` is a list of :class:`~evaluation.model.GroundTruthLabel`.
    Returns ``{engine: [Metric, ...], "details": {...}}``.
    """

    engines = dataset_report.get("engines", {})

    observed_tables = set()
    observed_edges = set()

    ast = engines.get("ast", {}).get("observation")
    if ast and ast.get("ok"):
        from .model import EngineObservation

        observed_tables = _observed_tables(EngineObservation(**ast))

    graph = engines.get("graph", {}).get("observation")
    if graph and graph.get("ok"):
        from .model import EngineObservation

        observed_edges = _observed_edges(EngineObservation(**graph))

    # Buckets by confirmed vs partial, and per kind.
    confirmed_expected = {}
    partial_expected = {}
    not_evaluable = []
    complete_kinds = set()

    for label in labels:
        if label.kind == "complete":
            # A marker label declaring that the label list is a complete
            # enumeration of the named kind (``expected`` = kind name).
            complete_kinds.add(str(label.expected))
            continue

        if label.kind not in SCORED_KINDS:
            continue

        key = _expected_key(label)

        if label.status == TruthStatus.CONFIRMED:
            confirmed_expected.setdefault(label.kind, set()).add(key)
        elif label.status == TruthStatus.PARTIAL:
            partial_expected.setdefault(label.kind, set()).add(key)
        elif label.status == TruthStatus.NOT_EVALUABLE:
            not_evaluable.append(label.case)
        else:  # UNVERIFIED
            not_evaluable.append(label.case)

    observed = {
        "table": observed_tables,
        "edge": observed_edges,
        "partition": observed_tables,
        "security_declaration": set(),
    }

    result = {"metrics": {}, "details": {}}

    # Confirmed ground truth: recall is always meaningful (did we find the
    # facts we independently confirmed?). Precision is only meaningful when
    # the ground truth is a *complete* enumeration of that kind; when it is a
    # sampled subset, every extra true object the engine emits would be
    # miscounted as a false positive. A label list is treated as complete for
    # a kind only when a label of kind ``<kind>_complete`` is present.
    for kind in sorted(confirmed_expected):
        expected = confirmed_expected[kind]
        got = observed.get(kind, set())

        from . import metrics as _metrics

        if kind in complete_kinds:
            # Complete enumeration: precision and recall are both meaningful.
            prf = metrics.set_prf(expected, got, name=f"confirmed_{kind}")
            result["metrics"][f"confirmed_{kind}"] = [
                m.as_report() for m in prf
            ]
        else:
            # Sampled subset: only recall is meaningful (every extra true
            # object the engine emits would be a false positive here).
            recall_metric = _metrics.recall(
                len(expected & got), len(expected - got),
                name=f"confirmed_{kind}_recall",
            )
            result["metrics"][f"confirmed_{kind}_recall"] = [
                recall_metric.as_report(),
            ]

        result["details"][f"confirmed_{kind}"] = {
            "expected": sorted(expected),
            "observed_sample": sorted(got),
            "missing": sorted(expected - got),
            "precision_scored": kind in complete_kinds,
        }

    # Partial ground truth: reported separately, never merged.
    for kind in sorted(partial_expected):
        expected = partial_expected[kind]
        got = observed.get(kind, set())
        hit = expected & got
        result["details"][f"partial_{kind}"] = {
            "expected": sorted(expected),
            "matched": sorted(hit),
            "missed": sorted(expected - got),
            "note": "partial ground truth: counts are reported, not merged "
                    "into confirmed precision/recall",
        }

    result["details"]["not_evaluable"] = sorted(set(not_evaluable))

    return result


def _expected_key(label):
    expected = label.expected

    if label.kind == "table":
        return _normalize_table(expected)

    if label.kind == "partition":
        return _normalize_table(expected)

    return expected


def coverage_metric(evaluated, eligible):
    return metrics.coverage(evaluated, eligible)


__all__ = ["SCORED_KINDS", "coverage_metric", "evaluate_dataset"]
