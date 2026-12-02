"""Benchmark Context Optimizer V3, Core 04 (Semantic Compression).

Twelve scenarios, each with its own synthetic migration history. Four
strategies are compared on the same admitted units:

- ``structured_full``  no narrowing at all (the byte baseline);
- ``dedup``           structured full with duplicate facts removed;
- ``compact``         the default compact rendering;
- ``task_aware``      protection-driven modes (protected units keep every
                      fact, the rest go compact).

Metrics: original/compressed UTF-8 bytes, byte reduction, characters, Fact
Recall, Evidence Recall, Mandatory Requirement Recall, redundancies removed,
omissions, latency, traced peak memory, truncations and determinism.

No token figure is produced. Bytes and characters are not tokens; Core 05
owns tokenization.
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
    CompressionEngine,
    CompressionLimits,
    CompressionMode,
    ContextGraphEngine,
    RelevanceEngine,
    TaskIntelligenceEngine,
    byte_reduction,
)


def table(name, columns, schema="public", constraint=""):
    body = ",\n    ".join(columns)

    if constraint:
        body = f"{body},\n    {constraint}"

    return f"CREATE TABLE {schema}.{name} (\n    {body}\n);\n"


def scenario_small():
    return (
        (
            "0001.sql",
            table("customers", ["id bigint PRIMARY KEY"])
            + table(
                "orders",
                ["id bigint PRIMARY KEY", "customer_id bigint"],
                constraint=(
                    "CONSTRAINT orders_customer_fk FOREIGN KEY "
                    "(customer_id) REFERENCES public.customers(id)"
                ),
            ),
        ),
    ), "Review RLS policies for public.orders."


def scenario_many_tables():
    parts = [
        table(f"table_{index}", ["id bigint PRIMARY KEY", f"v_{index} int"])
        for index in range(25)
    ]

    return (("0001.sql", "".join(parts)),), (
        "Review RLS policies for public.table_0."
    )


def scenario_many_columns():
    columns = ["id bigint PRIMARY KEY"] + [
        f"c_{index} text" for index in range(40)
    ]

    return (
        ("0001.sql", table("wide", columns)),
    ), "Review RLS policies for public.wide."


def scenario_composite_constraints():
    source = (
        "CREATE TABLE public.ledger (\n"
        "    account int,\n    period int,\n    amount numeric(12,2),\n"
        "    CONSTRAINT ledger_pk PRIMARY KEY (account, period),\n"
        "    CONSTRAINT ledger_uq UNIQUE (account, period, amount),\n"
        "    CONSTRAINT ledger_ck CHECK (amount >= 0)\n"
        ");\n"
    )

    return (("0001.sql", source),), "Review RLS on public.ledger."


def scenario_indexes():
    source = (
        table("orders", ["id bigint PRIMARY KEY", "total numeric(12,2)"])
        + "CREATE INDEX orders_total ON public.orders (total);\n"
        + "CREATE UNIQUE INDEX orders_active ON public.orders (total)\n"
        "    WHERE total > 0;\n"
        + "CREATE INDEX orders_expr ON public.orders ((total * 2));\n"
    )

    return (("0001.sql", source),), "Review RLS policies for public.orders."


def scenario_policies():
    source = (
        table("orders", ["id bigint PRIMARY KEY", "customer_id bigint"])
        + "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
        + "CREATE POLICY orders_select ON public.orders FOR SELECT\n"
        "    TO authenticated USING (customer_id > 0);\n"
        + "CREATE POLICY orders_write ON public.orders FOR INSERT\n"
        "    TO authenticated WITH CHECK (customer_id > 0);\n"
        + "GRANT SELECT ON public.orders TO authenticated;\n"
    )

    return (("0001.sql", source),), "Review RLS policies for public.orders."


def scenario_functions_views():
    source = (
        table("orders", ["id bigint PRIMARY KEY"])
        + "CREATE VIEW public.v_orders AS SELECT id FROM public.orders;\n"
        + "CREATE FUNCTION public.count_orders() RETURNS int LANGUAGE sql\n"
        "    AS $$ SELECT 1 $$;\n"
    )

    return (("0001.sql", source),), "Review RLS on public.orders."


def scenario_repetitive_history():
    parts = []

    for index in range(8):
        parts.append(
            table("audit", ["id bigint PRIMARY KEY", f"note_{index} text"])
        )

    return (("0001.sql", "".join(parts)),), "Review RLS on public.audit."


def scenario_rebuilds():
    source = (
        "CREATE TABLE public.customers (id bigint PRIMARY KEY);\n"
        "DROP TABLE public.customers;\n"
        "CREATE TABLE public.customers (id bigint PRIMARY KEY);\n"
        "DROP TABLE public.customers;\n"
        "CREATE TABLE public.customers (id bigint PRIMARY KEY);\n"
    )

    return (("0001.sql", source),), "Review grants for public.customers."


def scenario_diagnostics():
    source = (
        table("orders", ["id bigint PRIMARY KEY"])
        + "ALTER TABLE public.orders ADD COLUMN total numeric(12,2);\n"
        + "ALTER TABLE public.orders DROP COLUMN total;\n"
    )

    return (("0001.sql", source),), "Investigate migration for public.orders."


def scenario_no_redundancy():
    source = (
        table("customers", ["id bigint PRIMARY KEY"])
        + table("orders", ["id bigint PRIMARY KEY", "customer_id bigint"])
    )

    return (("0001.sql", source),), "Review RLS policies for public.orders."


def scenario_budget_pressure():
    columns = ["id bigint PRIMARY KEY"] + [
        f"c_{index} text" for index in range(60)
    ]

    return (
        ("0001.sql", table("wide", columns)),
    ), "Review RLS policies for public.wide."


SCENARIOS = (
    ("small_project", scenario_small, CompressionLimits()),
    ("many_tables", scenario_many_tables, CompressionLimits()),
    ("many_columns", scenario_many_columns, CompressionLimits()),
    ("composite_constraints", scenario_composite_constraints,
     CompressionLimits()),
    ("indexes", scenario_indexes, CompressionLimits()),
    ("policies", scenario_policies, CompressionLimits()),
    ("functions_views", scenario_functions_views, CompressionLimits()),
    ("repetitive_history", scenario_repetitive_history, CompressionLimits()),
    ("rebuilds", scenario_rebuilds, CompressionLimits()),
    ("diagnostics", scenario_diagnostics, CompressionLimits()),
    ("no_redundancy", scenario_no_redundancy, CompressionLimits()),
    ("budget_pressure", scenario_budget_pressure,
     CompressionLimits(max_results=5, max_facts=20, max_output_bytes=400)),
)


STRATEGIES = (
    ("structured_full", CompressionMode.STRUCTURED_FULL),
    ("dedup", "dedup"),
    ("compact", CompressionMode.COMPACT),
    ("task_aware", None),
)


def run_once(history, query, limits, strategy_mode):
    task = TaskIntelligenceEngine().analyze(query)

    relevance = RelevanceEngine().rank(task, history)

    graph = ContextGraphEngine().expand(
        task, history, relevance=relevance,
    )

    engine = CompressionEngine(limits)

    tracemalloc.start()
    started = time.perf_counter()

    if strategy_mode == "dedup":
        report = engine.compress(
            task, history, relevance=relevance, graph_report=graph,
            mode=CompressionMode.STRUCTURED_FULL,
        )
    else:
        report = engine.compress(
            task, history, relevance=relevance, graph_report=graph,
            mode=strategy_mode,
        )

    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    return report, elapsed, peak


def fact_set(report):
    """Every (unit key, fact key, origin) the rendering retained."""

    return frozenset(
        (unit.identity.key(), fact.key(), fact.origin)
        for unit in report.units
        for fact in unit.facts
    )


def evidence_set(report):
    return frozenset(
        (unit.identity.key(), item.key())
        for unit in report.units
        for item in unit.evidence
    )


def mandatory_units(report):
    return frozenset(
        unit.identity.key() for unit in report.units if unit.protected
    )


def recall(kept, baseline):
    if not baseline:
        return None

    return len(kept.intersection(baseline)) / len(baseline)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=2)
    args = parser.parse_args(argv)

    rows = []
    totals = {
        "structured_full": {"original": 0, "compressed": 0},
        "dedup": {"original": 0, "compressed": 0},
        "compact": {"original": 0, "compressed": 0},
        "task_aware": {"original": 0, "compressed": 0},
    }

    for name, builder, limits in SCENARIOS:
        history, query = builder()

        per_strategy = {}

        # The full rendering defines the fact, evidence and mandatory
        # baselines for this scenario; every other strategy is scored
        # against it.
        baseline_report, _, _ = run_once(
            history, query, limits, CompressionMode.STRUCTURED_FULL,
        )

        baseline_facts = fact_set(baseline_report)
        baseline_evidence = evidence_set(baseline_report)
        baseline_mandatory = mandatory_units(baseline_report)

        for strategy, mode in STRATEGIES:
            runs = [
                run_once(history, query, limits, mode)
                for _ in range(max(1, args.repeat))
            ]

            first, elapsed, peak = runs[0]
            report = first

            baseline_bytes = report.metrics["original_bytes"]
            compressed_bytes = report.metrics["compressed_bytes"]

            totals[strategy]["original"] += baseline_bytes
            totals[strategy]["compressed"] += compressed_bytes

            per_strategy[strategy] = {
                "original_bytes": baseline_bytes,
                "compressed_bytes": compressed_bytes,
                "byte_reduction": byte_reduction(
                    baseline_bytes, compressed_bytes,
                ),
                "original_characters": report.metrics[
                    "original_characters"
                ],
                "compressed_characters": report.metrics[
                    "compressed_characters"
                ],
                "units": len(report.units),
                "facts": sum(len(unit.facts) for unit in report.units),
                "fact_recall": recall(fact_set(report), baseline_facts),
                "evidence_recall": recall(
                    evidence_set(report), baseline_evidence,
                ),
                "mandatory_recall": recall(
                    mandatory_units(report), baseline_mandatory,
                ),
                "redundancies_removed": sum(
                    1 for loss in report.losses
                    if loss.kind == "duplicate_fact_removed"
                ),
                "omissions": sum(
                    1 for loss in report.losses
                    if loss.kind in (
                        "optional_description_omitted",
                        "identity_only_rendering",
                        "referenced_to_origin",
                        "compressed_representation",
                    )
                ),
                "losses": len(report.losses),
                "elapsed_ms": round(elapsed * 1000, 2),
                "peak_python_bytes": peak,
                "truncations": list(report.coverage.truncations),
                "deterministic": all(
                    run[0].content == first.content
                    for run in runs
                ),
            }

        rows.append({
            "scenario": name,
            "query": query,
            "strategies": per_strategy,
        })

    summary = {
        strategy: {
            "original_bytes": values["original"],
            "compressed_bytes": values["compressed"],
            "byte_reduction": byte_reduction(
                values["original"], values["compressed"],
            ),
        }
        for strategy, values in totals.items()
    }

    payload = {
        "tool": "migrivex",
        "engine": "context_optimizer_v3",
        "core": "semantic_compression",
        "note": (
            "Synthetic fixtures. Bytes and characters only; no token count. "
            "No agent-quality or token-saving claim is made."
        ),
        "summary": summary,
        "scenarios": rows,
    }

    print(json.dumps(payload, indent=2, sort_keys=True))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
