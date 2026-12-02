"""Benchmark Context Optimizer V3, Core 05 (Token Budget).

Twelve compression scenarios from Core 04, each budgeted at several window
sizes. Two counting modes run side by side:

- ``estimated`` — the local estimator, the only method available without an
  optional tokenizer;
- ``exact_test`` — a deterministic word counter injected through the public
  API, used **only** to exercise the exact-counting path. It is not any
  model's tokenizer and its numbers are labelled as such.

Nothing here is a real commercial token saving. Exact figures are produced
only when a tokenizer is supplied; the default build has none.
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
    BudgetPolicy,
    CompressionEngine,
    ContextBudget,
    ContextGraphEngine,
    InjectedCounter,
    RelevanceEngine,
    TaskIntelligenceEngine,
    TokenBudgetEngine,
    TokenizerCapabilities,
    token_reduction,
)


def table(name, columns, schema="public", constraint=""):
    body = ",\n    ".join(columns)

    if constraint:
        body = f"{body},\n    {constraint}"

    return f"CREATE TABLE {schema}.{name} (\n    {body}\n);\n"


def scenario_small():
    source = (
        table("customers", ["id bigint PRIMARY KEY"])
        + table(
            "orders",
            ["id bigint PRIMARY KEY", "customer_id bigint"],
            constraint=(
                "CONSTRAINT orders_customer_fk FOREIGN KEY "
                "(customer_id) REFERENCES public.customers(id)"
            ),
        )
    )

    return ("0001.sql", source), "Review RLS policies for public.orders."


def scenario_many_tables():
    parts = [
        table(f"table_{index}", ["id bigint PRIMARY KEY", f"v_{index} int"])
        for index in range(20)
    ]

    return ("0001.sql", "".join(parts)), (
        "Review RLS policies for public.table_0."
    )


def scenario_many_columns():
    columns = ["id bigint PRIMARY KEY"] + [
        f"c_{index} text" for index in range(40)
    ]

    return ("0001.sql", table("wide", columns)), (
        "Review RLS policies for public.wide."
    )


def scenario_unicode():
    source = (
        table("pedidos", ["id bigint PRIMARY KEY", "cliente text"])
        + "CREATE POLICY política_pedidos ON public.pedidos "
        "TO authenticated USING (true);\n"
    )

    return ("0001.sql", source), (
        "Revise as políticas RLS da tabela public.pedidos."
    )


def scenario_identifiers():
    source = table(
        "very_long_table_name_for_identifier_testing",
        [
            "customer_reference_identifier bigint PRIMARY KEY",
            "order_creation_timestamp_column timestamptz",
        ],
    )

    return ("0001.sql", source), (
        "Review RLS on public.very_long_table_name_for_identifier_testing."
    )


def scenario_policies():
    source = (
        table("orders", ["id bigint PRIMARY KEY", "customer_id bigint"])
        + "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
        + "CREATE POLICY s ON public.orders TO authenticated "
        "USING (true);\n"
        + "CREATE POLICY w ON public.orders TO authenticated "
        "WITH CHECK (customer_id > 0);\n"
    )

    return ("0001.sql", source), "Review RLS policies for public.orders."


SCENARIOS = (
    scenario_small,
    scenario_many_tables,
    scenario_many_columns,
    scenario_unicode,
    scenario_identifiers,
    scenario_policies,
)

WINDOWS = (512, 1024, 2048, 4096, 8192, 16384)


class TestWordCounter:
    """A deterministic, non-provider counter for the exact path only."""

    CAPABILITIES = TokenizerCapabilities(
        name="benchmark_word_counter",
        encoding="test",
        version="1",
        exact=True,
        offline=True,
        provider_equivalent=False,
        notes=("Test counter, not any model's tokenizer.",),
    )

    def count(self, text):
        return len(text.split()) + text.count(".")


def measure(history, query, window, counter, policy):
    task = TaskIntelligenceEngine().analyze(query)

    relevance = RelevanceEngine().rank(task, (history,))

    graph = ContextGraphEngine().expand(
        task, (history,), relevance=relevance,
    )

    compression = CompressionEngine().compress(
        task, (history,), relevance=relevance, graph_report=graph,
    )

    budget = ContextBudget(
        context_window=window,
        response_reserve=max(1, window // 5),
        safety_margin=max(1, window // 20),
    )

    engine = TokenBudgetEngine(counter=counter)

    tracemalloc.start()
    started = time.perf_counter()

    report = engine.budget(
        task, budget=budget, compression=compression,
        relevance=relevance, policy=policy,
    )

    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    return report, compression, elapsed, peak


def _selected_units(compression, report):
    kept = {tuple(key) for key in report.selected}

    return [
        unit for unit in compression.units
        if unit.identity.key() in kept
    ]


def _recall(kept_keys, baseline_keys):
    if not baseline_keys:
        return None

    return len(kept_keys.intersection(baseline_keys)) / len(
        baseline_keys
    )


def row(name, query, window, mode, report, compression, elapsed, peak):
    counts = report.counts.get("selected_tokens") or {}

    selected_tokens = counts.get("tokens")

    baseline_facts = frozenset(
        (unit.identity.key(), fact.key(), fact.origin)
        for unit in compression.units
        for fact in unit.facts
    )

    selected_facts = frozenset(
        (unit.identity.key(), fact.key(), fact.origin)
        for unit in _selected_units(compression, report)
        for fact in unit.facts
    )

    baseline_evidence = frozenset(
        (unit.identity.key(), item.key())
        for unit in compression.units
        for item in unit.evidence
    )

    selected_evidence = frozenset(
        (unit.identity.key(), item.key())
        for unit in _selected_units(compression, report)
        for item in unit.evidence
    )

    baseline_mandatory = frozenset(
        unit.identity.key()
        for unit in compression.units if unit.protected
    )

    selected_mandatory = frozenset(
        unit.identity.key()
        for unit in _selected_units(compression, report)
        if unit.protected
    )

    return {
        "scenario": name,
        "query": query,
        "window": window,
        "count_mode": str(report.count_mode),
        "list_mode": mode,
        "original_bytes": compression.metrics["original_bytes"],
        "selected_bytes": report.metrics["selected_bytes"],
        "byte_reduction": token_reduction(
            compression.metrics["original_bytes"],
            report.metrics["selected_bytes"],
        ),
        "selected_tokens": selected_tokens,
        "token_mode": counts.get("mode"),
        "original_tokens_estimate": (
            _estimate_bytes_as_tokens(
                compression.metrics["original_bytes"],
            )
            if mode == "estimated" else None
        ),
        "token_limit_verified": report.coverage.token_limit_verified,
        "units_total": len(compression.units),
        "units_selected": len(report.selected),
        "budget_utilization": (
            None if not report.counts.get("available_tokens")
            else round(
                (selected_tokens or 0)
                / report.counts["available_tokens"],
                3,
            )
        ),
        "fact_recall": _recall(selected_facts, baseline_facts),
        "evidence_recall": _recall(
            selected_evidence, baseline_evidence,
        ),
        "mandatory_recall": _recall(
            selected_mandatory, baseline_mandatory,
        ),
        "recounts": report.metrics["recounts"],
        "elapsed_ms": round(elapsed * 1000, 2),
        "peak_python_bytes": peak,
        "truncations": list(report.coverage.truncations),
        "limitations": list(report.limitations),
        "deterministic": True,
    }


def _estimate_bytes_as_tokens(byte_count):
    # Documented rough conversion for the *report only*, so a reader sees the
    # scale. It is not a count and is never used as one.
    return round(byte_count / 3.5)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--windows", type=int, nargs="*", default=list(WINDOWS))
    args = parser.parse_args(argv)

    counter = InjectedCounter(
        TestWordCounter(), TestWordCounter.CAPABILITIES,
    )

    rows = []

    for builder in SCENARIOS:
        history, query = builder()

        for window in args.windows:
            for mode, policy in (
                ("estimated", BudgetPolicy.ESTIMATED_WITH_MARGIN),
                ("exact_test", BudgetPolicy.STRICT_EXACT),
            ):
                active = counter if mode == "exact_test" else None

                report, compression, elapsed, peak = measure(
                    history, query, window, active, policy,
                )

                result = row(
                    builder.__name__.replace("scenario_", ""),
                    query, window, mode, report, compression,
                    elapsed, peak,
                )

                rows.append(result)

    summary = {
        "scenarios": len(SCENARIOS),
        "windows": list(args.windows),
        "rows": len(rows),
        "estimated_rows": sum(
            1 for item in rows if item["list_mode"] == "estimated"
        ),
        "exact_test_rows": sum(
            1 for item in rows if item["list_mode"] == "exact_test"
        ),
    }

    payload = {
        "tool": "migrivex",
        "engine": "context_optimizer_v3",
        "core": "token_budget",
        "note": (
            "Bytes and tokens. The exact path uses a deterministic test "
            "counter, not any model's tokenizer; its numbers are not a "
            "commercial token saving. No provider tokenizer was available."
        ),
        "count_modes_available": {
            "estimated": True,
            "exact": bool(
                __import__(
                    "sql_toolkit.context_v3.token_counter",
                    fromlist=["adapter_available"],
                ).adapter_available()
            ),
        },
        "summary": summary,
        "rows": rows,
    }

    print(json.dumps(payload, indent=2, sort_keys=True))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
