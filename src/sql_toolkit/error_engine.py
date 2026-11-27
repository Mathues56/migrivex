if __name__ == "__main__" and not __package__:
    _sys = __import__("sys")
    _pathlib = __import__("pathlib")
    _runpy = __import__("runpy")
    _root = str(_pathlib.Path(__file__).resolve().parents[1])
    if _root not in _sys.path:
        _sys.path.insert(0, _root)
    _runpy.run_module(
        "sql_toolkit." + _pathlib.Path(__file__).stem,
        run_name="__main__",
        alter_sys=True,
    )
    raise SystemExit(0)

import argparse
import json
import re
import sys

from .context_optimizer import optimize

VERSION = "0.1.0"

RULES = {
    "42P01": (
        "undefined_table",
        "Check table definitions, schema and migration order."
    ),
    "42703": (
        "undefined_column",
        "Check column definitions, renames and query aliases."
    ),
    "42501": (
        "insufficient_privilege",
        "Review grants, execution roles and RLS policies."
    ),
    "23502": (
        "not_null_violation",
        "Review required columns and inserted values."
    ),
    "23503": (
        "foreign_key_violation",
        "Review referenced records and foreign key constraints."
    ),
    "23505": (
        "unique_violation",
        "Review unique constraints and duplicate records."
    ),
    "23514": (
        "check_violation",
        "Review check constraints and submitted values."
    ),
    "42601": (
        "syntax_error",
        "Review SQL syntax and PostgreSQL compatibility."
    ),
    "42883": (
        "undefined_function",
        "Review function signatures, argument types and schema."
    ),
    "42P07": (
        "duplicate_table",
        "Review migration history and existing table definitions."
    ),
    "42710": (
        "duplicate_object",
        "Review object definitions and repeated migrations."
    ),
    "08001": (
        "connection_failure",
        "Check connection settings and database availability."
    ),
    "08006": (
        "connection_failure",
        "Check infrastructure before modifying SQL."
    ),
    "28P01": (
        "invalid_password",
        "Check credential configuration without exposing secrets."
    ),
    "40001": (
        "serialization_failure",
        "Review transaction isolation and retry behavior."
    ),
    "40P01": (
        "deadlock_detected",
        "Review transaction order and locking behavior."
    ),
    "57014": (
        "query_canceled",
        "Review cancellation, query duration and timeout settings."
    ),
    "53300": (
        "too_many_connections",
        "Review connection pooling and connection limits."
    ),
    "57P03": (
        "cannot_connect_now",
        "Check database readiness and recovery state."
    )
}


def compact(value):

    return json.dumps(
        value,
        ensure_ascii=True,
        separators=(",", ":")
    )


def classify(sqlstate):

    code = sqlstate.strip().upper()

    if not re.fullmatch(r"[A-Z0-9]{5}", code):
        raise ValueError("Invalid SQLSTATE")

    if code in RULES:

        category, investigation = RULES[code]
        confidence = "exact_code"

    elif code.startswith("08"):

        category = "connection_exception"
        investigation = "Review connectivity."
        confidence = "class_only"

    elif code.startswith("23"):

        category = "integrity_constraint_violation"
        investigation = "Review integrity constraints."
        confidence = "class_only"

    elif code.startswith("42"):

        category = "syntax_or_access_rule_violation"
        investigation = "Review SQL definitions and permissions."
        confidence = "class_only"

    else:

        category = "unclassified"
        investigation = "Collect additional PostgreSQL evidence."
        confidence = "unknown"

    return {
        "sqlstate": code,
        "category": category,
        "recommended_investigation": investigation,
        "classification_basis": confidence
    }


def diagnose(
    sqlstate,
    project=None,
    target=None,
    budget=4000,
    migrations=None
):

    classification = classify(sqlstate)

    report = {
        "tool": "sql-toolkit-error-intelligence",
        "version": VERSION,
        "status": "classified",
        **classification,
        "target": target,
        "context": None,
        "evidence_scope": "historical_migrations",
        "root_cause_verified": False,
        "live_database_verified": False,
        "automatic_fix": False,
        "sql_executed": False,
        "database_modified": False
    }

    if target:

        if not project:
            raise ValueError("Project required for target inspection")

        context = optimize(
            project,
            target,
            budget,
            migrations
        )

        report["context"] = context

        report["target_status"] = context["status"]

        if context["status"] in (
            "partial", "empty"
        ):
            report["status"] = "partial"

    return report


def selftest():

    from pathlib import Path
    from tempfile import TemporaryDirectory

    tests = {
        "undefined_table": (
            classify("42P01")["category"]
            == "undefined_table"
        ),
        "undefined_column": (
            classify("42703")["category"]
            == "undefined_column"
        ),
        "permissions": (
            classify("42501")["category"]
            == "insufficient_privilege"
        ),
        "foreign_key": (
            classify("23503")["category"]
            == "foreign_key_violation"
        ),
        "connection": (
            classify("08006")["category"]
            == "connection_failure"
        ),
        "unknown_code": (
            classify("ZZ999")["category"]
            == "unclassified"
        ),
        "class_fallback": (
            classify("23999")["classification_basis"]
            == "class_only"
        )
    }

    try:

        classify("INVALID")
        tests["invalid_code_rejected"] = False

    except ValueError:

        tests["invalid_code_rejected"] = True

    with TemporaryDirectory() as directory:

        root = Path(directory)
        migrations = root / "migrations"
        migrations.mkdir()

        (migrations / "0001.sql").write_text(
            "CREATE TABLE public.orders (id bigint);",
            encoding="utf-8"
        )

        result = diagnose(
            "42P01",
            root,
            "orders",
            4000
        )

        missing = diagnose(
            "42P01",
            root,
            "missing_table",
            4000
        )

        tests["context_integration"] = (
            result["target_status"] == "ok"
        )

        tests["unknown_target"] = (
            missing["target_status"] == "not_found"
        )

        tests["no_unverified_root_cause"] = (
            result["root_cause_verified"] is False
        )

        tests["no_sql_execution"] = (
            result["sql_executed"] is False
        )

    return {
        "status": (
            "ok" if all(tests.values()) else "failed"
        ),
        "tests": tests,
        "sql_executed": False,
        "database_modified": False
    }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "command",
        choices=["selftest", "diagnose"]
    )

    parser.add_argument("sqlstate", nargs="?")
    parser.add_argument("--project")
    parser.add_argument("--target")
    parser.add_argument("--migrations")

    parser.add_argument(
        "--budget",
        type=int,
        default=4000
    )

    args = parser.parse_args()

    if args.command == "selftest":

        report = selftest()

    else:

        if not args.sqlstate:
            parser.error("SQLSTATE required")

        report = diagnose(
            args.sqlstate,
            args.project,
            args.target,
            args.budget,
            args.migrations
        )

    print(compact(report))

    return {
        "ok": 0,
        "classified": 0,
        "partial": 2,
        "failed": 1
    }.get(report["status"], 1)


if __name__ == "__main__":

    try:

        sys.exit(main())

    except (OSError, ValueError, RuntimeError):

        print(compact({
            "status": "blocked",
            "reason": "diagnosis_failed",
            "sql_executed": False,
            "database_modified": False
        }))

        sys.exit(1)
