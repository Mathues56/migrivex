"""Benchmark Context Optimizer V3, Core 03 (Context Graph).

Compares five context-assembly strategies on synthetic SQL fixtures whose
expected relevant set is declared *before* any expansion runs:

- ``ranking_only``    Core 02 ranking, no expansion;
- ``direct``          expansion with depth 1;
- ``transitive``      expansion with a depth of 3;
- ``task_aware``      the intent policy's own depth and relations;
- ``generic``         one fixed policy (both directions, every object
                      relation, depth 1) applied to every query.

Metrics: Precision@K, Recall@K, MRR, Evidence Recall (share of relevant
units returned that carry an evidence record), and cost (units added, nodes
and edges examined, paths, time, traced peak memory, truncations,
determinism).

These are synthetic fixtures. Nothing here measures token savings, context
reduction or agent performance; those belong to Core 05 and later.
"""

import argparse
import json
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.context_v3 import (  # noqa: E402
    ContextGraphEngine,
    ExpansionDirection,
    ExpansionPolicy,
    GraphContextLimits,
    RelevanceEngine,
    TaskIntelligenceEngine,
)


def table(name, columns, schema="public", constraint=""):
    body = ",\n    ".join(columns)

    if constraint:
        body = f"{body},\n    {constraint}"

    return f"CREATE TABLE {schema}.{name} (\n    {body}\n);\n"


def dataset_orders():
    source = (
        table("customers", ["id bigint PRIMARY KEY"])
        + table(
            "orders",
            ["id bigint PRIMARY KEY", "customer_id bigint"],
            constraint=(
                "CONSTRAINT orders_customer_fk "
                "FOREIGN KEY (customer_id) REFERENCES public.customers(id)"
            ),
        )
        + "CREATE INDEX orders_customer_idx "
        "ON public.orders(customer_id);\n"
        + "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
        + "CREATE POLICY orders_policy ON public.orders TO authenticated "
        "USING (true);\n"
        + "CREATE VIEW public.v_orders AS SELECT * FROM public.orders;\n"
    )

    expected = {
        "Review RLS policies for public.orders.": {
            ("table", "public", "orders"),
            ("policy", "public", "orders_policy"),
        },
        "Find dependencies of public.orders.": {
            ("table", "public", "orders"),
            ("table", "public", "customers"),
            ("view", "public", "v_orders"),
        },
        "Find dependencies of public.v_orders.": {
            ("view", "public", "v_orders"),
            ("table", "public", "orders"),
            ("table", "public", "customers"),
        },
    }

    return (("0001_orders.sql", source),), expected


def dataset_chain():
    """A three-link chain: leaf depends on mid, mid on root, root on base."""

    source = (
        table("base", ["id bigint PRIMARY KEY"])
        + table(
            "root",
            ["id bigint PRIMARY KEY", "base_id bigint"],
            constraint=(
                "CONSTRAINT root_base_fk "
                "FOREIGN KEY (base_id) REFERENCES public.base(id)"
            ),
        )
        + table(
            "mid",
            ["id bigint PRIMARY KEY", "root_id bigint"],
            constraint=(
                "CONSTRAINT mid_root_fk "
                "FOREIGN KEY (root_id) REFERENCES public.root(id)"
            ),
        )
        + table(
            "leaf",
            ["id bigint PRIMARY KEY", "mid_id bigint"],
            constraint=(
                "CONSTRAINT leaf_mid_fk "
                "FOREIGN KEY (mid_id) REFERENCES public.mid(id)"
            ),
        )
    )

    expected = {
        "Find dependencies of public.leaf.": {
            ("table", "public", "leaf"),
            ("table", "public", "mid"),
            ("table", "public", "root"),
        },
    }

    return (("0001_chain.sql", source),), expected


def dataset_noise():
    """Many unrelated tables surrounding one real dependency."""

    parts = [
        table(f"noise_{index}", ["id bigint PRIMARY KEY"])
        for index in range(12)
    ]

    parts.append(table("customers", ["id bigint PRIMARY KEY"]))
    parts.append(table(
        "orders",
        ["id bigint PRIMARY KEY", "customer_id bigint"],
        constraint=(
            "CONSTRAINT orders_customer_fk "
            "FOREIGN KEY (customer_id) REFERENCES public.customers(id)"
        ),
    ))

    expected = {
        "Find dependencies of public.orders.": {
            ("table", "public", "orders"),
            ("table", "public", "customers"),
        },
    }

    return (("0001_noise.sql", "".join(parts)),), expected


def dataset_ambiguous():
    source = (
        table("orders", ["id bigint PRIMARY KEY"])
        + table("orders", ["id bigint PRIMARY KEY"], schema="billing")
    )

    expected = {
        "Find dependencies of orders.": {
            ("table", "public", "orders"),
            ("table", "billing", "orders"),
        },
    }

    return (("0001_ambiguous.sql", source),), expected


DATASETS = (
    ("orders", dataset_orders),
    ("chain", dataset_chain),
    ("noise", dataset_noise),
    ("ambiguous", dataset_ambiguous),
)


def _generic_policy():
    """One policy, identical for every query, independent of the intent.

    It reads Motor 02's relation vocabulary through the adapter's catalogue
    instead of the intent table, so it is genuinely generic.
    """

    from sql_toolkit.context_v3.context_graph_adapter import RELATION_GROUPS

    relations = tuple(sorted({
        relation
        for group, members in RELATION_GROUPS.items()
        if group != "schemas"
        for relation in members
    }))

    return ExpansionPolicy(
        name="benchmark_generic",
        direction=ExpansionDirection("bidirectional"),
        relations=relations,
        max_depth=1,
        description="Fixed policy, identical for every query.",
    )


def evaluate(ranking, relevant, k):
    """Precision@K, Recall@K, MRR and NDCG@K over returned unit keys."""

    top = ranking[:k]

    hits = sum(1 for key in top if key in relevant)

    dcg = 0.0
    import math

    for position, key in enumerate(top, 1):
        if key in relevant:
            dcg += 1.0 / math.log2(position + 1)

    ideal = sum(
        1.0 / math.log2(position + 1)
        for position in range(1, min(len(relevant), k) + 1)
    )

    reciprocal = 0.0

    for position, key in enumerate(ranking, 1):
        if key in relevant:
            reciprocal = 1.0 / position
            break

    return {
        "precision_at_k": hits / k,
        "recall_at_k": hits / len(relevant) if relevant else 0.0,
        "mrr": reciprocal,
        "ndcg_at_k": (dcg / ideal) if ideal else 0.0,
    }


def key_of(unit):
    identity = unit.unit.identity

    return (identity.kind, identity.schema, identity.name)


def evidence_recall(units, relevant):
    """Share of relevant units returned that carry an evidence record."""

    with_evidence = [
        unit for unit in units
        if key_of(unit) in relevant and unit.unit.evidence
    ]

    found = {
        key_of(unit) for unit in units
        if key_of(unit) in relevant
    }

    return (
        (len(with_evidence) / len(found)) if found else 0.0
    )


def run_once(history, query, k, strategy, limits):
    task = TaskIntelligenceEngine().analyze(query)

    relevance = RelevanceEngine().rank(task, history)

    engine = ContextGraphEngine(limits)

    tracemalloc.start()
    started = time.perf_counter()

    if strategy == "ranking_only":
        units = list(relevance.ranked)
        ranking = [key_of(item) for item in units]
        edges = nodes = paths = 0
        truncations = []
    else:
        if strategy == "generic":
            report = engine.expand(
                task, history, relevance=relevance, depth=1,
                policy=_generic_policy(),
            )
        elif strategy == "direct":
            report = engine.expand(
                task, history, relevance=relevance, depth=1,
            )
        elif strategy == "transitive":
            report = engine.expand(
                task, history, relevance=relevance, depth=3,
            )
        else:
            report = engine.expand(task, history, relevance=relevance)

        units = list(report.units)
        ranking = [key_of(item) for item in units]
        edges = report.coverage.edges_examined
        nodes = report.coverage.nodes_examined
        paths = report.coverage.paths_built
        truncations = list(report.coverage.truncations)

    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    return {
        "ranking": ranking,
        "units": units,
        "edges": edges,
        "nodes": nodes,
        "paths": paths,
        "truncations": truncations,
        "elapsed_ms": round(elapsed * 1000, 2),
        "peak_python_bytes": peak,
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--repeat", type=int, default=2)
    args = parser.parse_args(argv)

    k = max(args.k, 1)
    limits = GraphContextLimits()

    rows = []
    aggregate = {}

    for dataset_name, builder in DATASETS:
        history, expected = builder()

        for query in sorted(expected):
            relevant = expected[query]

            per_strategy = {}
            baseline_keys = None

            for strategy in (
                "ranking_only", "direct", "transitive", "task_aware",
                "generic",
            ):
                runs = [
                    run_once(history, query, k, strategy, limits)
                    for _ in range(max(1, args.repeat))
                ]

                first = runs[0]

                metrics = evaluate(first["ranking"], relevant, k)

                if strategy == "ranking_only":
                    baseline_keys = frozenset(first["ranking"][:k])
                    added = 0
                else:
                    # "Added" means a returned unit the plain Core 02 top-K
                    # did not contain -- the expansion found something new.
                    added = len(
                        frozenset(first["ranking"]) - baseline_keys
                    )

                per_strategy[strategy] = {
                    **metrics,
                    "evidence_recall": round(
                        evidence_recall(first["units"], relevant), 4,
                    ),
                    "units_returned": len(first["units"]),
                    "units_added": added,
                    "nodes_examined": first["nodes"],
                    "edges_examined": first["edges"],
                    "paths": first["paths"],
                    "elapsed_ms": first["elapsed_ms"],
                    "peak_python_bytes": first["peak_python_bytes"],
                    "truncations": first["truncations"],
                    "deterministic": all(
                        run["ranking"] == first["ranking"]
                        and run["edges"] == first["edges"]
                        for run in runs
                    ),
                }

                bucket = aggregate.setdefault(
                    strategy, {
                        "precision_at_k": [],
                        "recall_at_k": [],
                        "mrr": [],
                        "ndcg_at_k": [],
                        "evidence_recall": [],
                    },
                )

                for name in bucket:
                    bucket[name].append(
                        per_strategy[strategy][name]
                    )

            rows.append({
                "dataset": dataset_name,
                "query": query,
                "relevant": len(relevant),
                "strategies": per_strategy,
            })

    summary = {
        strategy: {
            name: round(sum(values) / len(values), 3)
            for name, values in metrics.items()
        }
        for strategy, metrics in aggregate.items()
    }

    payload = {
        "tool": "migrivex",
        "engine": "context_optimizer_v3",
        "core": "context_graph",
        "k": k,
        "note": (
            "Synthetic fixtures with relevant sets declared before expansion. "
            "No token-saving or agent-performance claim is made. Measured on "
            "this machine only."
        ),
        "summary": summary,
        "datasets": rows,
    }

    print(json.dumps(payload, indent=2, sort_keys=True))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
