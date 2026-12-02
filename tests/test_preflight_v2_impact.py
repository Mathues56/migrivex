"""Tests for the Impact Analysis Core (Engine 04, third core).

Each test builds a real Dependency Graph V2 from synthetic SQL, classifies a
candidate with the Operation Intelligence engine, and investigates impact.
Expectations are derived from the SQL text, never from the code under test.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit import dependency_graph_v2 as dg
from sql_toolkit.preflight_v2 import (
    ImpactEngine,
    ImpactKind,
    ImpactKnowledge,
    ImpactLevel,
    ImpactLimits,
    MigrationStateOrchestrator,
    OperationEngine,
)
from sql_toolkit.preflight_v2.impact_adapter import GraphAdapter
from sql_toolkit.preflight_v2.impact_rules import parse_target


def build_graph(*sources):
    collector = dg.extract_structured(
        "\n".join(sources), "history.sql"
    )
    return dg.DependencyGraph(
        collector.freeze(), declared=collector.registry.known()
    )


def investigate(graph, candidate_sql, *, state=None, limits=None):
    operations = OperationEngine().analyze(
        [("candidate.sql", candidate_sql)], state=state
    )
    return ImpactEngine(limits).analyze(graph, operations.operations)


def find(report, operation_kind):
    matches = [
        item for item in report.impacts
        if item.operation_kind == operation_kind
    ]
    assert matches, (operation_kind, [i.operation_kind for i in report.impacts])
    return matches[0]


def identities(relationships):
    return {item.identity for item in relationships}


class DirectDependencyTests(unittest.TestCase):

    def test_drop_table_direct_dependents(self):
        graph = build_graph("""
            CREATE TABLE public.customers (id int PRIMARY KEY);
            CREATE TABLE public.orders (
                id int,
                customer_id int REFERENCES public.customers(id)
            );
        """)

        report = investigate(graph, "DROP TABLE public.customers;")
        impact = find(report, "DROP_TABLE")

        self.assertEqual(impact.impact_kind, ImpactKind.DIRECT_DEPENDENCY)
        self.assertIn("table:public.orders", identities(impact.direct))

    def test_view_is_table_level_dependent(self):
        graph = build_graph("""
            CREATE TABLE public.orders (id int, customer_id int);
            CREATE VIEW public.v AS SELECT id FROM public.orders;
        """)

        report = investigate(graph, "DROP TABLE public.orders;")
        impact = find(report, "DROP_TABLE")

        self.assertIn("view:public.v", identities(impact.direct))

    def test_isolated_table_has_no_known_dependents(self):
        graph = build_graph("""
            CREATE TABLE public.alone (id int);
        """)

        report = investigate(graph, "DROP TABLE public.alone;")
        impact = find(report, "DROP_TABLE")

        self.assertEqual(
            impact.impact_kind, ImpactKind.NO_KNOWN_DEPENDENTS
        )
        self.assertTrue(impact.resolved)
        # NO_KNOWN_DEPENDENTS is not a proof of absence.
        self.assertEqual(impact.knowledge, ImpactKnowledge.INFERRED)


class TransitiveAndPathTests(unittest.TestCase):

    def test_transitive_chain(self):
        graph = build_graph("""
            CREATE TABLE public.a (id int PRIMARY KEY);
            CREATE TABLE public.b (
                id int PRIMARY KEY,
                a_id int REFERENCES public.a(id)
            );
            CREATE TABLE public.c (
                id int PRIMARY KEY,
                b_id int REFERENCES public.b(id)
            );
        """)

        report = investigate(graph, "DROP TABLE public.a;")
        impact = find(report, "DROP_TABLE")

        self.assertIn("table:public.b", identities(impact.direct))
        self.assertIn("table:public.c", identities(impact.transitive))

    def test_paths_present_for_transitive(self):
        graph = build_graph("""
            CREATE TABLE public.a (id int PRIMARY KEY);
            CREATE TABLE public.b (id int PRIMARY KEY,
                a_id int REFERENCES public.a(id));
            CREATE TABLE public.c (id int PRIMARY KEY,
                b_id int REFERENCES public.b(id));
        """)

        report = investigate(graph, "DROP TABLE public.a;")
        impact = find(report, "DROP_TABLE")

        self.assertTrue(impact.paths)
        deepest = max(path.depth for path in impact.paths)
        self.assertGreaterEqual(deepest, 2)

    def test_diamond_dependency(self):
        graph = build_graph("""
            CREATE TABLE public.top (id int PRIMARY KEY);
            CREATE TABLE public.left_t (id int PRIMARY KEY,
                top_id int REFERENCES public.top(id));
            CREATE TABLE public.right_t (id int PRIMARY KEY,
                top_id int REFERENCES public.top(id));
            CREATE TABLE public.bottom (id int PRIMARY KEY,
                l int REFERENCES public.left_t(id),
                r int REFERENCES public.right_t(id));
        """)

        report = investigate(graph, "DROP TABLE public.top;")
        impact = find(report, "DROP_TABLE")

        direct = identities(impact.direct)
        self.assertIn("table:public.left_t", direct)
        self.assertIn("table:public.right_t", direct)
        self.assertIn("table:public.bottom", identities(impact.transitive))

    def test_cycle_does_not_loop(self):
        graph = build_graph("""
            CREATE TABLE public.x (id int PRIMARY KEY);
            CREATE TABLE public.y (id int PRIMARY KEY,
                x_id int REFERENCES public.x(id));
            ALTER TABLE public.x
                ADD COLUMN y_id int REFERENCES public.y(id);
        """)

        report = investigate(graph, "DROP TABLE public.x;")

        # Terminates and reports y as a dependent; no infinite loop.
        impact = find(report, "DROP_TABLE")
        self.assertIn("table:public.y", identities(impact.direct) |
                      identities(impact.transitive))


class ColumnPrecisionTests(unittest.TestCase):

    def test_table_level_dependency_is_not_promoted_to_column(self):
        # The graph knows the view references the table, not which column.
        graph = build_graph("""
            CREATE TABLE public.orders (id int, customer_id int);
            CREATE VIEW public.v AS SELECT id FROM public.orders;
        """)

        report = investigate(
            graph,
            "ALTER TABLE public.orders DROP COLUMN customer_id;",
        )
        impact = find(report, "DROP_COLUMN")

        self.assertEqual(
            impact.impact_kind, ImpactKind.POTENTIAL_STRUCTURAL_IMPACT
        )
        # The view appears only at table level, never as a column dependency.
        self.assertIn("view:public.v", identities(impact.transitive))
        for relationship in impact.direct:
            self.assertNotEqual(relationship.level, ImpactLevel.COLUMN)

    def test_index_on_dropped_column_is_column_level(self):
        graph = build_graph("""
            CREATE TABLE public.orders (id int, customer_id int);
            CREATE INDEX idx_c ON public.orders (customer_id);
        """)

        report = investigate(
            graph,
            "ALTER TABLE public.orders DROP COLUMN customer_id;",
        )
        impact = find(report, "DROP_COLUMN")

        self.assertEqual(impact.impact_kind, ImpactKind.DIRECT_DEPENDENCY)
        entry = [r for r in impact.direct
                 if r.identity == "index:public.idx_c"]
        self.assertTrue(entry)
        self.assertEqual(entry[0].level, ImpactLevel.COLUMN)

    def test_index_on_other_column_is_not_a_dependent(self):
        graph = build_graph("""
            CREATE TABLE public.orders (id int, amount numeric);
            CREATE INDEX idx_amount ON public.orders (amount);
        """)

        report = investigate(
            graph,
            "ALTER TABLE public.orders DROP COLUMN id;",
        )
        impact = find(report, "DROP_COLUMN")

        self.assertNotIn("index:public.idx_amount", identities(impact.direct))
        self.assertNotIn(
            "index:public.idx_amount", identities(impact.transitive)
        )


class IdentityTests(unittest.TestCase):

    def test_qualified_identifiers(self):
        graph = build_graph("""
            CREATE TABLE public.customers (id int PRIMARY KEY);
            CREATE TABLE public.orders (id int,
                customer_id int REFERENCES public.customers(id));
        """)

        report = investigate(graph, "DROP TABLE public.customers;")
        impact = find(report, "DROP_TABLE")

        self.assertIn("table:public.orders", identities(impact.direct))

    def test_quoted_identifiers(self):
        graph = build_graph("""
            CREATE TABLE "Sales"."Customers" ("ID" int PRIMARY KEY);
            CREATE TABLE "Sales"."Orders" (
                "ID" int, "CustomerID" int
                    REFERENCES "Sales"."Customers"("ID"));
        """)

        report = investigate(
            graph, 'DROP TABLE "Sales"."Customers";'
        )
        impact = find(report, "DROP_TABLE")

        self.assertEqual(impact.impact_kind, ImpactKind.DIRECT_DEPENDENCY)
        self.assertTrue(any(
            "Orders" in identity for identity in identities(impact.direct)
        ))

    def test_same_name_different_schema(self):
        graph = build_graph("""
            CREATE SCHEMA a;
            CREATE SCHEMA b;
            CREATE TABLE a.thing (id int PRIMARY KEY);
            CREATE TABLE b.thing (id int PRIMARY KEY);
            CREATE TABLE public.user_t (id int,
                ref_a int REFERENCES a.thing(id));
        """)

        report = investigate(graph, "DROP TABLE b.thing;")
        impact = find(report, "DROP_TABLE")

        # public.user_t references a.thing, not b.thing.
        self.assertNotIn(
            "table:public.user_t", identities(impact.direct)
        )

    def test_unqualified_target_is_inconclusive(self):
        graph = build_graph("""
            CREATE TABLE public.orders (id int);
        """)

        report = investigate(graph, "DROP TABLE orders;")
        impact = find(report, "DROP_TABLE")

        self.assertFalse(impact.resolved)
        self.assertEqual(impact.impact_kind, ImpactKind.UNKNOWN_IMPACT)
        self.assertIn("target_schema_not_stated", impact.unknowns)

    def test_target_not_in_graph(self):
        graph = build_graph("""
            CREATE TABLE public.orders (id int);
        """)

        report = investigate(graph, "DROP TABLE public.ghost;")
        impact = find(report, "DROP_TABLE")

        self.assertEqual(impact.impact_kind, ImpactKind.UNKNOWN_IMPACT)
        self.assertFalse(impact.knowledge == ImpactKnowledge.KNOWN)

    def test_parse_target_ambiguity(self):
        self.assertEqual(
            parse_target("public.orders", ImpactLevel.TABLE),
            ("public", "orders", None),
        )
        self.assertEqual(
            parse_target("public.orders.col", ImpactLevel.COLUMN),
            ("public", "orders", "col"),
        )
        # Two-part column target has no stated schema.
        self.assertEqual(
            parse_target("orders.col", ImpactLevel.COLUMN),
            (None, "orders", "col"),
        )


class RecreatedObjectTests(unittest.TestCase):

    def test_drop_then_recreate_yields_ambiguous_not_direct(self):
        # Motor 02 downgrades a reference to a drop-then-recreated name to
        # ``ambiguous`` (H06). The impact adapter only counts resolved
        # structural edges, so it must not claim the view as a proven
        # dependent of an ambiguous identity.
        graph = build_graph("""
            CREATE TABLE public.t (id int);
            DROP TABLE public.t;
            CREATE TABLE public.t (id int, name text);
            CREATE VIEW public.v AS SELECT id FROM public.t;
        """)

        report = investigate(graph, "DROP TABLE public.t;")
        impact = find(report, "DROP_TABLE")

        self.assertNotIn("view:public.v", identities(impact.direct))
        # The conclusion is conservative: no proven dependents.
        self.assertEqual(
            impact.impact_kind, ImpactKind.NO_KNOWN_DEPENDENTS
        )
        self.assertEqual(impact.knowledge, ImpactKnowledge.INFERRED)


class CascadeRestrictTests(unittest.TestCase):

    def test_cascade_declared_is_recorded(self):
        graph = build_graph("""
            CREATE TABLE public.customers (id int PRIMARY KEY);
            CREATE TABLE public.orders (id int,
                customer_id int REFERENCES public.customers(id));
        """)

        report = investigate(
            graph, "DROP TABLE public.customers CASCADE;"
        )
        impact = find(report, "DROP_TABLE")

        self.assertEqual(impact.cascade, "declared")
        # Known dependents are still investigated, unknowns kept explicit.
        self.assertIn("table:public.orders", identities(impact.direct))

    def test_restrict_is_recorded(self):
        graph = build_graph("""
            CREATE TABLE public.customers (id int PRIMARY KEY);
        """)

        report = investigate(
            graph, "DROP TABLE public.customers;"
        )
        impact = find(report, "DROP_TABLE")

        self.assertTrue(impact.restrict)


class MultipleOperationTests(unittest.TestCase):

    def test_multiple_targets_and_operations(self):
        graph = build_graph("""
            CREATE TABLE public.a (id int PRIMARY KEY);
            CREATE TABLE public.b (id int PRIMARY KEY);
            CREATE TABLE public.refs (
                id int,
                a_id int REFERENCES public.a(id),
                b_id int REFERENCES public.b(id));
        """)

        report = investigate(
            graph,
            "DROP TABLE public.a; DROP TABLE public.b;",
        )

        drops = [
            item for item in report.impacts
            if item.operation_kind == "DROP_TABLE"
        ]
        self.assertEqual(len(drops), 2)
        for impact in drops:
            self.assertIn("table:public.refs", identities(impact.direct))

    def test_operations_processed_in_declared_order(self):
        graph = build_graph("""
            CREATE TABLE public.t (id int);
        """)

        report = investigate(
            graph,
            "ALTER TABLE public.t ADD COLUMN x int;"
            "DROP TABLE public.t;",
        )

        indexes = [item.statement_index for item in report.impacts]
        self.assertEqual(indexes, sorted(indexes))


class SharedBudgetTests(unittest.TestCase):

    def test_global_budget_shared_across_operations(self):
        graph = build_graph("""
            CREATE TABLE public.a (id int PRIMARY KEY);
            CREATE TABLE public.b (id int PRIMARY KEY);
            CREATE TABLE public.x (id int,
                a_id int REFERENCES public.a(id));
            CREATE TABLE public.y (id int,
                b_id int REFERENCES public.b(id));
        """)

        limits = ImpactLimits(max_operations=2, max_edges=1000)
        report = investigate(
            graph,
            "DROP TABLE public.a; DROP TABLE public.b;",
            limits=limits,
        )

        self.assertLessEqual(len(report.impacts), 2)
        # Both operations ran within a shared budget.
        self.assertEqual(len(report.impacts), 2)

    def test_edge_limit_truncates_and_marks(self):
        edges = []
        for index in range(40):
            edges.append((
                dg.ObjectIdentity("table", f"n{index}", schema="public"),
                dg.ObjectIdentity("table", "hub", schema="public"),
                "foreign_key",
                (dg.Evidence("h.sql", 1, 1, 0, "lexer_token", "X"),),
                dg.RESOLVED,
                dg.STRUCTURAL,
            ))
        declared = {
            dg.ObjectIdentity("table", "hub", schema="public"),
        } | {source for source, *_ in edges}
        graph = dg.DependencyGraph(
            [
                dg.DependencyEdge(
                    source=s, target=t, relation=r, evidence=e,
                    resolution_status=st, category=c,
                )
                for s, t, r, e, st, c in edges
            ],
            declared=declared,
        )

        report = investigate(
            graph,
            "DROP TABLE public.hub;",
            limits=ImpactLimits(max_edges=5),
        )

        self.assertFalse(report.coverage.complete)
        self.assertTrue(report.truncated)
        self.assertIn("edge_limit", report.reasons)

    def test_operations_limit(self):
        graph = build_graph("""
            CREATE TABLE public.a (id int);
            CREATE TABLE public.b (id int);
        """)

        report = investigate(
            graph,
            "DROP TABLE public.a; DROP TABLE public.b;",
            limits=ImpactLimits(max_operations=1),
        )

        self.assertEqual(len(report.impacts), 1)
        self.assertIn("operations_limit", report.reasons)


class PreservationTests(unittest.TestCase):

    def test_original_graph_unchanged(self):
        graph = build_graph("""
            CREATE TABLE public.customers (id int PRIMARY KEY);
            CREATE TABLE public.orders (id int,
                customer_id int REFERENCES public.customers(id));
        """)

        before_nodes = set(graph.nodes)
        before_edges = list(graph.edges)

        investigate(graph, "DROP TABLE public.customers;")

        self.assertEqual(graph.nodes, before_nodes)
        self.assertEqual(graph.edges, before_edges)

    def test_evidence_preserved_from_history(self):
        graph = build_graph("""
            CREATE TABLE public.customers (id int PRIMARY KEY);
            CREATE TABLE public.orders (id int,
                customer_id int REFERENCES public.customers(id));
        """)

        report = investigate(graph, "DROP TABLE public.customers;")
        impact = find(report, "DROP_TABLE")

        order = next(
            item for item in impact.direct
            if item.identity == "table:public.orders"
        )

        self.assertTrue(order.evidence)
        for evidence in order.evidence:
            self.assertEqual(evidence.origin, "historical")
            self.assertEqual(evidence.file, "history.sql")
            self.assertGreaterEqual(evidence.line, 1)

    def test_state_never_claimed_live(self):
        graph = build_graph("CREATE TABLE public.t (id int);")
        report = investigate(graph, "DROP TABLE public.t;")
        payload = report.to_payload()

        self.assertFalse(payload["sql_executed"])
        self.assertFalse(payload["database_modified"])
        self.assertFalse(payload["live_database_verified"])
        self.assertFalse(payload["effective_schema_verified"])

    def test_determinism(self):
        graph = build_graph("""
            CREATE TABLE public.top (id int PRIMARY KEY);
            CREATE TABLE public.l (id int, r int REFERENCES public.top(id));
            CREATE TABLE public.r (id int, r int REFERENCES public.top(id));
        """)

        first = investigate(graph, "DROP TABLE public.top;")
        second = investigate(graph, "DROP TABLE public.top;")

        self.assertEqual(
            [item.impact_kind for item in first.impacts],
            [item.impact_kind for item in second.impacts],
        )
        self.assertEqual(
            [identities(item.direct) for item in first.impacts],
            [identities(item.direct) for item in second.impacts],
        )
        self.assertEqual(first.reasons, second.reasons)


class IntegrationTests(unittest.TestCase):

    def test_three_component_integration(self):
        history = [("0001.sql", """
            CREATE TABLE public.customers (id int PRIMARY KEY);
            CREATE TABLE public.orders (
                id int, customer_id int REFERENCES public.customers(id));
            CREATE VIEW public.v_orders AS SELECT id FROM public.orders;
        """)]

        state = MigrationStateOrchestrator().reconstruct(
            history
        ).historical_state
        collector = dg.extract_structured(
            history[0][1], "0001.sql"
        )
        graph = dg.DependencyGraph(
            collector.freeze(), declared=collector.registry.known()
        )

        report = investigate(
            graph,
            "ALTER TABLE public.orders ALTER COLUMN customer_id TYPE uuid;",
            state=state,
        )

        impact = find(report, "ALTER_COLUMN_TYPE")
        self.assertTrue(impact.resolved)
        self.assertIn(impact.impact_kind, (
            ImpactKind.DIRECT_DEPENDENCY,
            ImpactKind.POTENTIAL_STRUCTURAL_IMPACT,
        ))

    def test_unknown_operation_skipped_with_coverage(self):
        graph = build_graph("CREATE TABLE public.t (id int);")

        report = investigate(
            graph, "SELECT 1;"
        )

        self.assertEqual(report.impacts, ())
        self.assertGreaterEqual(report.skipped_operations, 1)

    def test_adapter_requires_graph(self):
        with self.assertRaises(TypeError):
            GraphAdapter(object())


if __name__ == "__main__":
    unittest.main()
