"""Benchmark the unified preflight V2 engine.

Ten scenarios cover the shapes the engine must stay bounded on: small and
medium projects, many migrations, many dependencies, many constraints, many
security policies, many candidate operations, incomplete history and budget
pressure, plus a large response. Every number measured here is reported as
measured on this machine; nothing is extrapolated and no comparison with a
different tool is claimed.

Tracemalloc peak memory is the Python allocation peak of the analysis, not
process RSS. A truncation count of zero means the shared budget did not
refuse work, not that the analysis was exhaustive.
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

from sql_toolkit.preflight_v2.diagnostic_contract import (  # noqa: E402
    validate_response,
)
from sql_toolkit.preflight_v2.diagnostic_serialization import (  # noqa: E402
    determinism_signature,
    serialize_result,
)
from sql_toolkit.preflight_v2.preflight_engine import (  # noqa: E402
    MigrationPreflightEngine,
)
from sql_toolkit.preflight_v2.risk_model import (  # noqa: E402
    DiagnosticLimits,
)


def _table(name, columns, constraints=""):
    body = ",\n    ".join(columns)

    if constraints:
        body = f"{body},\n    {constraints}"

    return f"CREATE TABLE public.{name} (\n    {body}\n);\n"


def _columns(index, count=8):
    return [
        f"col_{position} integer" for position in range(count)
    ] + ["id bigint PRIMARY KEY"]


def small_project():
    history = (
        (
            "0001_init.sql",
            _table("users", ["id bigint PRIMARY KEY", "email text NOT NULL"]),
        ),
        (
            "0002_orders.sql",
            _table(
                "orders",
                ["id bigint PRIMARY KEY", "user_id bigint"],
                "CONSTRAINT orders_user_fk "
                "FOREIGN KEY (user_id) REFERENCES public.users(id)",
            ),
        ),
    )

    candidate = (
        "0003_change.sql",
        (
            "ALTER TABLE public.users "
            "ALTER COLUMN email TYPE varchar(120);\n"
            "DROP TABLE public.orders;\n"
        ),
    )

    return history, candidate


def medium_project():
    tables = []

    for index in range(20):
        tables.append(_table(
            f"table_{index}",
            _columns(index),
        ))

        if index:
            tables.append(
                f"ALTER TABLE public.table_{index} "
                f"ADD CONSTRAINT fk_{index} FOREIGN KEY (col_0) "
                f"REFERENCES public.table_{index - 1}(id);\n"
            )

    history = tuple(
        (f"{index:04d}_step.sql", source)
        for index, source in enumerate(tables)
    )

    candidate = (
        "0099_change.sql",
        (
            "CREATE INDEX ix_table_3 ON public.table_3 (col_1);\n"
            "DROP TABLE public.table_19;\n"
        ),
    )

    return history, candidate


def many_migrations(count=200):
    history = tuple(
        (
            f"{index:05d}_step.sql",
            _table(f"t_{index}", ["id bigint PRIMARY KEY", "v text"]),
        )
        for index in range(count)
    )

    candidate = (
        f"{count:05d}_change.sql",
        "DROP TABLE public.t_0;\n",
    )

    return history, candidate


def many_dependencies(width=40):
    header = _table("root", ["id bigint PRIMARY KEY"])

    dependents = "".join(
        _table(
            f"child_{index}",
            ["id bigint PRIMARY KEY", "root_id bigint"],
            f"CONSTRAINT c_{index} FOREIGN KEY (root_id) "
            "REFERENCES public.root(id)",
        )
        for index in range(width)
    )

    history = (("0001_root.sql", header), ("0002_children.sql", dependents))

    candidate = ("0003_change.sql", "DROP TABLE public.root;\n")

    return history, candidate


def many_constraints(count=120):
    columns = ["id bigint PRIMARY KEY"] + [
        f"col_{index} integer" for index in range(count)
    ]

    constraints = ",\n    ".join(
        f"CONSTRAINT ck_{index} CHECK (col_{index} >= 0)"
        for index in range(count)
    )

    history = (
        ("0001_init.sql", _table("wide", columns, constraints)),
    )

    candidate = (
        "0002_change.sql",
        (
            "ALTER TABLE public.wide "
            "ADD CONSTRAINT ck_extra CHECK (col_1 >= -1) NOT VALID;\n"
            "ALTER TABLE public.wide VALIDATE CONSTRAINT ck_extra;\n"
        ),
    )

    return history, candidate


def many_policies(count=60):
    statements = ["ALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;\n"]

    statements.extend(
        f"CREATE POLICY p_{index} ON public.docs "
        f"USING (owner_id = {index});\n"
        for index in range(count)
    )

    history = (
        ("0001_docs.sql", _table(
            "docs", ["id bigint PRIMARY KEY", "owner_id integer"],
        )),
        ("0002_policies.sql", "".join(statements)),
    )

    candidate = (
        "0003_change.sql",
        (
            "DROP POLICY p_0 ON public.docs;\n"
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;\n"
        ),
    )

    return history, candidate


def many_candidate_operations(count=60):
    history = (
        ("0001_init.sql", _table(
            "items", ["id bigint PRIMARY KEY", "v text"],
        )),
    )

    statements = "".join(
        f"ALTER TABLE public.items "
        f"ADD CONSTRAINT ck_{index} CHECK ({index} >= 0) NOT VALID;\n"
        for index in range(count)
    )

    candidate = ("0002_change.sql", statements)

    return history, candidate


def incomplete_history():
    history = (
        ("0001_broken.sql", "CREATE TABLE public.items (\n"),
        ("0002_more.sql", "DROP TABLE public.items;\n"),
    )

    candidate = ("0003_change.sql", "DROP TABLE public.item;\n")

    return history, candidate


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", default=None)
    parser.add_argument("--repeat", type=int, default=1)
    arguments = parser.parse_args(argv)

    scenarios = (
        ("small_project", small_project(), None),
        ("medium_project", medium_project(), None),
        ("many_migrations", many_migrations(200), None),
        ("many_dependencies", many_dependencies(40), None),
        ("many_constraints", many_constraints(120), None),
        ("many_policies", many_policies(60), None),
        ("many_candidate_operations", many_candidate_operations(60), None),
        ("incomplete_history", incomplete_history(), None),
        ("budget_pressure", many_migrations(200), DiagnosticLimits(
            max_files=50, max_declarations=2000, max_work=5000,
            max_operations=500, max_findings=500,
            max_response_bytes=20000,
        )),
        ("large_response", many_candidate_operations(400),
         DiagnosticLimits(max_response_bytes=50000)),
    )

    rows = []

    for name, (history, candidate), limits in scenarios:
        budgets = limits or DiagnosticLimits()

        tracemalloc.start()

        started = time.perf_counter()

        result = None
        error = None

        for _ in range(max(arguments.repeat, 1)):
            try:
                result = MigrationPreflightEngine(budgets).analyze(
                    history, candidate,
                )
            except (ValueError, TypeError) as failure:
                error = str(failure)
                break

        elapsed = time.perf_counter() - started

        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        row = {
            "scenario": name,
            "status": "error" if error else "ok",
            "error": error,
            "total_ms": round(elapsed * 1000, 2),
            "history_files": len(history),
            "history_bytes": sum(
                len(source.encode("utf-8")) for _, source in history
            ),
            "candidate_bytes": len(candidate[1].encode("utf-8")),
            "peak_python_bytes": peak,
        }

        if result is not None:
            sources = {
                item.core: item.duration_ms for item in result.sources
            }

            row.update({
                "core_ms": sources,
                "nodes": _graph_size(result),
                "operations_charged": (
                    result.resources["ledger"]["used"]["operations"]
                ),
                "findings": len(result.findings),
                "criticals": result.criticals,
                "highest_observed_severity": (
                    None if result.highest_observed_severity() is None
                    else str(result.highest_observed_severity())
                ),
                "coverage_complete": result.coverage_complete(),
                "truncations": len(
                    result.resources["ledger"]["refused"]
                ),
                "budget_refusals": result.resources["ledger"]["refused"],
            })

            raw = serialize_result(result, budgets)

            row.update({
                "response_bytes": len(raw.encode("utf-8")),
                "response_violations": list(
                    validate_response(raw, budgets.max_response_bytes)
                ),
                "signature": determinism_signature(result),
            })

            second = MigrationPreflightEngine(budgets).analyze(
                history, candidate,
            )

            row["deterministic"] = (
                determinism_signature(second) == row["signature"]
            )

        rows.append(row)

    report = {
        "tool": "migrivex",
        "engine": "migration_preflight_v2",
        "note": (
            "Measured on this machine only. Peak memory is the Python "
            "allocation peak, not process RSS. No comparison with another "
            "tool is claimed."
        ),
        "deterministic_across_scenarios": all(
            row.get("deterministic", True) for row in rows
        ),
        "scenarios": rows,
    }

    if arguments.project:
        report["project"] = str(Path(arguments.project))

    print(json.dumps(report, indent=2, sort_keys=True))

    return 0


def _graph_size(result):
    usage = result.resources["ledger"]["used"]

    return {
        "nodes": usage.get("nodes", 0),
        "edges": usage.get("edges", 0),
    }


if __name__ == "__main__":
    sys.exit(main())
