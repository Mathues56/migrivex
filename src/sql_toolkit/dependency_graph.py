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


def extract_relationships(source, filename):

    edges = []
    locator = SourceLocator(source)

    for raw in parse_sql(source):

        stmt = raw.stmt

        location = locator.for_statement(raw)
        line = location["line"]

        def add(origin, target, relation, line=line,
                location=location):

            if not origin or not target:
                return

            edges.append({
                "source": origin,
                "target": target,
                "relation": relation,
                "file": filename,
                "statement_start_line": line,
                "statement_start_column": location["column"],
                "statement_offset": location["offset"],
                "location_source": location["location_source"],
                "evidence": "postgresql_ast"
            })

        def foreign_key(table, constraint):

            if not isinstance(
                constraint, ast.Constraint
            ):
                return

            kind = getattr(
                constraint.contype, "name", ""
            )

            if kind == "CONSTR_FOREIGN":

                add(
                    table,
                    relation_name(constraint.pktable),
                    "foreign_key"
                )

        if isinstance(stmt, ast.CreateStmt):

            table = relation_name(stmt.relation)

            for item in stmt.tableElts or ():

                if isinstance(item, ast.ColumnDef):

                    for constraint in item.constraints or ():

                        foreign_key(table, constraint)

                elif isinstance(item, ast.Constraint):

                    foreign_key(table, item)

        elif isinstance(stmt, ast.AlterTableStmt):

            table = relation_name(stmt.relation)

            for command in stmt.cmds or ():

                subtype = getattr(
                    command.subtype, "name", ""
                )

                definition = getattr(
                    command, "def_", None
                )

                if subtype == "AT_AddConstraint":

                    foreign_key(table, definition)

                elif subtype == "AT_AddColumn":

                    if isinstance(definition, ast.ColumnDef):

                        for constraint in definition.constraints or ():

                            foreign_key(table, constraint)

                elif subtype in (
                    "AT_EnableRowSecurity",
                    "AT_DisableRowSecurity",
                    "AT_ForceRowSecurity",
                    "AT_NoForceRowSecurity"
                ):

                    mapping = {
                        "AT_EnableRowSecurity": "rls_enabled",
                        "AT_DisableRowSecurity": "rls_disabled",
                        "AT_ForceRowSecurity": "rls_forced",
                        "AT_NoForceRowSecurity": "rls_unforced"
                    }

                    add(
                        table,
                        table,
                        mapping[subtype]
                    )

        elif isinstance(stmt, ast.IndexStmt):

            table = relation_name(stmt.relation)

            index = stmt.idxname or (
                table + ":unnamed_index"
            )

            add(index, table, "index_on")

        elif isinstance(stmt, ast.CreatePolicyStmt):

            table = relation_name(stmt.table)

            add(
                table + ":" + stmt.policy_name,
                table,
                "policy_on"
            )

        elif isinstance(stmt, ast.CreateTrigStmt):

            table = relation_name(stmt.relation)

            trigger = table + ":" + stmt.trigname

            add(trigger, table, "trigger_on")

            add(
                trigger,
                qualified_name(stmt.funcname),
                "trigger_calls"
            )

    return edges


def build_graph(project, migrations=None):

    _root, directory, files, kind, skipped = (
        resolve_project(project, migrations)
    )

    edges = []
    errors = []
    scanned = 0

    for file in files:

        try:

            if not file.resolve().is_relative_to(directory):
                raise ValueError("Invalid path")

            with file.open("rb") as handle:
                content = handle.read(MAX_FILE_SIZE + 1)

            if len(content) > MAX_FILE_SIZE:
                raise ValueError("File too large")

            source = content.decode("utf-8-sig")

            edges.extend(
                extract_relationships(
                    source,
                    file.name
                )
            )

            scanned += 1

        except ParseError:

            errors.append({
                "file": file.name,
                "reason": "parse_error"
            })

        except (OSError, ValueError):

            errors.append({
                "file": file.name,
                "reason": "read_error"
            })

    nodes = {
        name
        for edge in edges
        for name in (
            edge["source"],
            edge["target"]
        )
    }

    report = {
        "tool": "sql-toolkit-dependency-graph",
        "version": VERSION,
        "status": (
            "partial" if errors or skipped else
            "empty" if not files else
            "ok"
        ),
        "project_type": kind,
        "scope": "historical_migrations",
        "files_scanned": scanned,
        "skipped_files": skipped,
        "files_with_errors": len(errors),
        "errors": errors[:10],
        "distinct_labels": len(nodes),
        "relationship_occurrences": len(edges),
        "relationship_types": dict(Counter(
            edge["relation"] for edge in edges
        )),
        "dependencies_verified": False,
        "live_database_verified": False,
        "sql_executed": False,
        "database_modified": False
    }

    return report, edges


def search_edges(edges, query):

    term = query.strip().lower()

    def rank(value):

        value = value.lower()

        if value == term:
            return 300

        if value.split(".")[-1] == term:
            return 200

        if term in value:
            return 100

        return 0

    matches = [
        edge for edge in edges
        if rank(edge["source"])
        or rank(edge["target"])
    ]

    matches.sort(
        key=lambda edge: (
            -max(
                rank(edge["source"]),
                rank(edge["target"])
            ),
            edge["file"],
            edge["statement_start_line"]
        )
    )

    return matches


def selftest():

    source = """
    CREATE TABLE public.parents (
        id bigint PRIMARY KEY
    );

    CREATE TABLE public.children (
        id bigint,
        parent_id bigint
            REFERENCES public.parents(id)
    );

    CREATE INDEX children_parent_idx
        ON public.children(parent_id);

    ALTER TABLE public.children
        ENABLE ROW LEVEL SECURITY;

    CREATE POLICY children_read
        ON public.children
        FOR SELECT USING (false);

    CREATE TRIGGER children_changed
        BEFORE INSERT ON public.children
        FOR EACH ROW
        EXECUTE FUNCTION public.handle_change();

    ALTER TABLE public.children
        ADD CONSTRAINT children_parent_fk
        FOREIGN KEY (parent_id)
        REFERENCES public.parents(id);
    """

    edges = extract_relationships(
        source, "fixture.sql"
    )

    counts = Counter(
        edge["relation"] for edge in edges
    )

    matches = search_edges(
        edges, "public.children"
    )

    tests = {
        "foreign_keys": counts["foreign_key"] == 2,
        "indexes": counts["index_on"] == 1,
        "rls": counts["rls_enabled"] == 1,
        "policies": counts["policy_on"] == 1,
        "triggers": counts["trigger_on"] == 1,
        "trigger_functions": counts["trigger_calls"] == 1,
        "relationship_search": len(matches) == 7,
        "unknown_target": not search_edges(
            edges, "nonexistent_object"
        )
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
        choices=["selftest", "index", "search"]
    )

    parser.add_argument("query", nargs="?")
    parser.add_argument("--project")
    parser.add_argument("--migrations")
    parser.add_argument(
        "--limit", type=int, default=10
    )

    args = parser.parse_args()

    if args.command == "selftest":

        report = selftest()

    else:

        if not args.project:
            parser.error("--project is required")

        report, edges = build_graph(
            args.project, args.migrations
        )

        if args.command == "search":

            if not args.query or not args.query.strip():
                parser.error("Query required")

            matches = search_edges(
                edges, args.query
            )

            limit = max(
                1, min(args.limit, 100)
            )

            report.update({
                "query": args.query,
                "total_matches": len(matches),
                "results": matches[:limit],
                "truncated": len(matches) > limit
            })

    print(json.dumps(
        report,
        ensure_ascii=True,
        indent=2
    ))

    return {
        "ok": 0,
        "partial": 2,
        "empty": 2,
        "failed": 1
    }.get(report["status"], 1)


if __name__ == "__main__":

    try:

        sys.exit(main())

    except (OSError, ValueError):

        print(json.dumps({
            "status": "blocked",
            "reason": "graph_analysis_failed"
        }))

        sys.exit(1)
