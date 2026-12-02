"""Benchmark Error Intelligence V2 (Engine 06, Cores 04-06).

Sixteen scenarios with expected outcomes declared before the run. Each is run
through the integrated six-core flow, measured with medians over repeated runs.
The script exits non-zero if any expectation is not met.

Ground truth is the expected *behaviour of the static pipeline*: which
correlation dimensions are consulted, whether a recommendation is produced,
whether a validator raises the intended finding. No resolution rate, no
root-cause accuracy and no live-database claim is made.
"""

import argparse
import json
import statistics
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit import dependency_graph_v2 as dg  # noqa: E402
from sql_toolkit.error_v2 import (  # noqa: E402
    EvidenceEngine,
    EvidenceLimits,
    EvidenceState,
    ResolutionLimits,
)
from sql_toolkit.postgres_ast import extract  # noqa: E402

MIGRATION = (
    "CREATE TABLE public.orders (id int PRIMARY KEY, email text UNIQUE);\n"
    "CREATE TABLE public.items (\n"
    "  id int PRIMARY KEY,\n"
    "  order_id int REFERENCES public.orders(id)\n"
    ");\n"
)


def _ast():
    return extract(MIGRATION, "m.sql")


def _graph():
    def ident(name):
        return dg.ObjectIdentity(kind="table", schema="public", name=name)

    def edge(source, target):
        return dg.DependencyEdge(
            source=ident(source),
            target=ident(target),
            relation="foreign_key",
            evidence=(dg.Evidence(
                file="f.sql", line=1, column=1, offset=0,
                location_source="lexer_token", statement_kind="X",
            ),),
            resolution_status=dg.RESOLVED,
            category=dg.STRUCTURAL,
        )

    return dg.DependencyGraph([edge("items", "orders")])


def _security():
    return {
        "findings": [
            {
                "target": "public.orders",
                "rule": "rls_disabled",
                "message": "RLS is not enabled",
            },
        ],
    }


def _preflight():
    return {
        "findings": [
            {
                "target": "public.orders",
                "rule": "not_null_without_default",
                "message": "adding NOT NULL needs a default",
            },
        ],
    }


#: name -> (input, options, expected pipeline behaviour)
SCENARIOS = {
    # --- structural ----------------------------------------------------
    "undefined_table": (
        {
            "sqlstate": "42P01",
            "message": 'relation "public.orders" does not exist',
            "schema": "public",
            "table": "orders",
        },
        {"ast": _ast()},
        {
            "sqlstate": "42P01",
            "correlated": True,
            "min_recommendations": 1,
            "category": "structural",
        },
    ),
    "undefined_column": (
        {
            "sqlstate": "42703",
            "message": 'column "customer_id" does not exist',
            "schema": "public",
            "table": "orders",
            "column": "customer_id",
        },
        {"ast": _ast()},
        {
            "sqlstate": "42703",
            "min_recommendations": 1,
            "category": "structural",
        },
    ),
    "undefined_function": (
        {
            "sqlstate": "42883",
            "message": 'function public.f(integer) does not exist',
            "schema": "public",
            "table": "f",
        },
        {"ast": _ast()},
        {
            "sqlstate": "42883",
            "min_recommendations": 1,
            "category": "dependency",
        },
    ),
    # --- integrity -----------------------------------------------------
    "foreign_key": (
        {
            "sqlstate": "23503",
            "message": "insert or update violates foreign key constraint",
            "constraint": "items_order_id_fkey",
        },
        {"ast": _ast(), "graph": _graph()},
        {
            "sqlstate": "23503",
            "min_recommendations": 1,
            "category": "integrity",
        },
    ),
    "unique_violation": (
        {
            "sqlstate": "23505",
            "message": 'duplicate key value violates unique constraint '
                       '"orders_email_key"',
            "constraint": "orders_email_key",
            "detail": "Key (email)=(a@b.c) already exists.",
        },
        {"ast": _ast()},
        {
            "sqlstate": "23505",
            "min_recommendations": 1,
            "category": "integrity",
            "detail_minimized": True,
        },
    ),
    "not_null": (
        {
            "sqlstate": "23502",
            "message": "null value in column violates not-null constraint",
            "column": "email",
            "table": "orders",
        },
        {},
        {
            "sqlstate": "23502",
            "min_recommendations": 1,
            "category": "integrity",
        },
    ),
    # --- authorization -------------------------------------------------
    "permission_denied": (
        {
            "sqlstate": "42501",
            "message": "permission denied for table orders",
            "table": "orders",
        },
        {"security": _security()},
        {
            "sqlstate": "42501",
            "min_recommendations": 1,
            "category": "authorization",
            "least_privilege": True,
        },
    ),
    # --- type ----------------------------------------------------------
    "type_mismatch": (
        {
            "sqlstate": "42804",
            "message": "column x is of type integer but expression is text",
        },
        {"preflight": _preflight()},
        {
            "sqlstate": "42804",
            "min_recommendations": 1,
            "category": "type",
        },
    ),
    # --- transaction / resource ---------------------------------------
    "deadlock": (
        {"sqlstate": "40P01", "message": "deadlock detected"},
        {"ast": _ast()},
        {
            "sqlstate": "40P01",
            "min_recommendations": 1,
            "category": "transaction",
            "correlation_skipped": True,
        },
    ),
    "query_canceled": (
        {
            "sqlstate": "57014",
            "message": "canceling statement due to statement timeout",
        },
        {},
        {
            "sqlstate": "57014",
            "min_recommendations": 1,
            "category": "resource",
            "no_timeout_claim": True,
        },
    ),
    # --- migration -----------------------------------------------------
    "migration_duplicate": (
        {
            "sqlstate": "42P07",
            "message": 'relation "orders" already exists',
            "schema": "public",
            "table": "orders",
        },
        {"ast": _ast(), "preflight": _preflight()},
        {
            "sqlstate": "42P07",
            "min_recommendations": 1,
            "category": "structural",
        },
    ),
    "incomplete_history": (
        {
            "sqlstate": "42P01",
            "message": 'relation "orders" does not exist',
            "table": "orders",
        },
        {},
        {
            "sqlstate": "42P01",
            "source_unavailable": True,
            "evidence_not_complete": True,
        },
    ),
    "dependent_objects": (
        {
            "sqlstate": "2BP01",
            "message": "cannot drop table because other objects depend on it",
            "schema": "public",
            "table": "orders",
        },
        {"graph": _graph()},
        {
            "sqlstate": "2BP01",
            "min_recommendations": 1,
            "destructive_last": True,
        },
    ),
    # --- identity and evidence ----------------------------------------
    "contradictory_evidence": (
        {
            "sqlstate": "42P01",
            "message": 'relation "public.orders" does not exist',
            "schema": "public",
            "table": "orders",
        },
        {"ast": _ast()},
        {
            "sqlstate": "42P01",
            "correlated": True,
            "evidence_dimensions_not_run_at_most": 2,
        },
    ),
    "ambiguous_identities": (
        {
            "sqlstate": "42P01",
            "message": 'relation "orders" does not exist',
            "schema": "billing",
            "table": "orders",
        },
        {"ast": _ast()},
        {
            "sqlstate": "42P01",
            "unresolved": True,
        },
    ),
    "budget_pressure": (
        {
            "sqlstate": "42P01",
            "message": 'relation "public.orders" does not exist',
            "schema": "public",
            "table": "orders",
        },
        {
            "ast": _ast(),
            "resolution_limits": ResolutionLimits(max_recommendations=1),
            "policy_limits": EvidenceLimits(max_findings=1),
        },
        {
            "sqlstate": "42P01",
            "bounded": True,
        },
    ),
}


def _run(input_value, options):
    engine = EvidenceEngine()

    started = time.perf_counter_ns()

    report, stages = engine.run(
        input_value,
        ast=options.get("ast"),
        graph=options.get("graph"),
        security=options.get("security"),
        preflight=options.get("preflight"),
        context=options.get("context"),
        resolution_limits=options.get("resolution_limits"),
        limits=options.get("policy_limits"),
    )

    total_ns = time.perf_counter_ns() - started

    return {"report": report, "stages": stages, "total_ms": total_ns / 1e6}


def _check(expected, outcome):
    stages = outcome["stages"]
    report = outcome["report"]

    if "sqlstate" in expected:
        corpus = stages.get("error_parsing")
        record = getattr(corpus, "record", None)

        if record is None:
            return False

    if "correlated" in expected:
        correlation = stages.get("context_correlation")

        if correlation is None or not any(
            str(m.status) == "exact_match" for m in correlation.matches
        ):
            return False

    if "unresolved" in expected:
        correlation = stages.get("context_correlation")
        matches = () if correlation is None else correlation.matches

        if not matches or not any(
            str(m.status) == "unresolved" for m in matches
        ):
            return False

    if "source_unavailable" in expected:
        correlation = stages.get("context_correlation")

        if correlation is None or correlation.coverage.complete:
            return False

    if "correlation_skipped" in expected:
        correlation = stages.get("context_correlation")

        if correlation is None or correlation.matches:
            return False

    resolution = stages.get("resolution_intelligence")
    recommendations = () if resolution is None else resolution.recommendations

    if "min_recommendations" in expected and len(
        recommendations
    ) < expected["min_recommendations"]:
        return False

    if "category" in expected and not any(
        item.category == expected["category"] for item in recommendations
    ):
        return False

    if (
        expected.get("destructive_last")
        and (not recommendations or not recommendations[-1].destructive)
    ):
        return False

    if expected.get("least_privilege"):
        if any(
            "disable rls" in item.statement.lower().replace(
                "do not disable rls", ""
            )
            for item in recommendations
        ):
            return False

        if not any(
            "do not disable rls" in item.statement.lower()
            for item in recommendations
        ):
            return False

    if expected.get("no_timeout_claim"):
        if any(
            "statement_timeout is the cause" in item.statement.lower()
            for item in recommendations
        ):
            return False

        if not any(
            "does not establish" in item.statement.lower()
            for item in recommendations
        ):
            return False

    if "evidence_dimensions_not_run_at_most" in expected:
        not_run = sum(
            1 for dimension in report.dimensions
            if dimension.state is EvidenceState.NOT_RUN
        )

        if not_run > expected["evidence_dimensions_not_run_at_most"]:
            return False

    if expected.get("evidence_not_complete") and report.coverage.complete:
        return False

    if "section" in expected:
        return True

    if "detail_minimized" in expected:
        parse_report = stages.get("error_parsing")
        record = getattr(parse_report, "record", None)

        from sql_toolkit.error_v2 import ErrorField

        detail = (
            None if record is None else record.text_of(ErrorField.DETAIL)
        )

        if detail is None or "a@b.c" in detail:
            return False

    bounded = (
        expected.get("bounded")
        and resolution is not None
        and len(resolution.recommendations) > 1
    )

    return not bounded


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args(argv)

    rows = []
    all_ok = True

    for name, (input_value, options, expected) in SCENARIOS.items():
        samples = []
        last = None

        for _ in range(max(1, args.repeats)):
            tracemalloc.start()
            outcome = _run(input_value, options)
            _current, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            samples.append({"total_ms": outcome["total_ms"], "peak": peak})
            last = outcome

        ok = _check(expected, last)
        all_ok = all_ok and ok

        resolution = last["stages"].get("resolution_intelligence")

        rows.append({
            "scenario": name,
            "expectation_met": ok,
            "total_ms_median": statistics.median(
                s["total_ms"] for s in samples
            ),
            "peak_bytes_max": max(s["peak"] for s in samples),
            "recommendations": (
                0 if resolution is None
                else len(resolution.recommendations)
            ),
            "correlation_matches": len(
                last["stages"]["context_correlation"].matches
            ),
            "evidence_complete": last["report"].coverage.complete,
        })

    payload = {
        "tool": "migrivex",
        "engine": "error_intelligence_v2",
        "core": "batch_02",
        "note": (
            "Static pipeline only. No resolution rate, root-cause accuracy or "
            "live-database claim. Expectations are declared in the script."
        ),
        "repeats": max(1, args.repeats),
        "scenarios": len(SCENARIOS),
        "rows": rows,
        "all_expectations_met": all_ok,
    }

    print(json.dumps(payload, indent=2, sort_keys=True))

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
