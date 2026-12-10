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
from importlib.metadata import version

from .parser_backend import ParseError, ast, get_backend

from .project import MAX_FILE_SIZE, resolve_project
from .source_location import SourceLocator

VERSION = "0.2.0"

# Constructs whose structure is extracted from dedicated AST nodes and is
# considered fully covered by this engine.
FULL_COVERAGE = (
    "table",
    "column",
    "primary_key",
    "foreign_key",
    "unique_constraint",
    "check_constraint",
    "index",
    "view",
    "materialized_view",
    "function",
    "procedure",
    "trigger",
    "sequence",
    "enum",
    "extension",
    "policy",
    "schema",
    "alter_table",
    "drop",
)

# Constructs that are recognized but only partially described, because the
# AST does not expose enough information for a faithful structural model.
LIMITED_COVERAGE = (
    "domain",
    "composite_type",
    "range_type",
    "aggregate",
    "operator",
    "rule",
    "publication",
    "subscription",
    "event_trigger",
    "foreign_table",
    "table_partition",
    "inherited_table",
    "expression_index",
    "generated_column",
    "identity_column",
)

STMT_KINDS = {
    "CreateStmt": "table",
    "CreateTableAsStmt": "table_as",
    "ViewStmt": "view",
    "CreateSeqStmt": "sequence",
    "CreateEnumStmt": "enum",
    "CreateExtensionStmt": "extension",
    "CreateSchemaStmt": "schema",
    "CreateFunctionStmt": "function",
    "CreateTrigStmt": "trigger",
    "CreatePolicyStmt": "policy",
    "IndexStmt": "index",
    "AlterTableStmt": "alter_table",
    "DropStmt": "drop",
}


def relation_name(node):
    if node is None:
        return None

    name = getattr(node, "relname", None)
    schema = getattr(node, "schemaname", None)

    if not name:
        return None

    return f"{schema}.{name}" if schema else name


def qualified_name(parts):
    return ".".join(
        part.sval
        for part in (parts or ())
        if isinstance(part, ast.String)
    )


def enum_name(value):
    return getattr(value, "name", None) or (
        None if value is None else str(value)
    )


def string_list(nodes):
    return [
        node.sval
        for node in (nodes or ())
        if isinstance(node, ast.String)
    ]


def constraint_summary(constraint, columns):
    """Describe one ``Constraint`` node without inventing details."""

    kind = enum_name(constraint.contype)

    summary = {
        "type": kind,
        "name": constraint.conname,
    }

    if kind in ("CONSTR_PRIMARY", "CONSTR_UNIQUE"):
        summary["columns"] = list(columns)

    elif kind == "CONSTR_FOREIGN":
        summary["columns"] = [
            key.sval
            for key in (constraint.fk_attrs or ())
            if isinstance(key, ast.String)
        ]
        summary["references"] = relation_name(constraint.pktable)
        summary["references_columns"] = string_list(
            constraint.pk_attrs
        )
        summary["on_delete"] = enum_name(
            constraint.fk_del_action
        )
        summary["on_update"] = enum_name(
            constraint.fk_upd_action
        )

    elif kind == "CONSTR_CHECK":
        summary["expression_present"] = (
            getattr(constraint, "raw_expr", None) is not None
        )

    elif kind == "CONSTR_NOTNULL":
        summary["columns"] = list(columns)

    return summary


def table_constraints(table_elts):
    """Collect column-level and table-level constraints."""

    constraints = []

    for item in table_elts or ():

        if isinstance(item, ast.ColumnDef):

            for constraint in item.constraints or ():

                if not isinstance(constraint, ast.Constraint):
                    continue

                constraints.append(
                    constraint_summary(
                        constraint,
                        [item.colname]
                    )
                )

        elif isinstance(item, ast.Constraint):

            constraints.append(
                constraint_summary(
                    item,
                    string_list(item.keys)
                )
            )

    return constraints


def extract(source, filename):
    objects = []
    statements = get_backend().parse(source)
    locator = SourceLocator(source)

    for raw in statements:
        stmt = raw.stmt

        location = locator.for_statement(raw)

        def add(kind, name, location=location, kind_hint=None,
                **details):

            objects.append({
                "kind": kind,
                "name": name,
                "file": filename,
                "line": location["line"],
                "column": location["column"],
                "offset": location["offset"],
                "statement_type": kind_hint or kind,
                "evidence": {
                    "location_source": location["location_source"],
                    "reported_offset": location["reported_offset"],
                    "origin": "postgresql_ast"
                },
                **details
            })

        statement_kind = STMT_KINDS.get(
            type(stmt).__name__, "other"
        )

        if isinstance(stmt, ast.CreateStmt):

            columns = [
                item.colname
                for item in (stmt.tableElts or ())
                if isinstance(item, ast.ColumnDef)
            ]

            constraints = table_constraints(stmt.tableElts)

            add(
                "table",
                relation_name(stmt.relation),
                statement_type="CREATE TABLE",
                columns=columns,
                constraints=constraints,
                inheritance_present=bool(
                    getattr(stmt, "inhRelations", None)
                ),
                partition_present=bool(
                    getattr(stmt, "partbound", None)
                    or getattr(stmt, "partspec", None)
                ),
                coverage="full"
            )

        elif isinstance(stmt, ast.CreateTableAsStmt):

            operator = enum_name(stmt.objtype)

            if operator == "OBJECT_MATVIEW":
                kind = "materialized_view"
                statement_type = "CREATE MATERIALIZED VIEW"
            else:
                kind = "view"
                statement_type = "CREATE VIEW"

            add(
                kind,
                relation_name(stmt.into.rel),
                statement_type=statement_type,
                if_not_exists=bool(
                    getattr(stmt, "if_not_exists", False)
                ),
                coverage="full"
            )

        elif isinstance(stmt, ast.ViewStmt):

            add(
                "view",
                relation_name(stmt.view),
                statement_type="CREATE VIEW",
                coverage="full"
            )

        elif isinstance(stmt, ast.CreateSeqStmt):

            add(
                "sequence",
                relation_name(stmt.sequence),
                statement_type="CREATE SEQUENCE",
                coverage="full"
            )

        elif isinstance(stmt, ast.CreateEnumStmt):

            add(
                "enum",
                qualified_name(stmt.typeName),
                statement_type="CREATE TYPE ENUM",
                labels=string_list(stmt.vals),
                coverage="full"
            )

        elif isinstance(stmt, ast.CreateExtensionStmt):

            add(
                "extension",
                stmt.extname,
                statement_type="CREATE EXTENSION",
                coverage="full"
            )

        elif isinstance(stmt, ast.CreateSchemaStmt):

            add(
                "schema",
                stmt.schemaname,
                statement_type="CREATE SCHEMA",
                coverage="full"
            )

        elif isinstance(stmt, ast.CreateFunctionStmt):

            procedure = bool(getattr(stmt, "is_procedure", False))

            add(
                "procedure" if procedure else "function",
                qualified_name(stmt.funcname),
                statement_type=(
                    "CREATE PROCEDURE" if procedure
                    else "CREATE FUNCTION"
                ),
                coverage="full"
            )

        elif isinstance(stmt, ast.CreateTrigStmt):

            add(
                "trigger",
                stmt.trigname,
                statement_type="CREATE TRIGGER",
                table=relation_name(stmt.relation),
                coverage="full"
            )

        elif isinstance(stmt, ast.CreatePolicyStmt):

            add(
                "policy",
                stmt.policy_name,
                statement_type="CREATE POLICY",
                table=relation_name(stmt.table),
                coverage="full"
            )

        elif isinstance(stmt, ast.IndexStmt):

            params = stmt.indexParams or ()

            add(
                "index",
                stmt.idxname,
                statement_type="CREATE INDEX",
                table=relation_name(stmt.relation),
                unique=bool(getattr(stmt, "unique", False)),
                method=stmt.accessMethod,
                columns=[
                    param.name for param in params
                    if isinstance(getattr(param, "name", None), str)
                ],
                expression_index=any(
                    not isinstance(
                        getattr(param, "name", None), str
                    )
                    for param in params
                ),
                coverage="full"
            )

        elif isinstance(stmt, ast.AlterTableStmt):

            add(
                "alter_table",
                relation_name(stmt.relation),
                statement_type="ALTER TABLE",
                coverage="full"
            )

        elif isinstance(stmt, ast.DropStmt):

            add(
                "drop",
                None,
                statement_type="DROP",
                removes=enum_name(stmt.removeType),
                if_exists=bool(getattr(stmt, "missing_ok", False)),
                cascade=enum_name(stmt.behavior) == "DROP_CASCADE",
                coverage="full"
            )

        elif statement_kind == "other":

            add(
                "other",
                type(stmt).__name__,
                statement_type=type(stmt).__name__,
                coverage="limited"
            )

    coverage_kinds = {item["kind"] for item in objects}

    return {
        "statements": len(statements),
        "objects": objects,
        "statement_types": dict(Counter(
            type(raw.stmt).__name__
            for raw in statements
        )),
        "coverage": {
            "full": [
                kind for kind in FULL_COVERAGE
                if kind in coverage_kinds
            ],
            "limited": sorted({
                item["kind"] for item in objects
                if item.get("coverage") == "limited"
            })
        },
        "supported_constructs": list(FULL_COVERAGE),
        "limited_constructs": list(LIMITED_COVERAGE)
    }


def analyze(project, migrations=None, limit=20):

    _root, directory, files, kind, skipped = (
        resolve_project(project, migrations)
    )

    objects = []
    errors = []
    statement_types = Counter()
    statements = 0
    clean = 0

    for file in files:

        try:
            if not file.resolve().is_relative_to(directory):
                raise ValueError("Invalid file path")

            with file.open("rb") as handle:
                content = handle.read(MAX_FILE_SIZE + 1)

            if len(content) > MAX_FILE_SIZE:
                raise ValueError("File too large")

            source = content.decode("utf-8-sig")

            result = extract(source, file.name)

            statements += result["statements"]
            objects.extend(result["objects"])

            statement_types.update(
                result["statement_types"]
            )

            clean += 1

        except ParseError:
            errors.append({
                "file": file.name,
                "reason": "parse_error"
            })

        except (OSError, ValueError):
            errors.append({
                "file": file.name,
                "reason": "file_read_error"
            })

    counts = Counter(
        item["kind"] for item in objects
    )

    limit = max(1, min(limit, 100))

    return {
        "tool": "sql-toolkit-postgres-ast",
        "version": VERSION,
        "parser_version": version("pglast"),
        "status": (
            "review_required" if errors or skipped else
            "empty" if not files else
            "ok"
        ),
        "project_type": kind,
        "scope": "historical_migrations",
        "files_discovered": len(files),
        "clean_files": clean,
        "skipped_files": skipped,
        "files_with_errors": len(errors),
        "statements": statements,
        "statement_types": dict(statement_types),
        "object_occurrences": len(objects),
        "object_types": dict(counts),
        "objects": objects[:limit],
        "errors": errors[:limit],
        "truncated": (
            len(objects) > limit or
            len(errors) > limit
        ),
        "supported_constructs": list(FULL_COVERAGE),
        "limited_constructs": list(LIMITED_COVERAGE),
        "existence": "historical_declaration_only",
        "semantic_validation": False,
        "plpgsql_bodies_validated": False,
        "database_connected": False,
        "sql_executed": False,
        "database_modified": False
    }


def selftest():

    source = """
    CREATE TABLE public.example (
        id bigint PRIMARY KEY
    );

    CREATE INDEX example_idx
        ON public.example(id);

    ALTER TABLE public.example
        ENABLE ROW LEVEL SECURITY;

    CREATE POLICY example_read
        ON public.example
        FOR SELECT USING (false);

    CREATE VIEW public.example_view AS
        SELECT id FROM public.example;
    """

    result = extract(source, "fixture.sql")

    kinds = {
        item["kind"]
        for item in result["objects"]
    }

    tests = {
        "table_detection": "table" in kinds,
        "index_detection": "index" in kinds,
        "policy_detection": "policy" in kinds,
        "alter_detection": "alter_table" in kinds,
        "view_detection": "view" in kinds,
        "statement_count": result["statements"] == 5
    }

    try:
        get_backend().parse("CREATE TABLE ;")
        tests["invalid_syntax"] = False
    except ParseError:
        tests["invalid_syntax"] = True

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
        choices=["selftest", "analyze"]
    )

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

        report = analyze(
            args.project,
            args.migrations,
            args.limit
        )

    print(json.dumps(
        report,
        ensure_ascii=True,
        indent=2
    ))

    return {
        "ok": 0,
        "review_required": 2,
        "empty": 2,
        "failed": 1
    }.get(report["status"], 1)


if __name__ == "__main__":

    try:
        sys.exit(main())

    except (OSError, ValueError):
        print(json.dumps({
            "status": "blocked",
            "reason": "analysis_failed"
        }))
