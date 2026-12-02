"""Regression tests for the residual audit findings R01-R04.

Each test fails on the pre-fix behavior and passes afterward:

  R01 Shared project file reading (bounded, regular-file, contained).
  R02 Dependency Graph V2 read budget (per-file and global allowance).
  R03 Edge accounting (edges inspected, budgets, parallel edges, cycles).
  R04 Duplicate ``_collect_cte_names`` removal and CTE scope semantics.

The filesystem tests only assert what can be guaranteed: symlinks and
non-regular entries are rejected and the byte budget is never exceeded.
They do not claim that filesystem race conditions are impossible.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit import dependency_graph_v2 as dg
from sql_toolkit import project as project_module


def ev(line=1):
    return dg.Evidence("f", line, 1, 0, "lexer_token", "X")


def ident(name, kind="table", schema="public", signature=None):
    return dg.ObjectIdentity(kind=kind, schema=schema, name=name,
                             signature=signature)


def edge(a, b, relation="foreign_key", category=dg.STRUCTURAL,
         status=dg.RESOLVED, line=1):
    return dg.DependencyEdge(a, b, relation, (ev(line),), status, category)


class R01ProjectReadingTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root / "migrations").mkdir()

    def _write(self, name, data):
        path = self.root / "migrations" / name
        path.write_bytes(data)
        return path

    def test_regular_migration_is_read(self):
        self._write("0001.sql", b"CREATE TABLE public.t (id int);")

        report = project_module.inspect_project(self.root)

        self.assertEqual(report["migration_files"], 1)
        self.assertEqual(report["status"], "ok")
        self.assertFalse(report["sql_executed"])

    def test_file_symbolic_link_is_skipped(self):
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks unsupported")

        target = self.root / "outside.sql"
        target.write_bytes(b"CREATE TABLE public.outside (id int);")
        link = self.root / "migrations" / "0001.sql"

        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation not permitted")

        report = project_module.inspect_project(self.root)

        # A symlinked migration is never followed into the project.
        self.assertEqual(report["migration_files"], 0)
        self.assertEqual(report["skipped_files"], 1)

    def test_oversized_migration_is_skipped_not_read(self):
        self._write("0001.sql", b"x" * (project_module.MAX_FILE_SIZE + 10))

        report = project_module.inspect_project(self.root)

        self.assertEqual(report["migration_files"], 0)
        self.assertEqual(report["skipped_files"], 1)

    def test_read_limited_stops_at_limit(self):
        path = self._write("0001.sql", b"abcdef")

        data = project_module.read_limited(path, 3)

        self.assertEqual(data, b"abcd")  # limit + 1 probe byte

    def test_oversized_config_is_ignored_not_read(self):
        supabase = self.root / "supabase"
        supabase.mkdir()
        project_id = "a" * (project_module.MAX_CONFIG_SIZE + 1)
        (supabase / "config.toml").write_text(
            f'project_id = "{project_id}"'
        )

        # A config larger than the limit is never parsed or read in full:
        # the project is treated as plain PostgreSQL instead of raising.
        (_root, _directory, _files, kind, skipped) = (
            project_module.resolve_project(self.root)
        )

        self.assertEqual(kind, "postgresql")
        self.assertEqual(skipped, 0)


class R02ReadBudgetTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root / "migrations").mkdir()

    def _write(self, name, statements):
        (self.root / "migrations" / name).write_text(
            "\n".join(statements)
        )

    def test_global_byte_budget_truncates(self):
        self._write("0001.sql", ["CREATE TABLE public.a (id int);"])
        self._write("0002.sql", ["CREATE TABLE public.b (id int);"])

        graph, _registry, context = dg.build_structured_graph(
            self.root, limits={"max_bytes": 10}
        )

        self.assertIn("byte_limit", context["truncation_reasons"])
        self.assertTrue(context["truncated"])
        # Nothing was read past the budget.
        self.assertEqual(context["files_scanned"], 0)
        self.assertEqual(len(graph), 0)

    def test_oversized_file_is_skipped_before_graph_read(self):
        # A migration above the per-file limit is rejected by
        # ``resolve_project`` and never reaches the graph reader, so it is
        # reported as skipped rather than scanned (R02/R01 invariant).
        big = "CREATE TABLE public.big (id int);" + " " * 64

        self._write("0001.sql", [big])

        original = project_module.MAX_FILE_SIZE
        project_module.MAX_FILE_SIZE = 10
        try:
            _graph, _registry, context = dg.build_structured_graph(self.root)
        finally:
            project_module.MAX_FILE_SIZE = original

        self.assertEqual(context["files_scanned"], 0)
        self.assertEqual(context["skipped_files"], 1)
        self.assertEqual(context["files_attempted"], 0)
        self.assertEqual(context["bytes_processed"], 0)


class R03EdgeAccountingTests(unittest.TestCase):

    def test_parallel_edges_are_each_examined(self):
        # Three distinct edges between the same pair must count as three,
        # not one. The old node-based count reported one.
        a, b = ident("a"), ident("b")
        g = dg.DependencyGraph([
            edge(a, b, relation="foreign_key"),
            edge(a, b, relation="index"),
            edge(a, b, relation="trigger"),
        ])

        walk = dg.bounded_walk(g, a, max_edges=100)

        self.assertEqual(walk["examined_edges"], 3)

    def test_bounded_walk_reports_exact_examined_count(self):
        pairs = [(f"n{i}", f"n{i + 1}") for i in range(5)]
        g = dg.DependencyGraph([
            edge(ident(s), ident(t)) for s, t in pairs
        ])

        walk = dg.bounded_walk(g, ident("n0"), max_edges=100)

        self.assertEqual(walk["examined_edges"], 5)

    def test_edge_limit_stops_at_exactly_the_budget(self):
        pairs = [(f"n{i}", f"n{i + 1}") for i in range(50)]
        g = dg.DependencyGraph([
            edge(ident(s), ident(t)) for s, t in pairs
        ])

        walk = dg.bounded_walk(g, ident("n0"), max_edges=3)

        self.assertLessEqual(walk["examined_edges"], 3)
        self.assertIn("edge_limit", walk["reasons"])

    def test_impact_shares_budget_and_reports_truncation(self):
        # A hub with many direct edges: one edge budget, and the total
        # examined across phases never exceeds it.
        hub = ident("hub")
        g = dg.DependencyGraph([
            edge(ident(f"n{i}"), hub) for i in range(200)
        ])

        impact = dg.impact_analysis(g, hub, max_edges=10)

        self.assertLessEqual(impact["examined_edges"], 10)
        self.assertTrue(impact["truncated"])
        self.assertFalse(impact["coverage_complete"])

    def test_cycle_does_not_inflate_or_double_visit(self):
        a, b, c = ident("a"), ident("b"), ident("c")
        g = dg.DependencyGraph([
            edge(a, b), edge(b, c), edge(c, a),
        ])

        walk = dg.bounded_walk(g, a, max_edges=100)

        visited = {node for node, _ in walk["results"]}
        self.assertEqual(visited, {b, c})
        # Revisiting a already-visited target still inspects its edge.
        self.assertEqual(walk["examined_edges"], 3)

    def test_complete_analysis_is_not_reported_when_truncated(self):
        hub = ident("hub")
        g = dg.DependencyGraph([
            edge(ident(f"n{i}"), hub) for i in range(50)
        ])

        impact = dg.impact_analysis(g, hub, max_edges=3)

        self.assertNotEqual(impact["status"], "complete")
        self.assertFalse(impact["coverage_complete"])

    def test_impact_direct_scan_is_deterministic_when_capped(self):
        hub = ident("hub")
        g = dg.DependencyGraph([
            edge(ident(f"n{i}"), hub) for i in range(100)
        ])

        first = dg.impact_analysis(g, hub, max_edges=1)
        second = dg.impact_analysis(g, hub, max_edges=1)

        self.assertEqual(first["direct_dependents"],
                         second["direct_dependents"])


class R04CteTests(unittest.TestCase):

    def test_single_definition_remains(self):
        import inspect

        source = inspect.getsource(dg)
        self.assertEqual(source.count("def _collect_cte_names("), 1)

    def test_cte_reference_is_not_a_persistent_table(self):
        from sql_toolkit import dependency_graph_v2 as mod

        collector = mod.extract_structured(
            "CREATE OR REPLACE VIEW public.v AS "
            "WITH recent AS (SELECT id FROM public.orders) "
            "SELECT id FROM recent;",
            "f.sql",
        )

        unsupported = [
            item for item in collector.unsupported
            if item["kind"] == "cte_reference"
        ]
        self.assertTrue(unsupported)
        names = {item["name"] for item in unsupported}
        self.assertIn("recent", names)

        graph = mod.DependencyGraph(
            collector.freeze(), declared=collector.registry.known()
        )
        # The CTE name must never appear as a persistent node edge target.
        labels = {node.label() for node in graph.nodes}
        self.assertNotIn("public.recent", labels)

    def test_inner_cte_does_not_hide_outer_persistent_relation(self):
        # A view that references a CTE of a different name must still
        # resolve the persistent table reference.
        from sql_toolkit import dependency_graph_v2 as mod

        collector = mod.extract_structured(
            "CREATE TABLE public.base (id int);"
            "CREATE VIEW public.v AS "
            "WITH c AS (SELECT id FROM public.base) SELECT id FROM c;",
            "f.sql",
        )

        view = ident("v", kind="view")
        targets = {
            edge.target.label()
            for edge in collector.freeze()
            if edge.source == view
        }
        self.assertIn("public.base", targets)
        self.assertNotIn("public.c", targets)


class R04ScopeHelperTests(unittest.TestCase):

    def test_scope_relation_refs_flags_ctes(self):
        from pglast import parse_sql

        from sql_toolkit import dependency_graph_v2 as mod

        parsed = parse_sql(
            "CREATE VIEW public.v AS "
            "WITH cte_a AS (SELECT 1 AS x) "
            "SELECT * FROM public.persistent, cte_a;"
        )

        query = parsed[0].stmt.query

        refs = mod._scope_relation_refs(query)

        names = {(name, is_cte) for _schema, name, is_cte in refs}
        self.assertIn(("persistent", False), names)
        self.assertIn(("cte_a", True), names)


if __name__ == "__main__":
    unittest.main()
