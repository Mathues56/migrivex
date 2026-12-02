"""Benchmark the Lock & Execution Risk Core on synthetic DDL.

Measures static analysis only — never migration execution time. Scenarios:
many DDL operations, many lock comparisons, multiple targets (foreign keys),
extended transaction blocks and reduced budgets. Records latency,
operations examined, comparisons, tracked memory, truncation and
determinism.
"""

import json
import os
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sql_toolkit.preflight_v2 import (
    LockEngine,
    LockLimits,
    OperationEngine,
)


def _timed(function):
    start = time.perf_counter()
    result = function()
    return result, (time.perf_counter() - start) * 1000.0


def _run(sql, *, limits=None, postgres_version=150000):
    operations = OperationEngine().analyze(
        [("bench.sql", sql)], postgres_version=postgres_version
    )
    engine = LockEngine(limits)

    report, first_ms = _timed(
        lambda: engine.analyze(
            operations.operations, postgres_version=postgres_version
        )
    )
    second = engine.analyze(
        operations.operations, postgres_version=postgres_version
    )

    deterministic = (
        [a.operation_kind for a in report.operations]
        == [a.operation_kind for a in second.operations]
        and [a.modes() for a in report.operations]
        == [a.modes() for a in second.operations]
        and report.coverage.reasons == second.coverage.reasons
    )

    used = report.resources.get("used", {})

    return {
        "latency_ms": round(first_ms, 2),
        "operations": len(report.operations),
        "lock_comparisons": used.get("comparisons", 0),
        "relations_examined": used.get("rules", 0),
        "truncated": report.truncated,
        "reasons": list(report.coverage.reasons),
        "deterministic": deterministic,
    }


def main():
    results = {
        "methodology": {
            "timer": "time.perf_counter",
            "memory": "tracemalloc peak (informational)",
            "note": "static analysis time only; not PostgreSQL execution time",
            "python": sys.version.split()[0],
            "platform": sys.platform,
        },
        "scenarios": {},
    }

    tracemalloc.start()

    # Many DDL operations.
    sql = "".join(
        f"ALTER TABLE public.t{i} ADD COLUMN c{i} int;" for i in range(500)
    )
    results["scenarios"]["many_ddl_500"] = _run(sql)

    # Many indexes -> many comparisons.
    sql = "".join(
        f"CREATE INDEX CONCURRENTLY i{i} ON public.t (c);" for i in range(300)
    )
    results["scenarios"]["many_indexes_300"] = _run(sql)

    # Multiple targets per operation (foreign keys with referenced table).
    sql = "".join(
        f"ALTER TABLE public.a{i} ADD CONSTRAINT fk{i} "
        f"FOREIGN KEY (x) REFERENCES public.b{i}(id);"
        for i in range(200)
    )
    results["scenarios"]["many_foreign_keys_200"] = _run(sql)

    # Extended transaction block.
    sql = "BEGIN; " + "".join(
        f"ALTER TABLE public.t ADD COLUMN c{i} int;" for i in range(200)
    ) + " COMMIT;"
    results["scenarios"]["extended_transaction"] = _run(sql)

    # Reduced budget.
    sql = "".join(
        f"DROP TABLE public.t{i};" for i in range(500)
    )
    results["scenarios"]["budget_pressure"] = _run(
        sql, limits=LockLimits(max_operations=50)
    )

    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    results["peak_tracked_mb"] = round(peak / (1024 * 1024), 2)

    print(json.dumps(results, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
