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

    tests.update(_structural_selftest(source))

    return {
        "status": (
            "ok" if all(tests.values()) else "failed"
        ),
        "tests": tests,
        "sql_executed": False,
        "database_modified": False
    }


def structural_report(project, migrations=None, search_path=None):
    """Build the V2 structured graph for a project (no legacy projection)."""

    from .dependency_graph_v2 import (
        build_structured_graph,
        compact_graph_summary,
    )

    graph, registry, context = build_structured_graph(
        project, migrations, search_path=search_path
    )

    summary = compact_graph_summary(graph, registry)

    summary.update({
        "tool": "sql-toolkit-dependency-graph-v2",
        "project_type": context["project_type"],
        "scope": "historical_migrations",
        "files_attempted": context.get("files_attempted"),
        "files_scanned": context["files_scanned"],
        "files_failed": context.get("files_failed"),
        "files_with_errors": len(context["errors"]),
        "skipped_files": context["skipped_files"],
        "bytes_processed": context.get("bytes_processed"),
        "errors": context["errors"][:10],
        "declarations": context.get("declarations"),
        "evidence_count": context.get("evidence"),
        "truncated": context.get("truncated", False),
        "truncation_reasons": context.get("truncation_reasons", []),
        "coverage_complete": not context.get("truncated", False)
        and not context["errors"],
        "dependencies_verified": False,
        "live_database_verified": False,
    })

    return summary, graph, registry


def completeness(construction, investigation=None, presentation=None,
                 semantic_unsupported=0):
    """Describe completeness in three explicit dimensions (H07).

    - construction: the graph was built from every readable, parseable file
      within limits (``summary["truncated"]`` false and no read/parse errors).
    - investigation: a specific walk explored fully (or is not applicable).
    - presentation: the serialized result fit the response bounds.

    ``status`` is ``complete`` only when all applicable dimensions are
    complete; ``partial`` otherwise. The pair (complete, truncated) can
    never both be true.
    """

    construction_complete = bool(construction)
    investigation_complete = (
        True if investigation is None else bool(investigation)
    )
    presentation_complete = (
        True if presentation is None else bool(presentation)
    )

    reasons = []

    if not construction_complete:
        reasons.append("construction_incomplete")

    if not investigation_complete:
        reasons.append("investigation_truncated")

    if not presentation_complete:
        reasons.append("presentation_truncated")

    complete = (
        construction_complete
        and investigation_complete
        and presentation_complete
    )

    return {
        "status": "complete" if complete else "partial",
        "truncated": not complete,
        "coverage_complete": complete,
        "completeness": {
            "construction_complete": construction_complete,
            "investigation_complete": investigation_complete,
            "presentation_complete": presentation_complete,
            "semantic_unsupported": semantic_unsupported,
        },
        "reasons": reasons,
    }


def _advanced_command(command, project, migrations, query, limit):

    from .dependency_graph_v2 import (
        condensation,
        impact_analysis,
        shortest_path,
        strongly_connected_components,
        topological_order,
    )

    summary, graph, _registry = structural_report(project, migrations)

    construction_ok = (
        not summary.get("truncated", False)
        and summary.get("files_with_errors", 0) == 0
        and summary.get("skipped_files", 0) == 0
    )

    base = {
        "tool": f"sql-toolkit-dependency-graph-v2.{command}",
        "version": VERSION,
        "scope": "historical_migrations",
        "project_type": summary["project_type"],
        "nodes": summary["nodes"],
        "edges": summary["edges"],
        "construction": {
            "files_scanned": summary.get("files_scanned"),
            "files_with_errors": summary.get("files_with_errors"),
            "skipped_files": summary.get("skipped_files"),
            "truncation_reasons": summary.get("truncation_reasons", []),
            "construction_complete": construction_ok,
        },
        "dependencies_verified": False,
        "live_database_verified": False,
        "sql_executed": False,
        "database_modified": False,
    }

    if command == "structure":

        base.update({
            "relation_types": summary["relation_types"],
            "circular_groups": summary["circular_groups"],
            "declared_objects": summary["declared_objects"],
            "structure_invariants_ok": summary[
                "structure_invariants_ok"
            ],
        })
        base.update(completeness(construction_ok))

        return base

    scc = strongly_connected_components(graph)

    if command == "cycles":

        bounded = max(1, min(limit, 1000))

        groups = [
            [member.label() for member in group]
            for group in scc["circular"]
        ]

        condensed = condensation(graph, scc)
        edges = condensed["edges"]
        edges_truncated = len(edges) > bounded
        groups_truncated = len(groups) > bounded

        base.update({
            "circular_groups": groups[:bounded],
            "total_groups": len(groups),
            "condensation": {
                "components": condensed["components"][:bounded],
                "edges": edges[:bounded],
                "acyclic": condensed["acyclic"],
                "complete": condensed["complete"],
            },
        })
        base.update(completeness(
            construction_ok,
            investigation=condensed["complete"],
            presentation=not (edges_truncated or groups_truncated),
        ))

        return base

    if command == "topology":

        order = topological_order(graph, scc)
        bounded = max(1, min(limit, 500))
        presentation_ok = len(order["objects"]) <= bounded

        base.update({
            "order": order["objects"][:bounded],
            "note": order["note"],
        })
        base.update(completeness(
            construction_ok and order["status"] == "ordered",
            presentation=presentation_ok,
        ))

        return base

    if not query:
        raise ValueError("Target required")

    if command == "path":

        parts = query.split()

        if len(parts) != 2:
            raise ValueError("Two targets required as 'A B'")

        source_resolution = resolve_query(graph, parts[0])
        destination_resolution = resolve_query(graph, parts[1])

        if (source_resolution["status"] != "resolved"
                or destination_resolution["status"] != "resolved"):

            base.update({
                "status": _combine_status(
                    source_resolution, destination_resolution
                ),
                "source": parts[0],
                "destination": parts[1],
                "source_resolution": source_resolution["status"],
                "destination_resolution": destination_resolution["status"],
            })

            return base

        source = source_resolution["identity"]
        destination = destination_resolution["identity"]

        path = shortest_path(graph, source, destination)

        base.update({
            "source": source.label(),
            "destination": destination.label(),
            "path": [identity.label() for identity in path["path"]],
        })

        if path["status"] in ("unknown_source", "unknown_target"):
            base.update({"status": path["status"]})
            return base

        base.update(completeness(
            construction_ok,
            investigation=path["status"] in ("found", "no_path", "same_node"),
        ))
        base["path_status"] = path["status"]

        return base

    resolution = resolve_query(graph, query)

    if resolution["status"] != "resolved":

        payload = {
            "status": resolution["status"],
            "target": query,
        }

        if resolution["status"] == "ambiguous":
            payload["candidates"] = [
                identity.label() for identity in resolution["candidates"]
            ]
            payload["candidate_count"] = len(resolution["candidates"])

        base.update(payload)
        return base

    target = resolution["identity"]

    if command == "impact":

        result = impact_analysis(graph, target)

        base.update(result)

        # Investigation completeness comes from the walk; construction from
        # the summary. Never report complete while either is incomplete.
        base.update(completeness(
            construction_ok,
            investigation=result.get("coverage_complete", False),
        ))
        base["impact_status"] = result.get("status")

        return base

    raise ValueError("Unsupported command")


def _unquote(identifier):

    identifier = identifier.strip()

    if len(identifier) >= 2 and identifier[0] == '"' and identifier[-1] == '"':
        return identifier[1:-1].replace('""', '"')

    return identifier


def _split_unquoted_dots(query):

    parts = []
    current = []
    in_quotes = False
    index = 0

    while index < len(query):

        ch = query[index]

        if ch == '"':
            in_quotes = not in_quotes
            index += 1
            continue

        if ch == "." and not in_quotes:
            parts.append("".join(current))
            current = []
            index += 1
            continue

        current.append(ch)
        index += 1

    parts.append("".join(current))
    return parts


def _parse_query_identity(query):
    """Split a query into (schema, name) honouring quoted identifiers.

    ``public.orders`` -> ("public", "orders"); ``"Mixed.Name"`` -> (None,
    "Mixed.Name"); ``"a.b"."c"`` -> ("a.b", "c").
    """

    parts = []
    current = []
    in_quotes = False
    index = 0

    while index < len(query):

        ch = query[index]

        if ch == '"':

            if in_quotes and index + 1 < len(query) and query[index + 1] == '"':
                current.append('"')
                index += 2
                continue

            in_quotes = not in_quotes
            index += 1
            continue

        if ch == "." and not in_quotes:
            parts.append("".join(current))
            current = []
            index += 1
            continue

        current.append(ch)
        index += 1

    parts.append("".join(current))

    if len(parts) >= 2:
        return parts[-2] if parts[-2] else None, parts[-1]

    return None, parts[0]


def _combine_status(*resolutions):
    """Combine endpoint statuses, preferring the most informative."""

    statuses = {r["status"] for r in resolutions}

    for candidate in ("invalid", "unsupported", "ambiguous", "unknown_target"):
        if candidate in statuses:
            return candidate

    return "unknown_target"


def resolve_query(graph, query):
    """Structured resolution of a query string (F08).

    Returns a dict with an explicit ``status``:

    - ``resolved``      — exactly one identity matched.
    - ``ambiguous``     — several valid interpretations; never auto-picked.
    - ``unknown_target``— nothing matched.
    - ``unsupported``   — the query form cannot be interpreted (e.g. empty).
    - ``invalid``       — malformed identifier quoting.

    The matched identity is in ``identity`` (resolved only), and every valid
    candidate is listed in ``candidates`` for ambiguous results. Quoted
    identifiers are matched case-sensitively and preserve embedded dots;
    unquoted identifiers match case-insensitively for backward compatibility.
    Stored identities are never lower-cased in place.
    """

    raw = query.strip()

    if not raw:
        return {"status": "unsupported", "identity": None, "candidates": []}

    if raw.count('"') % 2 != 0:
        return {"status": "invalid", "identity": None, "candidates": []}

    schema, name = _parse_query_identity(raw)
    terminated = raw.endswith('"') or '"' in raw

    # A dotted unquoted query such as orders.customer_id may denote a
    # column (table.column) rather than schema.table; keep both readings.
    column_table = None
    column_name = None
    parts = _split_unquoted_dots(raw)

    if len(parts) == 2 and schema is not None:
        # Ambiguous: schema.relation or relation.column. Try relation first.
        column_table = parts[0]
        column_name = parts[1]

    candidates = []

    object_kinds = (
        "table", "view", "materialized_view", "sequence", "index",
        "schema", "function", "procedure", "type", "trigger", "policy",
        "extension", "constraint", "object", "relation",
    )

    for node in graph.sorted_nodes():

        if node.kind == "column":
            # Columns are matched only by table.column form.
            if (column_table is not None
                    and node.subobject == column_name
                    and node.name.lower() == column_table.lower()):
                candidates.append(node)
            continue

        if node.kind not in object_kinds:
            continue

        if schema is not None:

            if node.schema is None:
                continue

            if terminated:
                if node.schema != schema or node.name != name:
                    continue
            else:
                if (node.schema.lower() != schema.lower()
                        or node.name.lower() != name.lower()):
                    continue

            candidates.append(node)
            continue

        if terminated:
            if node.name == name:
                candidates.append(node)
        elif (
            node.name.lower() == name.lower()
            or node.label().lower() == raw.lower()
        ):
            candidates.append(node)

    if len(candidates) == 1:
        return {
            "status": "resolved",
            "identity": candidates[0],
            "candidates": candidates,
        }

    if len(candidates) > 1:
        return {
            "status": "ambiguous",
            "identity": None,
            "candidates": sorted(candidates, key=lambda n: n.sort_key()),
        }

    return {"status": "unknown_target", "identity": None, "candidates": []}


def _match_identity(graph, query):
    """Backward-compatible wrapper: return the single identity or None."""

    return resolve_query(graph, query)["identity"]


def _structural_selftest(source):
    """V2 structural-intelligence checks over the same fixture."""

    from .dependency_graph_v2 import (
        DependencyGraph,
        condensation,
        extract_structured,
        impact_analysis,
        shortest_path,
        strongly_connected_components,
        topological_order,
    )

    collector = extract_structured(source, "fixture.sql")
    graph = DependencyGraph(collector.edges)

    table = next(
        node for node in graph.sorted_nodes()
        if node.kind == "table" and node.name == "children"
    )

    parents = next(
        node for node in graph.sorted_nodes()
        if node.kind == "table" and node.name == "parents"
    )

    scc = strongly_connected_components(graph)
    order = topological_order(graph, scc)

    impact = impact_analysis(graph, parents)

    relations = {edge.relation for edge in graph.edges}

    column_edges = [
        edge for edge in graph.edges
        if edge.relation == "foreign_key_column"
    ]

    path = shortest_path(graph, table, parents)

    return {
        "structure_invariants": not graph.check_invariants(),
        "structure_components": len(scc["components"]) > 0,
        "structure_no_false_cycles": scc["circular"] == [],
        "structure_topology_ordered": order["status"] == "ordered",
        "structure_condensation_acyclic": condensation(
            graph, scc
        )["acyclic"],
        "structure_column_dependencies": len(column_edges) >= 1,
        "structure_impact": "public.children" in impact[
            "direct_dependents"
        ],
        "structure_path": path["status"] == "found",
        "structure_state_isolated": all(
            edge.category != "structural"
            for edge in graph.edges
            if edge.relation in ("rls_enabled", "rls_disabled")
        ),
        "structure_relation_coverage": {
            "foreign_key", "index_on", "policy_on",
        }.issubset(relations),
    }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "command",
        choices=[
            "selftest", "index", "search",
            "structure", "topology", "cycles",
            "impact", "path",
        ]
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

        if args.command in (
            "structure", "topology", "cycles", "impact", "path"
        ):

            report = _advanced_command(
                args.command, args.project, args.migrations,
                args.query, args.limit
            )

            print(json.dumps(report, ensure_ascii=True, indent=2))

            return {
                "ok": 0,
                "ordered": 0,
                "complete": 0,
                "partial": 2,
                "empty": 2,
                "failed": 1,
            }.get(report.get("status"), 1)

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
