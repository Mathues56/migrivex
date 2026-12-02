"""Integrated benchmark for Context Optimizer V3 (Engine 05, Core 08).

Compares, on fixtures whose ground truth is declared here:

1. the full structured rendering of the same facts (Core 04 byte baseline),
2. Context Optimizer V3 with a generous budget,
3. Context Optimizer V3 with a tight budget,
4. Context Optimizer V3 with cache, cold then warm.

Every latency includes all stages (task, ranking, expansion, compression,
budget, evidence, assembly, serialization). Isolated per-core benchmarks are
not summed; this is real integrated latency.

No token saving is claimed: without a bundled tokenizer only byte sizes and
estimated tokens are reported, and the mode is stated. No agent-capability
gain is asserted.
"""

import argparse
import json
import statistics
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.context_v3 import (  # noqa: E402
    CompressionEngine,
    ContextOptimizerV3,
    ContextOptions,
    RelevanceEngine,
    TaskIntelligenceEngine,
)

CUSTOMERS = (
    "CREATE TABLE public.customers (id bigint PRIMARY KEY);\n"
)

ORDERS = (
    "CREATE TABLE public.orders (\n"
    "    id bigint PRIMARY KEY,\n"
    "    customer_id bigint REFERENCES public.customers(id),\n"
    "    owner_id bigint\n"
    ");\n"
)

RLS = (
    "CREATE ROLE authenticated;\n"
    "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
    "CREATE POLICY p ON public.orders TO authenticated "
    "USING (owner_id = 1);\n"
)

NEGATIVE_RLS = (
    "CREATE TABLE public.orders (id bigint PRIMARY KEY, owner_id bigint);\n"
    "CREATE POLICY p ON public.orders USING (owner_id = 1);\n"
)

AMBIGUOUS = (
    "CREATE TABLE public.orders (id bigint PRIMARY KEY);\n"
    "CREATE TABLE billing.orders (id bigint PRIMARY KEY);\n"
)

REBUILD = (
    "DROP TABLE public.customers;\n"
    "CREATE TABLE public.customers (id bigint, email text);\n"
)

#: name -> (history, query, ground truth contract)
FIXTURES = {
    "rls_positive": (
        (("0001.sql", CUSTOMERS + ORDERS + RLS),),
        "Review RLS policies for public.orders.",
        "all_satisfiable_mandatory_satisfied",
    ),
    "constraints_positive": (
        (("0001.sql", CUSTOMERS + ORDERS + RLS),),
        "Review constraints on public.orders.",
        "constraints_satisfied",
    ),
    "dependencies_positive": (
        (("0001.sql", CUSTOMERS + ORDERS),),
        "Review dependencies of public.orders.",
        "object_identity_satisfied",
    ),
    "rls_negative": (
        (("0001.sql", NEGATIVE_RLS),),
        "Review RLS policies for public.orders.",
        "detect_missing_rls",
    ),
    "ambiguous": (
        (("0001.sql", AMBIGUOUS),),
        "Review the table orders.",
        "any",
    ),
    "generations": (
        (
            ("0001.sql", "CREATE TABLE public.customers (id bigint);\n"),
            ("0002.sql", REBUILD),
        ),
        "Review grants for public.customers.",
        "any",
    ),
}


def _baseline_bytes(history, query):
    """Full structured rendering of the same facts (Core 04 baseline)."""

    task = TaskIntelligenceEngine().analyze(query)
    relevance = RelevanceEngine().rank(task, history)
    compression = CompressionEngine().compress(
        task, history, relevance=relevance,
    )

    return len(compression.structured_full.encode("utf-8"))


def _one_run(engine, history, query, options):
    return engine.optimize(history, query, options=options)


def _measure(history, query, repeats):
    rows = []

    for _ in range(repeats):
        with tempfile.TemporaryDirectory() as cache_dir:
            engine = ContextOptimizerV3()
            cached = ContextOptions(
                token_budget=4096, use_cache=True, cache_root=cache_dir,
            )
            plain = ContextOptions(token_budget=4096)
            tight = ContextOptions(token_budget=512)

            started = time.perf_counter_ns()
            cold = _one_run(engine, history, query, cached)
            cold_ms = (time.perf_counter_ns() - started) / 1e6

            started = time.perf_counter_ns()
            warm = _one_run(engine, history, query, cached)
            warm_ms = (time.perf_counter_ns() - started) / 1e6

            started = time.perf_counter_ns()
            _one_run(engine, history, query, plain)
            plain_ms = (time.perf_counter_ns() - started) / 1e6

            started = time.perf_counter_ns()
            tight_result = _one_run(engine, history, query, tight)
            tight_ms = (time.perf_counter_ns() - started) / 1e6

            tracemalloc.start()
            _one_run(engine, history, query, plain)
            _current, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            statuses = dict(cold.requirements)

            mandatory_ids = {
                item[0] for item in cold.requirements
            }

            from sql_toolkit.context_v3 import TaskIntelligenceEngine

            classification = TaskIntelligenceEngine().analyze(
                query,
            ).classification
            priority_of = {
                r.requirement_id: r.priority
                for r in classification.requirements
            }

            mandatory_statuses = {
                key: status for key, status in statuses.items()
                if priority_of.get(key) == "mandatory"
            }

            rows.append({
                "cold_ms": cold_ms,
                "warm_ms": warm_ms,
                "plain_ms": plain_ms,
                "tight_ms": tight_ms,
                "warm_cache_used": warm.metadata.cache_used,
                "equivalence": (
                    [s.items for s in cold.sections]
                    == [s.items for s in warm.sections]
                ),
                "requirements_preserved": (
                    statuses == dict(warm.requirements)
                ),
                "status": str(cold.status),
                "output_bytes": cold.statistics.output_bytes,
                "byte_reduction": cold.statistics.byte_reduction(),
                "selected_tokens": cold.statistics.selected_tokens,
                "token_mode": cold.statistics.token_mode,
                "tight_status": str(tight_result.status),
                "requirement_statuses": statuses,
                "mandatory_statuses": mandatory_statuses,
                "mandatory_ids": sorted(mandatory_ids),
                "rls_state_status": statuses.get("TASK-RLS-STATE"),
                "peak_bytes": peak,
            })

    return rows


def _median(values):
    return statistics.median(values) if values else None


def _spread(values):
    if len(values) < 2:
        return None

    return round(max(values) - min(values), 3)


def _aggregate(rows):
    return {
        "cold_ms_median": _median([r["cold_ms"] for r in rows]),
        "cold_ms_spread": _spread([r["cold_ms"] for r in rows]),
        "warm_ms_median": _median([r["warm_ms"] for r in rows]),
        "warm_ms_spread": _spread([r["warm_ms"] for r in rows]),
        "plain_ms_median": _median([r["plain_ms"] for r in rows]),
        "tight_ms_median": _median([r["tight_ms"] for r in rows]),
        "warm_cache_used": all(r["warm_cache_used"] for r in rows),
        "equivalence_all": all(r["equivalence"] for r in rows),
        "requirements_preserved": all(
            r["requirements_preserved"] for r in rows
        ),
        "statuses": sorted({r["status"] for r in rows}),
        "tight_statuses": sorted({r["tight_status"] for r in rows}),
        "output_bytes": rows[0]["output_bytes"],
        "byte_reduction_median": _median(
            [r["byte_reduction"] for r in rows if r["byte_reduction"]]
        ),
        "selected_tokens": rows[0]["selected_tokens"],
        "token_mode": rows[0]["token_mode"],
        "peak_bytes_max": max(r["peak_bytes"] for r in rows),
        "requirement_statuses": rows[0]["requirement_statuses"],
        "mandatory_statuses": rows[0]["mandatory_statuses"],
        "rls_state_statuses": sorted({
            str(r["rls_state_status"]) for r in rows
        }),
    }


def _ground_truth_met(rule, aggregate):
    statuses = aggregate["requirement_statuses"]

    if not statuses:
        return False

    if rule == "all_satisfiable_mandatory_satisfied":
        # Every mandatory requirement the sources can satisfy must be
        # satisfied; UNSATISFIED for a mandatory requirement is a failure.
        mandatory = aggregate["mandatory_statuses"]
        return all(
            not status.startswith("unsatisfied")
            for status in mandatory.values()
        )

    if rule == "constraints_satisfied":
        return statuses.get("TASK-INT-CONSTRAINTS", "").startswith(
            "satisfied"
        )

    if rule == "object_identity_satisfied":
        return statuses.get("TASK-DEP-OBJECT-IDENTITY", "").startswith(
            "satisfied"
        )

    if rule == "detect_missing_rls":
        return statuses.get("TASK-RLS-STATE") == "unsatisfied"

    return True


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args(argv)

    rows = []
    all_equivalent = True
    all_preserved = True
    all_ground_truth = True

    for name, (history, query, rule) in FIXTURES.items():
        baseline = _baseline_bytes(history, query)

        samples = _measure(history, query, max(1, args.repeats))
        aggregate = _aggregate(samples)

        met = _ground_truth_met(rule, aggregate)

        all_equivalent = all_equivalent and aggregate["equivalence_all"]
        all_preserved = (
            all_preserved and aggregate["requirements_preserved"]
        )
        all_ground_truth = all_ground_truth and met

        rows.append({
            "scenario": name,
            "ground_truth": rule,
            "ground_truth_met": met,
            # Baseline: full rendering of the same facts (no envelope).
            "baseline_bytes": baseline,
            # Optimized: the assembled agent view, which additionally carries
            # mandatory metadata (coverage, limitations, requirements). The
            # two measure different things and are reported separately.
            "assembled_bytes": aggregate["output_bytes"],
            **aggregate,
        })

    payload = {
        "tool": "migrivex",
        "engine": "context_optimizer_v3",
        "core": "integrated",
        "note": (
            "Integrated latency includes every stage and serialization. "
            "baseline_bytes is the full structural rendering of the same "
            "facts; assembled_bytes is the delivered agent view, which also "
            "carries mandatory coverage/limitations/requirements metadata. "
            "They measure different things — this is not a byte reduction "
            "claim. Token counts are estimates unless an exact tokenizer is "
            "supplied; no token saving or agent-capability gain is claimed."
        ),
        "repeats": max(1, args.repeats),
        "scenarios": len(FIXTURES),
        "rows": rows,
        "cold_warm_equivalence": all_equivalent,
        "requirements_preserved": all_preserved,
        "ground_truth_met": all_ground_truth,
    }

    print(json.dumps(payload, indent=2, sort_keys=True))

    return 0 if all(_flags_ok(rows)) else 1


def _flags_ok(rows):
    return (
        all(r["equivalence_all"] for r in rows),
        all(r["requirements_preserved"] for r in rows),
        all(r["ground_truth_met"] for r in rows),
    )


if __name__ == "__main__":
    raise SystemExit(main())
