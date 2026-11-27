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

from pglast import ast, parse_sql
from pglast.parser import ParseError

from .postgres_ast import qualified_name, relation_name
from .project import MAX_FILE_SIZE, resolve_project
from .source_location import SourceLocator

VERSION = "0.2.0"

RLS_ACTIONS = {
    "AT_EnableRowSecurity": "rls_enabled",
    "AT_DisableRowSecurity": "rls_disabled",
    "AT_ForceRowSecurity": "rls_forced",
    "AT_NoForceRowSecurity": "rls_unforced"
}

TENANT_COLUMNS = {
    "organization_id",
    "tenant_id",
    "workspace_id"
}


def compact(value):

    return json.dumps(
        value,
        ensure_ascii=True,
        separators=(",", ":")
    )


def extract_security(source, filename):

    events = []
    locator = SourceLocator(source)

    for raw in parse_sql(source):

        stmt = raw.stmt

        location = locator.for_statement(raw)

        def add(kind, table=None, location=location, **details):

            events.append({
                "kind": kind,
                "table": table,
                "file": filename,
                "line": location["line"],
                "column": location["column"],
                "offset": location["offset"],
                "location_source": location["location_source"],
                **details
            })

        if isinstance(stmt, ast.CreateStmt):

            table = relation_name(stmt.relation)

            columns = [
                item.colname
                for item in (stmt.tableElts or ())
                if isinstance(item, ast.ColumnDef)
            ]

            add(
                "table_created",
                table,
                tenant_columns=[
                    column for column in columns
                    if column in TENANT_COLUMNS
                ]
            )

        elif isinstance(stmt, ast.AlterTableStmt):

            table = relation_name(stmt.relation)

            for command in stmt.cmds or ():

                subtype = getattr(
                    command.subtype, "name", ""
                )

                if subtype in RLS_ACTIONS:

                    add(
                        RLS_ACTIONS[subtype],
                        table
                    )

                elif subtype == "AT_AddColumn":

                    definition = command.def_

                    if (
                        isinstance(definition, ast.ColumnDef)
                        and definition.colname in TENANT_COLUMNS
                    ):

                        add(
                            "tenant_column_added",
                            table,
                            column=definition.colname
                        )

        elif isinstance(stmt, ast.CreatePolicyStmt):

            add(
                "policy_created",
                relation_name(stmt.table),
                policy=stmt.policy_name,
                command=stmt.cmd_name,
                permissive=bool(stmt.permissive),
                has_using=stmt.qual is not None,
                has_with_check=stmt.with_check is not None
            )

        elif isinstance(stmt, ast.AlterPolicyStmt):

            add(
                "policy_altered",
                relation_name(stmt.table),
                policy=stmt.policy_name,
                has_using=stmt.qual is not None,
                has_with_check=stmt.with_check is not None
            )

        elif isinstance(stmt, ast.CreateFunctionStmt):

            options = {
                option.defname: option.arg
                for option in (stmt.options or ())
            }

            security = options.get("security")

            if (
                isinstance(security, ast.Boolean)
                and security.boolval
            ):

                add(
                    "security_definer_declared",
                    function=qualified_name(stmt.funcname)
                )

        elif isinstance(stmt, ast.GrantStmt):

            event = (
                "grant_declared"
                if stmt.is_grant
                else "revoke_declared"
            )

            targets = stmt.objects or ()

            if not targets:

                add(event)

            for target in targets:

                name = relation_name(target)

                if name:

                    add(event, name)

                else:

                    add(
                        event,
                        target_type=type(target).__name__
                    )

    return events


def security_review(project, query=None,
                    migrations=None, limit=20):

    _root, directory, files, kind, skipped = (
        resolve_project(project, migrations)
    )

    events = []
    errors = []
    scanned = 0

    for file in files:

        try:

            if not file.resolve().is_relative_to(directory):
                raise ValueError("Invalid file path")

            with file.open("rb") as handle:
                content = handle.read(MAX_FILE_SIZE + 1)

            if len(content) > MAX_FILE_SIZE:
                raise ValueError("File too large")

            events.extend(
                extract_security(
                    content.decode("utf-8-sig"),
                    file.name
                )
            )

            scanned += 1

        except (ParseError, OSError, ValueError):

            errors.append(file.name)

    if query:

        term = query.strip().lower()

        if not term or len(term) > 128:
            raise ValueError("Invalid query")

        events = [
            event for event in events
            if any(
                term in str(event.get(field) or "").lower()
                for field in (
                    "table", "function",
                    "policy", "file"
                )
            )
        ]

    counts = Counter(
        event["kind"] for event in events
    )

    priority = {
        "rls_disabled": 0,
        "rls_unforced": 1,
        "security_definer_declared": 2,
        "grant_declared": 3,
        "revoke_declared": 4
    }

    events.sort(
        key=lambda event: (
            priority.get(event["kind"], 5),
            event["file"],
            event["line"]
        )
    )

    limit = max(1, min(limit, 100))

    return {
        "tool": "sql-toolkit-security",
        "version": VERSION,
        "status": (
            "partial" if errors or skipped else
            "empty" if not files else
            "review_required" if events else
            "not_found"
        ),
        "project_type": kind,
        "query": query,
        "scope": "historical_migrations",
        "files_scanned": scanned,
        "files_with_errors": len(errors),
        "skipped_files": skipped,
        "total_events": len(events),
        "event_types": dict(counts),
        "results": events[:limit],
        "truncated": len(events) > limit,
        "effective_permissions_verified": False,
        "tenant_isolation_verified": False,
        "live_database_verified": False,
        "automatic_fix": False,
        "sql_executed": False,
        "database_modified": False
    }


def selftest():

    source = """
    CREATE TABLE public.orders (
        id bigint PRIMARY KEY,
        organization_id bigint
    );

    ALTER TABLE public.orders
        ENABLE ROW LEVEL SECURITY;

    ALTER TABLE public.orders
        FORCE ROW LEVEL SECURITY;

    CREATE POLICY orders_read
        ON public.orders
        FOR SELECT USING (false);

    CREATE POLICY orders_insert
        ON public.orders
        FOR INSERT WITH CHECK (false);

    CREATE FUNCTION public.example()
    RETURNS integer
    LANGUAGE sql
    SECURITY DEFINER
    SET search_path = ''
    AS $$ SELECT 1 $$;

    GRANT SELECT ON public.orders TO reader;

    REVOKE SELECT ON public.orders FROM reader;

    ALTER TABLE public.orders
        DISABLE ROW LEVEL SECURITY;
    """

    events = extract_security(
        source, "fixture.sql"
    )

    counts = Counter(
        event["kind"] for event in events
    )

    tests = {
        "table_detection": counts["table_created"] == 1,
        "tenant_column": any(
            "organization_id" in event.get(
                "tenant_columns", []
            )
            for event in events
        ),
        "rls_enabled": counts["rls_enabled"] == 1,
        "rls_disabled": counts["rls_disabled"] == 1,
        "rls_forced": counts["rls_forced"] == 1,
        "policy_detection": counts["policy_created"] == 2,
        "using_detection": any(
            event.get("has_using") is True
            for event in events
        ),
        "with_check_detection": any(
            event.get("has_with_check") is True
            for event in events
        ),
        "security_definer": (
            counts["security_definer_declared"] == 1
        ),
        "grant_detection": counts["grant_declared"] == 1,
        "revoke_detection": counts["revoke_declared"] == 1
    }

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
        choices=["selftest", "audit", "inspect"]
    )

    parser.add_argument("query", nargs="?")
    parser.add_argument("--project")
    parser.add_argument("--migrations")
    parser.add_argument(
        "--limit", type=int, default=20
    )

    args = parser.parse_args()

    if args.command == "selftest":

        report = selftest()

    else:

        if not args.project:
            parser.error("--project is required")

        if args.command == "inspect" and not args.query:
            parser.error("Query required")

        report = security_review(
            args.project,
            args.query if args.command == "inspect" else None,
            args.migrations,
            args.limit
        )

    print(compact(report))

    return {
        "ok": 0,
        "not_found": 0,
        "review_required": 2,
        "partial": 2,
        "empty": 2,
        "failed": 1
    }.get(report["status"], 1)


if __name__ == "__main__":

    try:

        sys.exit(main())

    except (OSError, ValueError, RuntimeError):

        print(compact({
            "status": "blocked",
            "reason": "security_analysis_failed"
        }))

        sys.exit(1)
