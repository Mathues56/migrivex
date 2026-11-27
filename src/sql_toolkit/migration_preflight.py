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
import sys
from collections import Counter
from pathlib import Path

from pglast import ast, parse_sql
from pglast.parser import ParseError

from .postgres_ast import relation_name
from .project import MAX_FILE_SIZE
from .source_location import SourceLocator

VERSION = "0.2.0"


def inspect_sql(source):

    findings = []

    try:

        statements = parse_sql(source)

    except ParseError:

        return {
            "status": "blocked",
            "reason": "invalid_sql_syntax",
            "sql_executed": False,
            "database_modified": False
        }

    locator = SourceLocator(source)

    for number, raw in enumerate(statements, 1):

        stmt = raw.stmt

        location = locator.for_statement(raw)

        def add(severity, rule, message, target=None,
                number=number, location=location):

            findings.append({
                "statement": number,
                "severity": severity,
                "rule": rule,
                "target": target,
                "message": message,
                "line": location["line"],
                "column": location["column"],
                "offset": location["offset"]
            })

        if isinstance(stmt, ast.DropStmt):

            add(
                "high",
                "drop_object",
                "Object removal requires explicit review."
            )

        elif isinstance(stmt, ast.TruncateStmt):

            add(
                "high",
                "truncate_table",
                "Review potential data loss."
            )

        elif isinstance(stmt, ast.DeleteStmt):

            target = relation_name(stmt.relation)

            if stmt.whereClause is None:

                add(
                    "high",
                    "delete_without_where",
                    "DELETE has no WHERE clause.",
                    target
                )

            else:

                add(
                    "medium",
                    "delete_operation",
                    "Review affected records.",
                    target
                )

        elif isinstance(stmt, ast.UpdateStmt):

            target = relation_name(stmt.relation)

            if stmt.whereClause is None:

                add(
                    "high",
                    "update_without_where",
                    "UPDATE has no WHERE clause.",
                    target
                )

            else:

                add(
                    "medium",
                    "update_operation",
                    "Review affected records.",
                    target
                )

        elif isinstance(stmt, ast.AlterTableStmt):

            target = relation_name(stmt.relation)

            for command in stmt.cmds or ():

                subtype = getattr(
                    command.subtype,
                    "name",
                    ""
                )

                rules = {
                    "AT_DropColumn": (
                        "high",
                        "drop_column"
                    ),
                    "AT_DropConstraint": (
                        "medium",
                        "drop_constraint"
                    ),
                    "AT_AlterColumnType": (
                        "medium",
                        "column_type_change"
                    ),
                    "AT_DisableRowSecurity": (
                        "high",
                        "disable_rls"
                    ),
                    "AT_NoForceRowSecurity": (
                        "high",
                        "remove_forced_rls"
                    ),
                    "AT_DropNotNull": (
                        "medium",
                        "remove_not_null"
                    )
                }

                if subtype in rules:

                    severity, rule = rules[subtype]

                    add(
                        severity,
                        rule,
                        "Review schema or security change.",
                        target
                    )

        elif isinstance(stmt, ast.GrantStmt):

            add(
                "medium",
                "permission_change",
                "Review affected roles and privileges."
            )

        elif isinstance(
            stmt,
            (ast.CreatePolicyStmt, ast.AlterPolicyStmt)
        ):

            add(
                "medium",
                "policy_change",
                "Review row-level access conditions.",
                relation_name(stmt.table)
            )

        elif isinstance(stmt, ast.CreateFunctionStmt):

            add(
                "medium",
                "function_definition",
                "Function body requires separate review."
            )

            for option in stmt.options or ():

                if (
                    option.defname == "security"
                    and isinstance(option.arg, ast.Boolean)
                    and option.arg.boolval
                ):

                    add(
                        "high",
                        "security_definer",
                        "Review owner privileges and search_path."
                    )

        elif isinstance(stmt, ast.DoStmt):

            add(
                "high",
                "procedural_block",
                "Procedural body is not validated."
            )

    counts = Counter(
        item["severity"]
        for item in findings
    )

    return {
        "tool": "sql-toolkit-migration-preflight",
        "version": VERSION,
        "status": (
            "blocked" if counts["high"] else
            "review_required" if findings else
            "empty" if not statements else
            "clean"
        ),
        "statements": len(statements),
        "total_findings": len(findings),
        "severity_counts": dict(counts),
        "findings": findings[:100],
        "truncated": len(findings) > 100,
        "syntax_valid": True,
        "semantic_validation": False,
        "procedural_bodies_validated": False,
        "safe_to_execute_verified": False,
        "live_database_verified": False,
        "sql_executed": False,
        "database_modified": False
    }


def inspect_file(project, migration):

    root = Path(project).resolve(strict=True)

    path = (root / migration).resolve(strict=True)

    if not root.is_dir():

        raise ValueError("Invalid project")

    if not path.is_relative_to(root):

        raise ValueError("File outside project")

    if not path.is_file() or path.suffix.lower() != ".sql":

        raise ValueError("Invalid migration file")

    with path.open("rb") as handle:

        content = handle.read(MAX_FILE_SIZE + 1)

    if len(content) > MAX_FILE_SIZE:

        raise ValueError("File too large")

    report = inspect_sql(
        content.decode("utf-8-sig")
    )

    report["file"] = path.relative_to(root).as_posix()

    return report


def selftest():

    cases = [
        (
            "clean_create",
            "CREATE TABLE public.example (id bigint);",
            "clean"
        ),
        (
            "invalid_syntax",
            "CREATE TABLE ;",
            "blocked"
        ),
        (
            "drop_table",
            "DROP TABLE public.example;",
            "blocked"
        ),
        (
            "truncate_table",
            "TRUNCATE TABLE public.example;",
            "blocked"
        ),
        (
            "delete_without_where",
            "DELETE FROM public.example;",
            "blocked"
        ),
        (
            "delete_with_where",
            "DELETE FROM public.example WHERE id = 1;",
            "review_required"
        ),
        (
            "update_without_where",
            "UPDATE public.example SET id = 1;",
            "blocked"
        ),
        (
            "drop_column",
            "ALTER TABLE public.example DROP COLUMN id;",
            "blocked"
        ),
        (
            "disable_rls",
            "ALTER TABLE public.example DISABLE ROW LEVEL SECURITY;",
            "blocked"
        ),
        (
            "permission_change",
            "GRANT SELECT ON public.example TO reader;",
            "review_required"
        ),
        (
            "policy_change",
            "CREATE POLICY test ON public.example USING (false);",
            "review_required"
        ),
        (
            "security_definer",
            (
                "CREATE FUNCTION public.f() RETURNS integer "
                "LANGUAGE sql SECURITY DEFINER AS $$ SELECT 1 $$;"
            ),
            "blocked"
        ),
        (
            "procedural_block",
            "DO $$ BEGIN NULL; END $$;",
            "blocked"
        ),
        (
            "empty_sql",
            "-- empty migration",
            "empty"
        )
    ]

    tests = {}

    for name, source, expected in cases:

        result = inspect_sql(source)

        tests[name] = (
            result["status"] == expected
            and result["sql_executed"] is False
            and result["database_modified"] is False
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
        choices=["selftest", "inspect"]
    )

    parser.add_argument("--project")
    parser.add_argument("--file")

    args = parser.parse_args()

    if args.command == "selftest":

        report = selftest()

    else:

        if not args.project or not args.file:

            parser.error("Project and file required")

        report = inspect_file(
            args.project,
            args.file
        )

    print(json.dumps(
        report,
        ensure_ascii=True,
        indent=2
    ))

    return {
        "ok": 0,
        "clean": 0,
        "empty": 2,
        "review_required": 2,
        "blocked": 3,
        "failed": 1
    }.get(report["status"], 1)


if __name__ == "__main__":

    try:

        sys.exit(main())

    except (OSError, ValueError):

        print(json.dumps({
            "status": "blocked",
            "reason": "preflight_analysis_failed",
            "sql_executed": False,
            "database_modified": False
        }))

        sys.exit(1)
