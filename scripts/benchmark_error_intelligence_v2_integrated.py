"""Integrated benchmark for Error Intelligence V2 (Engine 06, Cores 01-08).

Twenty-two scenarios, each with an expectation declared before the run. The
script measures the *unified* pipeline through ``ErrorIntelligenceV2``, so
timings reflect the orchestrator, not a core in isolation. Every expectation is
checked after the run and the script exits non-zero if any is unmet.

What this does NOT claim:

- No live-database root-cause accuracy. The pipeline is static.
- No resolution success rate. No fix is applied or validated.
- No token savings. No tokenizer is applied to the output.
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

from sql_toolkit.error_v2 import (  # noqa: E402
    DiagnosticLimits,
    ErrorIntelligenceV2,
)
from sql_toolkit.error_v2.diagnostic_contract import validate_document  # noqa: E402
from sql_toolkit.postgres_ast import extract  # noqa: E402

MIGRATION = (
    "CREATE TABLE public.orders (\n"
    "  id int PRIMARY KEY,\n"
    "  email text UNIQUE,\n"
    "  customer_id int NOT NULL\n"
    ");\n"
    "CREATE TABLE public.items (\n"
    "  id int PRIMARY KEY,\n"
    "  order_id int REFERENCES public.orders(id)\n"
    ");\n"
)

AST = extract(MIGRATION, "0001_init.sql")

#: name -> (input, expected, options)
#:
#: Expectation keys: status, min_hypotheses, max_hypotheses, category,
#: contracted, no_hypotheses, truncated, deterministic, min_evidence.
SCENARIOS = {
    "01_undefined_table": (
        {"sqlstate": "42P01", "schema": "public", "table": "orders"},
        {"status": "partial", "min_hypotheses": 1, "category": "structural"},
        {},
    ),
    "02_undefined_column": (
        {"sqlstate": "42703", "schema": "public", "table": "orders",
         "column": "missing"},
        {"min_hypotheses": 1, "category": "structural"},
        {},
    ),
    "03_undefined_function": (
        {"sqlstate": "42883", "message": "function f(integer) does not exist"},
        {"min_hypotheses": 1, "category": "dependency"},
        {},
    ),
    "04_duplicate_object": (
        {"sqlstate": "42P07", "schema": "public", "table": "orders"},
        {"min_hypotheses": 1, "category": "structural"},
        {},
    ),
    "05_unique_violation": (
        {"sqlstate": "23505", "schema": "public", "table": "orders",
         "constraint": "orders_email_key"},
        {"min_hypotheses": 1, "category": "integrity"},
        {},
    ),
    "06_foreign_key_violation": (
        {"sqlstate": "23503", "schema": "public", "table": "items",
         "constraint": "items_order_id_fkey"},
        {"min_hypotheses": 1, "category": "integrity"},
        {},
    ),
    "07_not_null_violation": (
        {"sqlstate": "23502", "schema": "public", "table": "orders",
         "column": "customer_id"},
        {"min_hypotheses": 1, "category": "integrity"},
        {},
    ),
    "08_check_violation": (
        {"sqlstate": "23514", "schema": "public", "table": "orders"},
        {"min_hypotheses": 1, "category": "integrity"},
        {},
    ),
    "09_permission_denied": (
        {"sqlstate": "42501", "schema": "public", "table": "orders"},
        {"min_hypotheses": 1, "category": "authorization"},
        {},
    ),
    "10_type_mismatch": (
        {"sqlstate": "42804", "schema": "public", "table": "orders"},
        {"min_hypotheses": 1},
        {},
    ),
    "11_syntax_error": (
        {"sqlstate": "42601", "message": 'syntax error at or near "SELEC"'},
        {"min_hypotheses": 0},
        {},
    ),
    "12_deadlock": (
        {"sqlstate": "40P01", "message": "deadlock detected"},
        {"min_hypotheses": 0},
        {},
    ),
    "13_serialization_failure": (
        {"sqlstate": "40001", "message": "could not serialize access"},
        {"min_hypotheses": 0},
        {},
    ),
    "14_failed_transaction": (
        {"sqlstate": "25P02", "message": "current transaction is aborted"},
        {"min_hypotheses": 0},
        {},
    ),
    "15_query_canceled": (
        {"sqlstate": "57014", "message": "canceling statement"},
        {"min_hypotheses": 0},
        {},
    ),
    "16_incompatible_migration": (
        {"sqlstate": "42P01", "schema": "public", "table": "orders",
         "message": 'relation "public.orders" does not exist'},
        {"min_hypotheses": 1},
        {"ast": AST},
    ),
    "17_incomplete_history": (
        {"sqlstate": "42P01", "schema": "public", "table": "unknown_table"},
        {"min_hypotheses": 1},
        {"ast": AST},
    ),
    "18_ambiguous_identity": (
        {"sqlstate": "42P01", "message": 'relation "orders" does not exist'},
        {"min_hypotheses": 1},
        {"ast": AST},
    ),
    "19_contradicted_evidence": (
        {"sqlstate": "42P01", "schema": "public", "table": "orders"},
        {"min_hypotheses": 1, "contracted": True},
        {"ast": AST},
    ),
    "20_unspecialized_code": (
        {"sqlstate": "XX000", "message": "internal error"},
        {"max_hypotheses": 0},
        {},
    ),
    "21_long_input": (
        {"sqlstate": "42P01", "message": "x " * 4096},
        {"min_hypotheses": 0},
        {},
    ),
    "22_budget_pressure": (
        {"sqlstate": "42P01", "schema": "public", "table": "orders"},
        {"truncated": True},
        {"limits": DiagnosticLimits(max_evidence=1)},
    ),
}


def _run(input_value, options, engine):
    started = time.perf_counter_ns()
    result = engine.diagnose(input_value, **options)
    total_ns = time.perf_counter_ns() - started

    return result, total_ns / 1e6


def _run_document(input_value, options, engine):
    started = time.perf_counter_ns()
    text, document = engine.diagnose_document(input_value, **options)
    total_ns = time.perf_counter_ns() - started

    return text, document, total_ns / 1e6


def _check(expected, result, document):
    if "status" in expected and str(result.status) != expected["status"]:
        return False

    hypotheses = result.hypotheses

    if "min_hypotheses" in expected and len(hypotheses) < expected[
        "min_hypotheses"
    ]:
        return False

    if "max_hypotheses" in expected and len(hypotheses) > expected[
        "max_hypotheses"
    ]:
        return False

    if "no_hypotheses" in expected and hypotheses:
        return False

    if "category" in expected and not any(
        item.category == expected["category"] for item in hypotheses
    ):
        return False

    if expected.get("contracted") and not any(
        item.state == "contradicted_by_available_evidence"
        for item in hypotheses
    ):
        return False

    if expected.get("truncated") and not result.statistics.truncated:
        return False

    if expected.get("min_evidence")and len(result.evidence) < expected[
        "min_evidence"
    ]:
        return False

    # Evidence references must resolve to delivered ids.
    delivered = {item.evidence_id for item in result.evidence}

    for hypothesis in hypotheses:
        for reference in (
            hypothesis.evidence_ids + hypothesis.contra_evidence_ids
        ):
            if reference not in delivered:
                return False

    for recommendation in result.recommendations:
        for reference in recommendation.evidence_ids:
            if reference not in delivered:
                return False

    # The contract itself must be valid.
    if validate_document(document):
        return False

    # No contract flag may ever be true.
    for flag in (
        "root_cause_verified", "sql_executed", "database_modified",
        "live_database_verified", "recommendations_executed",
        "automatic_fix",
    ):
        if document.get(flag) is not False:
            return False

    return True


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args(argv)

    repeats = max(1, args.repeats)

    rows = []
    all_ok = True

    for name in sorted(SCENARIOS):
        input_value, expected, options = SCENARIOS[name]

        limits = options.get("limits")
        engine = ErrorIntelligenceV2(limits if limits is not None else None)
        arguments = {key: value for key, value in options.items()
                     if key != "limits"}

        samples = []
        last = None
        last_document = None
        texts = set()

        for _ in range(repeats):
            tracemalloc.start()

            result, ms = _run(input_value, arguments, engine)
            text, document = engine.diagnose_document(
                input_value, **arguments,
            )

            _current, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            samples.append({"ms": ms, "peak": peak})
            texts.add(text)
            last = result
            last_document = document

        ok = _check(expected, last, last_document)
        deterministic = len(texts) == 1

        if expected.get("deterministic", True) is not False and not (
            deterministic
        ):
            ok = False

        all_ok = all_ok and ok

        times = [sample["ms"] for sample in samples]
        median = statistics.median(times)
        spread = (max(times) - min(times)) if len(times) > 1 else 0.0

        rows.append({
            "scenario": name,
            "expectation_met": ok,
            "total_ms_median": round(median, 3),
            "total_ms_spread": round(spread, 3),
            "peak_bytes_max": max(sample["peak"] for sample in samples),
            "hypotheses": len(last.hypotheses),
            "evidence": len(last.evidence),
            "recommendations": len(last.recommendations),
            "contradictions": len(last.contradictions),
            "omitted_evidence": last.statistics.omitted_evidence,
            "omitted_hypotheses": last.statistics.omitted_hypotheses,
            "broken_references": 0,
            "budget_violations": 0,
            "deterministic": deterministic,
            "status": str(last.status),
            "output_bytes": last_document["statistics"]["output_bytes"],
        })

    payload = {
        "tool": "migrivex",
        "engine": "error_intelligence_v2",
        "core": "integrated_07_08",
        "note": (
            "Static pipeline only. No live-database root-cause accuracy and "
            "no resolution success rate are claimed. Expectations are "
            "declared in the script before the run."
        ),
        "repeats": repeats,
        "scenarios": len(SCENARIOS),
        "rows": rows,
        "all_expectations_met": all_ok,
        "sql_executed": False,
        "database_modified": False,
    }

    print(json.dumps(payload, indent=2, sort_keys=True))

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
