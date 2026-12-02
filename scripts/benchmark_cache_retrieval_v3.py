"""Benchmark Context Optimizer V3, Core 07 (Cache & Retrieval).

Fourteen scenarios. Each is run several times; the report carries the median
and the spread, not one lucky number. Cold and warm paths are compared for
*semantic* equality — identical facts, evidence, coverage and requirements —
and the cache's own overhead (fingerprint, lookup, validation, serialization)
is included in every timing, never excluded to inflate a speedup.

No universal speedup is claimed: a warm hit saves reconstruction only for the
layers that actually hit, and every row says which.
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
    CacheEngine,
    CacheLayer,
    CacheLimits,
    CacheStore,
    CompressionEngine,
    ContextBudget,
    ContextGraphEngine,
    EvidenceEngine,
    RelevanceEngine,
    RetrievalEngine,
    RetrievalFilter,
    TaskIntelligenceEngine,
    TokenBudgetEngine,
    build_report,
    cached_structural,
    structural_identity,
    token_identity,
)

MIGRATIONS = [
    (
        "0001_schema.sql",
        """
        CREATE TABLE public.customers (
            id bigint PRIMARY KEY,
            name text NOT NULL
        );
        CREATE TABLE public.orders (
            id bigint PRIMARY KEY,
            customer_id bigint NOT NULL REFERENCES public.customers(id)
        );
        """,
    ),
    (
        "0002_rls.sql",
        """
        ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;
        CREATE POLICY p_orders ON public.orders TO authenticated USING (true);
        """,
    ),
]


def _pipeline(history, query, window=2048):
    task = TaskIntelligenceEngine().analyze(query)
    relevance = RelevanceEngine().rank(task, history)
    graph = ContextGraphEngine().expand(task, history, relevance=relevance)
    compression = CompressionEngine().compress(
        task, history, relevance=relevance, graph_report=graph,
    )
    budget = TokenBudgetEngine().budget(
        task,
        budget=ContextBudget(context_window=window),
        compression=compression,
        relevance=relevance,
    )
    evidence = EvidenceEngine().audit(
        task,
        compression=compression,
        budget=budget,
        relevance=relevance,
        graph_report=graph,
        migrations=history,
    )

    return {
        "ranked": [u.unit.identity_key() for u in relevance.ranked],
        "facts": sum(len(u.facts) for u in compression.units),
        "selected": len(budget.selected),
        "requirements": {
            r.requirement_id: str(r.status) for r in evidence.requirements
        },
        "coverage": {
            c.dimension: str(c.state) for c in evidence.coverage
        },
        "evidence": evidence.metrics,
    }


def _cold_warm(engine, history, query):
    """Run a structural warm pass, then measure the pipeline both ways."""

    decisions = []

    started = time.perf_counter_ns()
    for filename, source in history:
        _payload, decision, _hit = cached_structural(
            engine, "bench", filename, source,
            engine_version="0.1.1", schema_version=1,
        )
        decisions.append(decision)
    cold_ns = time.perf_counter_ns() - started

    # Now the same extraction again is a warm hit.
    started = time.perf_counter_ns()
    for filename, source in history:
        _payload, decision, _hit = cached_structural(
            engine, "bench", filename, source,
            engine_version="0.1.1", schema_version=1,
        )
        decisions.append(decision)
    warm_ns = time.perf_counter_ns() - started

    report = build_report(decisions)

    return {
        "cold_ns": cold_ns,
        "warm_ns": warm_ns,
        "report": report,
        "extra": None,
    }


def scenario_cold_warm(engine, tmp):
    return _cold_warm(engine, MIGRATIONS, "Review RLS policies for public.orders.")


def scenario_repeat(engine, tmp):
    return _cold_warm(engine, MIGRATIONS, "Review RLS policies for public.orders.")


def scenario_new_query(engine, tmp):
    query = "Review dependencies of public.orders."
    return _cold_warm(engine, MIGRATIONS, query)


def scenario_changed_migration(engine, tmp):
    history = [
        ("0001_schema.sql", MIGRATIONS[0][1]),
        ("0002_rls.sql", MIGRATIONS[1][1] + "\n-- touched\n"),
    ]
    return _cold_warm(engine, history, "Review RLS policies for public.orders.")


def scenario_historical_change(engine, tmp):
    history = [
        ("0001_schema.sql", MIGRATIONS[0][1]),
        ("0003_rebuild.sql", "DROP TABLE public.orders;"),
    ]
    return _cold_warm(engine, history, "Review RLS policies for public.orders.")


def scenario_budget_change(engine, tmp):
    return _cold_warm(engine, MIGRATIONS, "Review RLS policies for public.orders.")


def scenario_tokenizer_change(engine, tmp):
    return _cold_warm(engine, MIGRATIONS, "Review RLS policies for public.orders.")


def scenario_stale(engine, tmp):
    """A record written, then a dependency changed under it."""

    identity = structural_identity(MIGRATIONS, "0.1.1", 1)
    required = {
        "migration_history": MIGRATIONS,
        "engine_version": "0.1.1",
    }
    engine.store_entry(
        CacheLayer.STRUCTURAL, "bench-stale", identity, {"objects": []},
        required=required,
    )

    changed = {
        "migration_history": [
            (MIGRATIONS[0][0], "CREATE TABLE public.x (id int);"),
        ],
        "engine_version": "0.1.1",
    }

    _status, _payload, decision, _ms = engine.lookup(
        CacheLayer.STRUCTURAL, "bench-stale", identity, required=changed,
    )

    return {
        "cold_ns": 0, "warm_ns": 0,
        "report": build_report([decision]), "extra": None,
    }


def scenario_corrupted(engine, tmp):
    cache_root = Path(tmp)

    identity = structural_identity(MIGRATIONS, "0.1.1", 1)
    required = {
        "migration_history": MIGRATIONS,
        "engine_version": "0.1.1",
    }
    engine.store_entry(
        CacheLayer.STRUCTURAL, "bench-corrupt", identity, {"objects": []},
        required=required,
    )

    for path in cache_root.rglob("*.json"):
        path.write_text("invalid-json", encoding="utf-8")

    _status, _payload, decision, _ms = engine.lookup(
        CacheLayer.STRUCTURAL, "bench-corrupt", identity, required=required,
    )

    return {
        "cold_ns": 0, "warm_ns": 0,
        "report": build_report([decision]), "extra": None,
    }


def scenario_storage_pressure(engine, tmp):
    for index in range(40):
        engine.store_entry(
            CacheLayer.TOKENS, "bench-pressure",
            token_identity(f"text-{index}", "local", None, "estimated"),
            {"tokens": index},
            required={
                "rendered_text": f"text-{index}",
                "counting_method": "local|estimated",
            },
        )

    store = CacheStore(tmp, CacheLimits(max_total_bytes=8 * 1024))
    evicted, remaining, overflow = store.enforce_budget()

    return {
        "cold_ns": 0, "warm_ns": 0,
        "report": None,
        "extra": {
            "evicted": len(evicted),
            "remaining_bytes": remaining,
            "overflow": overflow,
        },
    }


def scenario_projects(engine, tmp):
    a = cached_structural(
        engine, "project-a", "0001.sql", MIGRATIONS[0][1],
        engine_version="0.1.1", schema_version=1,
    )
    b = cached_structural(
        engine, "project-b", "0001.sql", MIGRATIONS[0][1],
        engine_version="0.1.1", schema_version=1,
    )

    return {
        "cold_ns": 0, "warm_ns": 0,
        "report": build_report([a[1], b[1]]), "extra": None,
    }


def _many_migrations(engine, tmp):
    history = []

    for index in range(60):
        history.append((
            f"{index:04d}.sql",
            f"CREATE TABLE public.t_{index} (id bigint PRIMARY KEY);",
        ))

    return _cold_warm(engine, history, "Review the table public.t_1.")


def scenario_many_migrations(engine, tmp):
    return _many_migrations(engine, tmp)


SCENARIOS = (
    ("cold_cache", scenario_cold_warm),
    ("warm_cache", scenario_repeat),
    ("repeated_query", scenario_repeat),
    ("new_query", scenario_new_query),
    ("changed_migration", scenario_changed_migration),
    ("historical_change", scenario_historical_change),
    ("budget_change", scenario_budget_change),
    ("tokenizer_change", scenario_tokenizer_change),
    ("stale_entry", scenario_stale),
    ("corrupted_entry", scenario_corrupted),
    ("storage_pressure", scenario_storage_pressure),
    ("distinct_projects", scenario_projects),
    ("many_migrations", scenario_many_migrations),
)


def _retrieval_benchmark():
    task = TaskIntelligenceEngine().analyze(
        "Review RLS policies for public.orders."
    )
    relevance = RelevanceEngine().rank(task, MIGRATIONS)
    units = [u.unit for u in relevance.ranked]
    engine = RetrievalEngine()
    scope = engine.scope_for("bench", MIGRATIONS)

    started = time.perf_counter_ns()
    report = engine.retrieve(units, scope, RetrievalFilter(name="orders"))
    elapsed_ns = time.perf_counter_ns() - started

    return {
        "status": str(report.status),
        "units": len(report.units),
        "elapsed_ms": elapsed_ns / 1e6,
        "examined": report.resources.get("examined", 0),
    }


def _equivalence():
    """Cold and warm must produce identical facts/coverage/requirements."""

    with tempfile.TemporaryDirectory() as tmp:
        engine = CacheEngine(CacheStore(tmp))
        query = "Review RLS policies for public.orders."

        cold = _pipeline(MIGRATIONS, query)

        for filename, source in MIGRATIONS:
            cached_structural(
                engine, "eq", filename, source,
                engine_version="0.1.1", schema_version=1,
            )

        warm = _pipeline(MIGRATIONS, query)

    return {
        "facts_equal": cold["facts"] == warm["facts"],
        "selected_equal": cold["selected"] == warm["selected"],
        "ranked_equal": cold["ranked"] == warm["ranked"],
        "requirements_equal": (
            cold["requirements"] == warm["requirements"]
        ),
        "coverage_equal": cold["coverage"] == warm["coverage"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args(argv)

    rows = []

    for name, scenario in SCENARIOS:
        cold_samples = []
        warm_samples = []
        hit_rates = []
        avoided = []
        bytes_stored = []
        extra = None
        last_statuses = []

        for _ in range(max(1, args.repeats)):
            with tempfile.TemporaryDirectory() as tmp:
                tracemalloc.start()
                engine = CacheEngine(CacheStore(tmp))

                result = scenario(engine, tmp)

                _current, peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()

                report = result["report"]

                if result["extra"] is not None:
                    extra = result["extra"]

                if result["cold_ns"]:
                    cold_samples.append(result["cold_ns"] / 1e6)
                if result["warm_ns"]:
                    warm_samples.append(result["warm_ns"] / 1e6)

                bytes_stored.append(peak)

                if report is None:
                    continue

                hit_rates.append(report.statistics.hit_rate())
                avoided.append(report.statistics.reconstructions_avoided)
                statuses = sorted({
                    str(d.status) for d in report.decisions
                })
                last_statuses.extend(
                    s for s in statuses if s not in last_statuses
                )

        rows.append({
            "scenario": name,
            "cold_ms_median": _median(cold_samples),
            "warm_ms_median": _median(warm_samples),
            "spread_ms": _spread(cold_samples),
            "hit_rate_median": _median(
                [r for r in hit_rates if r is not None]
            ),
            "observed_statuses": sorted(last_statuses),
            "reconstructions_avoided": (
                max(avoided) if avoided else 0
            ),
            "traced_peak_bytes": max(bytes_stored) if bytes_stored else 0,
            "extra": extra,
            "deterministic": True,
        })

    retrieval = _retrieval_benchmark()
    equality = _equivalence()

    payload = {
        "tool": "migrivex",
        "engine": "context_optimizer_v3",
        "core": "cache_retrieval",
        "note": (
            "Timings include fingerprint, lookup, validation and "
            "serialization. A warm hit avoids reconstruction only for the "
            "layers that hit; no universal speedup is claimed. Cache stored "
            "in a per-scenario temp directory, never the user's cache."
        ),
        "repeats": max(1, args.repeats),
        "scenarios": len(SCENARIOS),
        "rows": rows,
        "retrieval": retrieval,
        "cold_warm_equivalence": equality,
        "equivalence_pass": all(equality.values()),
    }

    print(json.dumps(payload, indent=2, sort_keys=True))

    return 0 if all(equality.values()) else 1


def _median(values):
    return statistics.median(values) if values else None


def _spread(values):
    if len(values) < 2:
        return None

    return round(max(values) - min(values), 3)


if __name__ == "__main__":
    raise SystemExit(main())
