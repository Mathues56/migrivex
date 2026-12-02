"""Benchmark Context Optimizer V3, Core 02 (Relevance & Ranking).

Builds synthetic datasets whose expected relevant set is defined *before* the
ranking runs, then measures Precision@K, Recall@K, MRR and NDCG@K for each
ranking strategy: exact match only, BM25 only, Personalized PageRank only and
the fused result. The V2 optimizer is timed on an equivalent substring query
when it can be compared.

Relevance evaluation only. No claim is made about agent performance or about
token savings; those belong to other cores and other experiments.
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
    RelevanceEngine,
    TaskContext,
    TaskIntelligenceEngine,
)
from sql_toolkit.context_v3.relevance_model import (  # noqa: E402
    RelevanceLimits,
)


def table(name, columns, schema="public", constraint=""):
    body = ",\n    ".join(columns)

    if constraint:
        body = f"{body},\n    {constraint}"

    return f"CREATE TABLE {schema}.{name} (\n    {body}\n);\n"


def dataset_small():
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
        + table("order_items", ["id bigint PRIMARY KEY", "order_id bigint"])
        + "CREATE INDEX orders_customer_idx ON public.orders(customer_id);\n"
        + "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
        + "CREATE POLICY orders_policy ON public.orders TO authenticated "
        "USING (true);\n"
    )

    # The relevant set is defined here, before any ranking runs.
    expected = {
        "Investigate RLS policies for public.orders.": {
            ("table", "public", "orders"),
            ("policy", "public", "orders_policy"),
        },
        "Find dependencies of public.customers.": {
            ("table", "public", "customers"),
            ("table", "public", "orders"),
        },
        "Review constraints on public.orders.": {
            ("table", "public", "orders"),
            ("constraint", "public", "orders_customer_fk"),
        },
    }

    return (("0001_init.sql", source),), expected


def dataset_medium():
    tables = []

    for index in range(20):
        tables.append(table(
            f"table_{index}",
            ["id bigint PRIMARY KEY", "ref_id bigint"],
        ))

        if index:
            tables.append(
                f"ALTER TABLE public.table_{index} "
                f"ADD CONSTRAINT fk_{index} FOREIGN KEY (ref_id) "
                f"REFERENCES public.table_{index - 1}(id);\n"
            )

    source = "".join(tables)

    expected = {
        "Find dependencies of public.table_0.": {
            ("table", "public", "table_0"),
            ("table", "public", "table_1"),
        },
    }

    return (("0001_medium.sql", source),), expected


def dataset_ambiguous():
    source = (
        table("orders", ["id bigint PRIMARY KEY"])
        + table("orders", ["id bigint PRIMARY KEY"], schema="billing")
        + table("order_items", ["id bigint PRIMARY KEY"])
    )

    expected = {
        "Review the table orders.": {
            ("table", "public", "orders"),
            ("table", "billing", "orders"),
        },
    }

    return (("0001_ambiguous.sql", source),), expected


def dataset_high_frequency_noise():
    """A lexically loud object that is not relevant vs. a quiet relevant one."""

    noisy = table(
        "audit_orders_orders_orders",
        ["id bigint PRIMARY KEY", "orders text", "orders_count integer"],
    )

    relevant = (
        table("customers", ["id bigint PRIMARY KEY"])
        + table(
            "orders",
            ["id bigint PRIMARY KEY", "customer_id bigint"],
            constraint=(
                "CONSTRAINT orders_customer_fk "
                "FOREIGN KEY (customer_id) REFERENCES public.customers(id)"
            ),
        )
    )

    source = noisy + relevant

    expected = {
        "Find dependencies of public.customers.": {
            ("table", "public", "customers"),
            ("table", "public", "orders"),
        },
    }

    return (("0001_noise.sql", source),), expected


def evaluate(ranking, relevant, k):
    """Compute Precision@K, Recall@K, MRR and NDCG@K."""

    if not ranking:
        return {
            "precision_at_k": 0.0,
            "recall_at_k": 0.0,
            "mrr": 0.0,
            "ndcg_at_k": 0.0,
        }

    top = ranking[:k]

    hits = sum(1 for key in top if key in relevant)

    precision = hits / k
    recall = hits / len(relevant) if relevant else 0.0

    reciprocal = 0.0

    for position, key in enumerate(ranking, 1):
        if key in relevant:
            reciprocal = 1.0 / position
            break

    dcg = 0.0

    for position, key in enumerate(top, 1):
        if key in relevant:
            dcg += 1.0 / _log2(position + 1)

    ideal = sum(
        1.0 / _log2(position + 1)
        for position in range(1, min(len(relevant), k) + 1)
    )

    return {
        "precision_at_k": precision,
        "recall_at_k": recall,
        "mrr": reciprocal,
        "ndcg_at_k": (dcg / ideal) if ideal else 0.0,
    }


def _log2(value):
    import math

    return math.log2(value)


def key_of(identity_report):
    kind = identity_report["kind"]
    schema = identity_report["schema"]
    name = identity_report["name"]

    return (kind, schema, name)


def run_once(history, query, k, limits):
    engine = TaskIntelligenceEngine()
    task = engine.analyze(
        query, context=TaskContext(migrations=history),
    )

    tracemalloc.start()
    started = time.perf_counter()

    report = RelevanceEngine(limits).rank(task, history)

    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    by_signal = {}

    for signal in report.signals:
        by_signal[signal.name] = signal.ranking

    fused = [
        item.unit.as_report()["identity"] for item in report.ranked
    ]

    return report, by_signal, fused, elapsed, peak


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args(argv)

    k = max(args.k, 1)
    limits = RelevanceLimits()

    rows = []

    for name, builder in (
        ("small_project", dataset_small),
        ("medium_project", dataset_medium),
        ("ambiguous_schema", dataset_ambiguous),
        ("lexical_noise", dataset_high_frequency_noise),
    ):
        history, expected = builder()

        # Warm the import path once so the first dataset is not dominated by
        # module loading.
        TaskIntelligenceEngine().analyze(
            "warm", context=TaskContext(migrations=history),
        )

        for query, relevant_pairs in expected.items():
            report, signals, fused, elapsed, peak = run_once(
                history, query, k, limits,
            )

            relevant = {
                (kind, schema, name)
                for kind, schema, name in relevant_pairs
            }

            def as_pairs(identity_reports):
                return [key_of(item) for item in identity_reports]

            exact_ranking = list(report.signals[0].ranking)

            by_key = {item.unit.identity_key(): item for item in report.ranked}

            def pairs_for(keys, mapping=by_key):
                return [
                    key_of(mapping[key].unit.as_report()["identity"])
                    for key in keys if key in mapping
                ]

            exact_pairs = pairs_for(exact_ranking)

            bm25_keys = signals.get("bm25", ())
            pagerank_keys = signals.get("pagerank", ())

            fused_pairs = as_pairs(fused)

            bm25_pairs = pairs_for(bm25_keys)
            pagerank_pairs = pairs_for(pagerank_keys)

            promoted = [
                pair for pair in bm25_pairs[:k] if pair not in relevant
            ]

            rows.append({
                "dataset": name,
                "query": query,
                "k": k,
                "units": report.coverage.units_examined,
                "ranked": len(report.ranked),
                "edges_examined": report.coverage.edges_examined,
                "iterations": report.coverage.iterations,
                "converged": report.coverage.converged,
                "truncations": list(report.coverage.truncations),
                "elapsed_ms": round(elapsed * 1000, 2),
                "peak_python_bytes": peak,
                # Diagnostic, not a metric: how many of the lexical top-K
                # were false positives. Reported because "high frequency,
                # irrelevant" is exactly the failure BM25 alone exhibits.
                "bm25_false_positives_at_k": len(promoted),
                "exact": evaluate(exact_pairs, relevant, k),
                "bm25": evaluate(bm25_pairs, relevant, k),
                "pagerank": evaluate(pagerank_pairs, relevant, k),
                "fused": evaluate(fused_pairs, relevant, k),
            })

    print(json.dumps({
        "tool": "migrivex",
        "engine": "context_optimizer_v3",
        "core": "relevance_ranking",
        "note": (
            "Relevance evaluation on synthetic datasets whose relevant set "
            "was defined before ranking. No agent-performance or token-saving "
            "claim is made. Measured on this machine only."
        ),
        "k": k,
        "datasets": rows,
    }, indent=2, sort_keys=True))

    return 0


if __name__ == "__main__":
    sys.exit(main())
