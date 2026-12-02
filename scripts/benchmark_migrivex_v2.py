"""Consolidated benchmark for the six Migrivex V2 engines.

Each engine is timed over a fixed, small project and the integrated pipeline
is timed separately. The integrated number comes from one run of the combined
work, never from summing the isolated numbers: the engines share parsing and
do not all run for every input.

Engines measured:

    Engine 01  PostgreSQL AST V2        (postgres_ast.extract)
    Engine 02  Dependency Graph V2      (build_structured_graph)
    Engine 03  Security Intelligence V2 (security_review_v2)
    Engine 04  Migration Preflight V2   (MigrationPreflightEngine.analyze)
    Engine 05  Context Optimizer V3     (ContextOptimizerV3.optimize_document)
    Engine 06  Error Intelligence V2    (ErrorIntelligenceV2.diagnose_document)

No live-database accuracy, no token savings and no composite "quality index"
are claimed. Timings are static and local.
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

from sql_toolkit import dependency_graph_v2  # noqa: E402
from sql_toolkit.context_v3 import ContextOptimizerV3, ContextOptions  # noqa: E402
from sql_toolkit.error_v2 import ErrorIntelligenceV2  # noqa: E402
from sql_toolkit.error_v2.diagnostic_contract import validate_document  # noqa: E402
from sql_toolkit.postgres_ast import extract  # noqa: E402
from sql_toolkit.preflight_v2 import MigrationPreflightEngine  # noqa: E402
from sql_toolkit.security_v2.mcp_adapter import security_review_v2  # noqa: E402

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
    "CREATE VIEW public.v_orders AS SELECT id FROM public.orders;\n"
)


def _timed(operation):
    tracemalloc.start()
    started = time.perf_counter_ns()
    value = operation()
    elapsed = (time.perf_counter_ns() - started) / 1e6
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return value, elapsed, peak


def _project():
    root = Path(tempfile.mkdtemp())
    directory = root / "migrations"
    directory.mkdir()
    (directory / "0001_init.sql").write_text(MIGRATION, encoding="utf-8")
    return root


def _measure(name, operation, repeats):
    samples = []
    value = None

    for _ in range(repeats):
        value, elapsed, peak = _timed(operation)
        samples.append({"ms": elapsed, "peak": peak})

    times = [sample["ms"] for sample in samples]

    return value, {
        "engine": name,
        "runs": repeats,
        "ms_median": round(statistics.median(times), 3),
        "ms_spread": round(max(times) - min(times), 3),
        "peak_bytes_max": max(sample["peak"] for sample in samples),
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args(argv)

    repeats = max(1, args.repeats)
    root = _project()

    ast, ast_row = _measure(
        "postgres_ast_v2",
        lambda: extract(MIGRATION, "0001_init.sql"),
        repeats,
    )

    graph, graph_row = _measure(
        "dependency_graph_v2",
        lambda: dependency_graph_v2.build_structured_graph(root),
        repeats,
    )

    security, security_row = _measure(
        "security_intelligence_v2",
        lambda: security_review_v2(root),
        repeats,
    )

    preflight, preflight_row = _measure(
        "migration_preflight_v2",
        lambda: MigrationPreflightEngine().analyze(
            (("0001_init.sql", MIGRATION),),
            ("0002_more.sql", "CREATE INDEX i ON public.orders (id);"),
        ),
        repeats,
    )

    context, context_row = _measure(
        "context_optimizer_v3",
        lambda: ContextOptimizerV3().optimize_document(
            root, "orders",
            options=ContextOptions(
                token_budget=1024, max_output_bytes=50000,
            ),
        ),
        repeats,
    )

    diagnosis, diagnosis_row = _measure(
        "error_intelligence_v2",
        lambda: ErrorIntelligenceV2().diagnose_document({
            "sqlstate": "42P01",
            "message": 'relation "public.orders" does not exist',
            "schema": "public",
            "table": "orders",
        }, ast=ast),
        repeats,
    )

    # The integrated number is a separate, single measurement of the combined
    # work, not the sum of the isolated rows above.
    def integrated():
        source = extract(MIGRATION, "0001_init.sql")

        dependency_graph_v2.build_structured_graph(root)

        ContextOptimizerV3().optimize_document(
            root, "orders",
            options=ContextOptions(
                token_budget=1024, max_output_bytes=50000,
            ),
        )

        ErrorIntelligenceV2().diagnose_document(
            {
                "sqlstate": "42P01",
                "message": 'relation "public.orders" does not exist',
                "schema": "public",
                "table": "orders",
            },
            ast=source,
        )

    _value, integrated_row = _measure(
        "integrated_ast_graph_context_error", integrated, repeats,
    )

    integrated_row["note"] = (
        "One run of the combined work, not a sum of the isolated rows."
    )

    _text, document = diagnosis
    contract_problems = validate_document(document)

    payload = {
        "tool": "migrivex",
        "engines": 6,
        "repeats": repeats,
        "rows": [
            ast_row, graph_row, security_row, preflight_row,
            context_row, diagnosis_row, integrated_row,
        ],
        "invariants": {
            "ast_objects": len(ast.get("objects", ())),
            "graph_nodes": len(graph[0].nodes),
            "security_status": security.get("status")
            if isinstance(security, dict) else None,
            "preflight_present": preflight is not None,
            "context_status": (
                context[1].get("status")
                if isinstance(context, tuple) else None
            ),
            "diagnosis_contract_valid": not contract_problems,
            "diagnosis_sql_executed": (
                document.get("sql_executed") if isinstance(document, dict)
                else None
            ),
        },
        "note": (
            "Static and local only. No live-database accuracy, no token "
            "savings and no composite quality index are claimed. The "
            "integrated row is measured directly, not summed."
        ),
        "sql_executed": False,
        "database_modified": False,
    }

    print(json.dumps(payload, indent=2, sort_keys=True))

    return 0 if not contract_problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
