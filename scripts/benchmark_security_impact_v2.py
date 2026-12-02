"""Benchmark the Security Impact Core on synthetic migrations.

Measures static analysis only — never SQL execution time. Scenarios cover
many RLS tables, many policies, many privilege changes, structural security
changes, several candidate operations and a reduced budget.

Historical reconstruction cost (the two Motor 03 snapshots) is measured
separately from the comparison/correlation cost so the two are never
conflated. Records latency, operations examined, comparisons, findings,
truncations, tracked memory and determinism.

No superiority claim is made here: there is no comparable third-party
benchmark for this engine, so the numbers are descriptive only.
"""

import json
import os
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sql_toolkit.preflight_v2 import (
    SecurityImpactEngine,
    SecurityImpactLimits,
)
from sql_toolkit.preflight_v2.limits import build_impact_budget
from sql_toolkit.preflight_v2.security_impact_adapter import (
    SecurityImpactAdapter,
)
from sql_toolkit.preflight_v2.security_impact_model import (
    SecurityImpactLimits as Limits,
)


def _timed(function):
    start = time.perf_counter()
    result = function()
    return result, (time.perf_counter() - start) * 1000.0


def _snapshot_ms(migrations, candidate, limits):
    """Cost of the two isolated Motor 03 snapshots only."""

    def build():
        adapter = SecurityImpactAdapter(
            limits,
            budget=build_impact_budget(limits),
            reasons=set(),
        )
        adapter.historical(migrations)
        adapter.proposed(migrations, candidate)

    return _timed(build)[1]


def _run(migrations, candidate, *, limits=None):
    engine = SecurityImpactEngine(limits)

    report, first_ms = _timed(
        lambda: engine.analyze(migrations, candidate)
    )
    second = engine.analyze(migrations, candidate)

    deterministic = (
        [item.as_report() for item in report.findings]
        == [item.as_report() for item in second.findings]
        and [item.as_report() for item in report.comparisons]
        == [item.as_report() for item in second.comparisons]
        and report.coverage.reasons == second.coverage.reasons
    )

    snapshots_ms = _snapshot_ms(
        migrations, candidate, limits or Limits()
    )

    used = report.resources.get("used", {})

    return {
        "latency_ms": round(first_ms, 2),
        "historical_snapshot_ms": round(snapshots_ms, 2),
        "comparison_and_correlation_ms": round(
            max(0.0, first_ms - snapshots_ms), 2
        ),
        "operations_examined": report.coverage.operations_examined,
        "comparisons": used.get("comparisons", 0),
        "rules": used.get("rules", 0),
        "findings": len(report.findings),
        "comparison_entries": len(report.comparisons),
        "truncated": report.truncated,
        "reasons": list(report.coverage.reasons),
        "deterministic": deterministic,
    }


def _history(tables, policies, roles=0):
    statements = []

    for index in range(tables):
        statements.append(
            f"CREATE TABLE public.t{index} "
            f"(id int, tenant_id uuid, body text);"
        )
        statements.append(
            f"ALTER TABLE public.t{index} ENABLE ROW LEVEL SECURITY;"
        )

        for number in range(policies):
            # A constant predicate keeps Motor 03's expression classifier
            # fully resolved, so the snapshot completes and the benchmark
            # measures the engine rather than an input limitation.
            statements.append(
                f"CREATE POLICY p{number} ON public.t{index} "
                f"FOR SELECT USING (true);"
            )

    for index in range(roles):
        statements.append(f"CREATE ROLE role{index};")

    return "\n".join(statements)


def main():
    results = {
        "methodology": {
            "timer": "time.perf_counter",
            "memory": "tracemalloc peak (informational)",
            "note": (
                "static analysis time only; not PostgreSQL execution time. "
                "comparison_and_correlation_ms is derived as "
                "latency_ms - historical_snapshot_ms and therefore also "
                "includes Core 02 operation classification."
            ),
            "python": sys.version.split()[0],
            "platform": sys.platform,
        },
        "scenarios": {},
    }

    tracemalloc.start()

    # Many tables with RLS enabled. Snapshot sizes stay below Motor 03's
    # response-byte ceiling so the scenario measures the engine rather than
    # Motor 03 serialization limits.
    migrations = [("0001.sql", _history(40, 0))]
    results["scenarios"]["many_rls_tables_40"] = _run(
        migrations,
        (
            "0002.sql",
            "".join(
                f"ALTER TABLE public.t{i} DISABLE ROW LEVEL SECURITY;"
                for i in range(40)
            ),
        ),
    )

    # Many policies.
    migrations = [("0001.sql", _history(40, 4))]
    candidate = "\n".join(
        f"DROP POLICY p{n} ON public.t{t};"
        for t in range(40) for n in range(2)
    )
    results["scenarios"]["many_policies_160"] = _run(
        migrations, ("0002.sql", candidate)
    )

    # Many privilege changes.
    migrations = [("0001.sql", _history(30, 1) + "\n" + "".join(
        f"CREATE ROLE app{i};" for i in range(30)
    ))]
    candidate = "\n".join(
        f"GRANT SELECT ON public.t{i} TO app{i};" for i in range(30)
    ) + "\n" + "\n".join(
        f"GRANT SELECT ON public.t{i} TO PUBLIC;" for i in range(30)
    )
    results["scenarios"]["many_privilege_changes_60"] = _run(
        migrations, ("0002.sql", candidate)
    )

    # Structural security changes.
    migrations = [("0001.sql", _history(60, 2))]
    candidate = "\n".join(
        f"DROP TABLE public.t{i};" for i in range(0, 60, 2)
    )
    results["scenarios"]["structural_security_changes_30"] = _run(
        migrations, ("0002.sql", candidate)
    )

    # Several candidate operations in one file.
    migrations = [("0001.sql", _history(40, 3, roles=10))]
    candidate = "\n".join(
        [
            "ALTER TABLE public.t0 DISABLE ROW LEVEL SECURITY;",
            "DROP POLICY p0 ON public.t1;",
            "GRANT SELECT ON public.t2 TO PUBLIC;",
            "ALTER TABLE public.t3 FORCE ROW LEVEL SECURITY;",
            "ALTER TABLE public.t4 NO FORCE ROW LEVEL SECURITY;",
        ]
        + [
            f"ALTER TABLE public.t{i} ENABLE ROW LEVEL SECURITY;"
            for i in range(5, 40)
        ]
    )
    results["scenarios"]["multiple_candidate_operations"] = _run(
        migrations, ("0002.sql", candidate)
    )

    # Reduced budget.
    migrations = [("0001.sql", _history(60, 5))]
    candidate = "".join(
        f"ALTER TABLE public.t{i} DISABLE ROW LEVEL SECURITY;"
        for i in range(60)
    )
    results["scenarios"]["budget_pressure"] = _run(
        migrations,
        ("0002.sql", candidate),
        limits=SecurityImpactLimits(max_findings=20, max_work=2000),
    )

    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    results["peak_tracked_mb"] = round(peak / (1024 * 1024), 2)

    print(json.dumps(results, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
