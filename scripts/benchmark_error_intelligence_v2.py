"""Benchmark Error Intelligence V2 (Engine 06, Cores 01-03).

Twelve scenarios with expected outcomes declared before the run. Each is
measured with medians and spread over repeated runs; the script exits non-zero
if any expectation is not met. No real-database root-cause accuracy is claimed:
this measures the static pipeline only.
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
    ErrorField,
    ErrorParser,
    HypothesisState,
    RootCauseEngine,
    RootCauseLimits,
    SQLStateClassifier,
)

#: name -> (input, expected contract)
SCENARIOS = {
    "structural_simple": (
        'ERROR: relation "public.orders" does not exist\nSQLSTATE: 42P01',
        {"sqlstate": "42P01", "min_hypotheses": 1, "category": "structural"},
    ),
    "structured_object": (
        {
            "sqlstate": "42P01",
            "message": 'relation "public.orders" does not exist',
            "schema": "public",
            "table": "orders",
        },
        {"sqlstate": "42P01", "min_hypotheses": 1, "category": "structural"},
    ),
    "multiline": (
        (
            'ERROR: column "customer_id" does not exist\n'
            "LINE 1: SELECT customer_id FROM orders\n"
            "SQLSTATE: 42703"
        ),
        {"sqlstate": "42703", "min_hypotheses": 1, "category": "structural"},
    ),
    "integrity": (
        (
            'ERROR: duplicate key value violates unique constraint '
            '"orders_pkey"\nSQLSTATE: 23505'
        ),
        {"sqlstate": "23505", "min_hypotheses": 1, "category": "integrity"},
    ),
    "authorization": (
        "ERROR: permission denied for table orders\nSQLSTATE: 42501",
        {"sqlstate": "42501", "min_hypotheses": 1,
         "category": "authorization"},
    ),
    "type_error": (
        "ERROR: column x is of type integer\nSQLSTATE: 42804",
        {"sqlstate": "42804", "min_hypotheses": 1, "category": "type"},
    ),
    "transaction": (
        "ERROR: deadlock detected\nSQLSTATE: 40P01",
        {"sqlstate": "40P01", "min_hypotheses": 1, "category": "transaction"},
    ),
    "unknown_code": (
        "ERROR: something odd\nSQLSTATE: ZZ999",
        {"sqlstate": "ZZ999", "max_hypotheses": 0},
    ),
    "ambiguous_context": (
        "ERROR: relation does not exist\nSQLSTATE: 42P01",
        {"sqlstate": "42P01", "min_hypotheses": 1, "category": "structural"},
    ),
    "contradictory_evidence": (
        {
            "sqlstate": "42P01",
            "message": 'relation "public.orders" does not exist',
            "schema": "public",
            "table": "orders",
        },
        {"sqlstate": "42P01", "contradicted": True},
    ),
    "large_input": (
        "ERROR: x\nSQLSTATE: 42601\n" + ("filler line\n" * 5000),
        {"sqlstate": "42601", "truncated": True},
    ),
    "budget_pressure": (
        'ERROR: relation "public.orders" does not exist\nSQLSTATE: 42P01',
        {"sqlstate": "42P01", "max_hypotheses": 1},
    ),
}


def _run(input_value, repeated_limits=None):
    started = time.perf_counter_ns()
    report = ErrorParser().parse(input_value)
    parse_ns = time.perf_counter_ns() - started

    record = report.record
    sqlstate = record.text_of(ErrorField.SQLSTATE)

    started = time.perf_counter_ns()
    classification = SQLStateClassifier().classify_record(record)
    classify_ns = time.perf_counter_ns() - started

    engine = (
        RootCauseEngine(repeated_limits) if repeated_limits
        else RootCauseEngine()
    )

    facts = None

    if isinstance(input_value, dict) and input_value.get("table"):
        facts = {
            f"{input_value.get('schema', '')}.{input_value['table']}": {
                "declared": True,
            },
        }

    started = time.perf_counter_ns()
    hypotheses = engine.analyze(
        sqlstate,
        message=record.text_of(ErrorField.MESSAGE),
        facts=facts,
    )
    cause_ns = time.perf_counter_ns() - started

    return {
        "evidence": report,
        "record": record,
        "sqlstate": sqlstate,
        "classification": classification,
        "hypotheses": hypotheses,
        "parse_ms": parse_ns / 1e6,
        "classify_ms": classify_ns / 1e6,
        "cause_ms": cause_ns / 1e6,
    }


def _check(expected, outcome):
    if "sqlstate" in expected and outcome["sqlstate"] != expected["sqlstate"]:
        return False

    hypotheses = outcome["hypotheses"].hypotheses

    if "min_hypotheses" in expected and len(hypotheses) < expected[
        "min_hypotheses"
    ]:
        return False

    if "max_hypotheses" in expected and len(hypotheses) > expected[
        "max_hypotheses"
    ]:
        return False

    if "category" in expected and not any(
        item.category == expected["category"] for item in hypotheses
    ):
        return False

    if expected.get("contradicted") and not any(
        item.state is HypothesisState.CONTRADICTED_BY_AVAILABLE_EVIDENCE
        for item in hypotheses
    ):
        return False

    if expected.get("truncated"):
        return not outcome["evidence"].coverage.complete

    return True


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args(argv)

    rows = []
    all_ok = True

    for name, (input_value, expected) in SCENARIOS.items():
        limits = (
            RootCauseLimits(max_hypotheses=1)
            if name == "budget_pressure" else None
        )

        samples = []
        last = None

        for _ in range(max(1, args.repeats)):
            tracemalloc.start()
            outcome = _run(input_value, limits)
            _current, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            samples.append({
                "parse_ms": outcome["parse_ms"],
                "classify_ms": outcome["classify_ms"],
                "cause_ms": outcome["cause_ms"],
                "peak": peak,
            })
            last = outcome

        ok = _check(expected, last)
        all_ok = all_ok and ok

        rows.append({
            "scenario": name,
            "expectation_met": ok,
            "parse_ms_median": statistics.median(
                s["parse_ms"] for s in samples
            ),
            "classify_ms_median": statistics.median(
                s["classify_ms"] for s in samples
            ),
            "cause_ms_median": statistics.median(
                s["cause_ms"] for s in samples
            ),
            "total_ms_median": statistics.median(
                s["parse_ms"] + s["classify_ms"] + s["cause_ms"]
                for s in samples
            ),
            "peak_bytes_max": max(s["peak"] for s in samples),
            "hypotheses": len(last["hypotheses"].hypotheses),
            "rules_examined": (
                last["hypotheses"].coverage.rules_examined
            ),
            "parse_complete": last["evidence"].coverage.complete,
        })

    payload = {
        "tool": "migrivex",
        "engine": "error_intelligence_v2",
        "core": "batch_01",
        "note": (
            "Static pipeline only. No live-database root-cause accuracy is "
            "claimed. Expectations are declared in the script."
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
