"""Tests for Dependency Graph V2 (structural intelligence).

Covers identity, conservative resolution, typed relationships, column-level
dependencies, graph invariants, traversal, paths, SCC/condensation,
topological ordering, impact analysis, resource limits and determinism.

Expected results in algorithm tests are computed with independent reference
implementations, never with the code under test.
"""

import json
import os
import subprocess
import sys
import time
import unittest
from collections import deque
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit import dependency_graph_v2 as dg

PUB = "public"


def table(name, schema=PUB):
    return dg.ObjectIdentity(kind="table", schema=schema, name=name)


def ev(line=1):
    return dg.Evidence(
        file="f.sql", line=line, column=1, offset=0,
        location_source="lexer_token", statement_kind="X",
    )


def _as_identity(value):

    if isinstance(value, dg.ObjectIdentity):
        return value

    return table(value)


def edge(source, target, relation="foreign_key", category=dg.STRUCTURAL,
         line=1):
    return dg.DependencyEdge(
        source=_as_identity(source), target=_as_identity(target),
        relation=relation,
        evidence=(ev(line),), resolution_status=dg.RESOLVED,
        category=category,
    )


def graph_of(pairs, **kwargs):
    return dg.DependencyGraph([edge(a, b, **kwargs) for a, b in pairs])


def reference_reachable(adjacency, start):
    """Independent BFS used to validate the engine's traversal."""

    seen = {start}
    queue = deque([start])

    while queue:
        node = queue.popleft()
        for target in adjacency.get(node, ()):
            if target not in seen:
                seen.add(target)
                queue.append(target)

    return seen


class IdentityTests(unittest.TestCase):

    def test_identity_distinguishes_schema(self):

        a = table("users", "app")
        b = table("users", "audit")

        self.assertNotEqual(a, b)
        self.assertEqual(a.label(), "app.users")
        self.assertEqual(b.label(), "audit.users")

    def test_quoted_identifier_preserved(self):

        node = dg.ObjectIdentity(kind="table", schema=PUB,
                                 name="Order Items")

        self.assertEqual(node.label(), 'public."Order Items"')

    def test_dotted_name_inside_identifier_is_quoted(self):

        node = dg.ObjectIdentity(kind="table", schema=None, name="a.b")

        self.assertEqual(node.label(), '"a.b"')

    def test_same_name_different_kinds(self):

        t = dg.ObjectIdentity(kind="table", schema=PUB, name="x")
        v = dg.ObjectIdentity(kind="view", schema=PUB, name="x")

        self.assertNotEqual(t, v)
        # ``label`` is reader-friendly; ``qualified_label`` is collision-free.
        self.assertNotEqual(t.qualified_label(), v.qualified_label())

    def test_no_lowercasing(self):

        mixed = dg.ObjectIdentity(kind="table", schema=PUB, name="MixedCase")

        self.assertEqual(mixed.name, "MixedCase")

    def test_canonical_sort_handles_none(self):

        values = [None, "b", "a", ("x", "y")]
        ordered = sorted(values, key=dg.canonical)

        self.assertEqual(ordered[0], None)

    def test_column_identity_is_distinct_from_table(self):

        col = dg.ObjectIdentity(kind="column", schema=PUB, name="orders",
                                subobject="customer_id")

        self.assertNotEqual(col, table("orders"))
        self.assertEqual(col.label(), "public.orders.customer_id")

    def test_unknown_schema_differs_from_explicit(self):

        implicit = dg.ObjectIdentity(kind="table", schema=None, name="orders")
        explicit = dg.ObjectIdentity(kind="table", schema=PUB, name="orders")

        self.assertNotEqual(implicit, explicit)


class ResolutionTests(unittest.TestCase):

    def test_qualified_declared_resolves(self):

        declared = {table("orders")}
        resolver = dg.Resolver(declared)

        resolution = resolver.resolve(
            dg.ObjectReference(name="orders", schema=PUB, kind="table"),
            "table",
        )

        self.assertEqual(resolution.status, dg.RESOLVED)

    def test_qualified_undeclared_is_external(self):

        resolver = dg.Resolver({table("orders")})

        resolution = resolver.resolve(
            dg.ObjectReference(name="missing", schema=PUB, kind="table"),
            "table",
        )

        self.assertEqual(resolution.status, dg.EXTERNAL)

    def test_unqualified_without_search_path_is_ambiguous(self):

        resolver = dg.Resolver({table("orders")})

        resolution = resolver.resolve(
            dg.ObjectReference(name="orders", kind="table"), "table"
        )

        self.assertEqual(resolution.status, dg.AMBIGUOUS)

    def test_unqualified_unknown_name_unresolved(self):

        resolver = dg.Resolver({table("orders")})

        resolution = resolver.resolve(
            dg.ObjectReference(name="nope", kind="table"), "table"
        )

        self.assertEqual(resolution.status, dg.UNRESOLVED)

    def test_known_search_path_resolves(self):

        resolver = dg.Resolver({table("orders")}, search_path=["public"])

        resolution = resolver.resolve(
            dg.ObjectReference(name="orders", kind="table"), "table"
        )

        self.assertEqual(resolution.status, dg.RESOLVED)
        self.assertEqual(resolution.candidates[0], table("orders"))

    def test_search_path_multiple_candidates_ambiguous(self):

        declared = {table("orders", "a"), table("orders", "b")}
        resolver = dg.Resolver(declared, search_path=["a", "b"])

        resolution = resolver.resolve(
            dg.ObjectReference(name="orders", kind="table"), "table"
        )

        self.assertEqual(resolution.status, dg.AMBIGUOUS)


SQL_FK = """
CREATE TABLE public.customers (id bigint PRIMARY KEY, email text);
CREATE TABLE public.orders (
    id bigint PRIMARY KEY,
    customer_id bigint REFERENCES public.customers(id)
);
"""


class RelationshipExtractionTests(unittest.TestCase):

    def collect(self, sql, **kwargs):
        return dg.extract_structured(sql, "f.sql", **kwargs)

    def relations(self, collector):
        return {(e.source.label(), e.target.label(), e.relation)
                for e in collector.edges}

    def test_table_level_and_column_level_fk(self):

        collector = self.collect(SQL_FK)
        found = self.relations(collector)

        self.assertIn(("public.orders", "public.customers", "foreign_key"),
                      found)
        self.assertIn(
            ("public.orders.customer_id", "public.customers.id",
             "foreign_key_column"),
            found,
        )

    def test_fk_column_evidence_preserved(self):

        collector = self.collect(SQL_FK)

        column_edges = [
            e for e in collector.edges
            if e.relation == "foreign_key_column"
        ]

        self.assertEqual(len(column_edges), 1)
        edge_obj = column_edges[0]

        self.assertEqual(edge_obj.source_column, None)
        self.assertEqual(edge_obj.target_column, "id")

    def test_no_invented_target_column_when_absent(self):

        collector = self.collect(
            "CREATE TABLE public.a (id int);"
            "CREATE TABLE public.b (x int REFERENCES public.a);"
        )

        column_edges = [
            e for e in collector.edges
            if e.relation == "foreign_key_column"
        ]

        # The FK names no target column, so the target is the table, and no
        # target_column is fabricated.
        self.assertEqual(len(column_edges), 1)
        self.assertIsNone(column_edges[0].target_column)

    def test_composite_fk_positional_mapping(self):

        collector = self.collect(
            "CREATE TABLE public.p (a int, b int, PRIMARY KEY (a, b));"
            "CREATE TABLE public.c (x int, y int,"
            " FOREIGN KEY (x, y) REFERENCES public.p(a, b));"
        )

        pairs = sorted(
            (e.source.subobject, e.target.subobject)
            for e in collector.edges
            if e.relation == "foreign_key_column"
        )

        self.assertEqual(pairs, [("x", "a"), ("y", "b")])

    def test_self_referencing_fk(self):

        collector = self.collect(
            "CREATE TABLE public.t (id int PRIMARY KEY,"
            " parent int REFERENCES public.t(id));"
        )

        self.assertTrue(any(
            e.source.label() == "public.t" and e.target.label() == "public.t"
            and e.relation == "foreign_key"
            for e in collector.edges
        ))

    def test_two_fks_between_same_tables_are_distinct_edges(self):

        collector = self.collect(
            "CREATE TABLE public.a (id int PRIMARY KEY);"
            "CREATE TABLE public.b (x int REFERENCES public.a(id),"
            " y int REFERENCES public.a(id));"
        )

        fk = [
            e for e in collector.edges
            if e.relation == "foreign_key_column"
        ]

        self.assertEqual(len(fk), 2)
        self.assertEqual(
            {e.source.subobject for e in fk}, {"x", "y"}
        )

    def test_alter_table_add_constraint_fk(self):

        collector = self.collect(
            "CREATE TABLE public.a (id int PRIMARY KEY);"
            "CREATE TABLE public.b (x int);"
            "ALTER TABLE public.b ADD CONSTRAINT fk"
            " FOREIGN KEY (x) REFERENCES public.a(id);"
        )

        self.assertIn(
            ("public.b", "public.a", "foreign_key"),
            self.relations(collector),
        )

    def test_index_columns_and_expression(self):

        collector = self.collect(
            "CREATE TABLE public.t (a int, b int);"
            "CREATE INDEX i1 ON public.t (a, b);"
            "CREATE INDEX i2 ON public.t (lower(a));"
        )

        columns = {
            (e.source.name, e.target.subobject) for e in collector.edges
            if e.relation == "index_column"
        }

        self.assertIn(("i1", "a"), columns)
        self.assertIn(("i1", "b"), columns)
        self.assertTrue(any(
            e.relation == "index_expression_reference"
            and e.source.name == "i2"
            for e in collector.edges
        ))

    def test_view_references(self):

        collector = self.collect(
            "CREATE TABLE public.t (id int);"
            "CREATE VIEW public.v AS SELECT id FROM public.t;"
        )

        self.assertIn(
            ("public.v", "public.t", "view_references"),
            self.relations(collector),
        )

    def test_materialized_view_references(self):

        collector = self.collect(
            "CREATE TABLE public.t (id int);"
            "CREATE MATERIALIZED VIEW public.mv AS SELECT id FROM public.t;"
        )

        self.assertIn(
            ("public.mv", "public.t", "materialized_view_references"),
            self.relations(collector),
        )

    def test_trigger_relations(self):

        collector = self.collect(
            "CREATE TABLE public.t (id int);"
            "CREATE FUNCTION public.f() RETURNS trigger LANGUAGE plpgsql"
            " AS $$ BEGIN RETURN NEW; END $$;"
            "CREATE TRIGGER tr AFTER INSERT ON public.t"
            " FOR EACH ROW EXECUTE FUNCTION public.f();"
        )

        found = self.relations(collector)

        self.assertTrue(any(r[2] == "trigger_on" for r in found))
        self.assertTrue(any(r[2] == "trigger_calls" for r in found))

    def test_rls_is_state_not_structural_self_loop(self):

        collector = self.collect(
            "CREATE TABLE public.t (id int);"
            "ALTER TABLE public.t ENABLE ROW LEVEL SECURITY;"
        )

        rls = [e for e in collector.edges if e.relation == "rls_enabled"]

        self.assertEqual(len(rls), 1)
        self.assertEqual(rls[0].category, dg.STATE)

        graph = dg.DependencyGraph(collector.edges)
        scc = dg.strongly_connected_components(graph)

        self.assertEqual(scc["circular"], [])

    def test_sequence_owned_by(self):

        collector = self.collect(
            "CREATE TABLE public.t (id int);"
            "CREATE SEQUENCE public.s OWNED BY public.t.id;"
        )

        self.assertIn(
            ("public.s", "public.t", "sequence_owned_by"),
            self.relations(collector),
        )

    def test_partition_and_inheritance(self):

        collector = self.collect(
            "CREATE TABLE public.p (id int) PARTITION BY RANGE (id);"
            "CREATE TABLE public.p1 PARTITION OF public.p"
            " FOR VALUES FROM (0) TO (10);"
            "CREATE TABLE public.child () INHERITS (public.p);"
        )

        found = self.relations(collector)

        # A partition is modelled both as an inheritance edge (the AST nests
        # it under INHERITS) and as a partition_of edge; both are recorded.
        self.assertGreaterEqual(
            sum(1 for r in found if r[2] == "inherits_from"), 2
        )
        self.assertEqual(
            sum(1 for r in found if r[2] == "partition_of"), 1
        )

    def test_policy_expression_reference(self):

        collector = self.collect(
            "CREATE TABLE public.t (id int, owner int);"
            "CREATE POLICY p ON public.t USING (owner = id);"
        )

        self.assertTrue(any(
            e.relation == "policy_expression_reference"
            for e in collector.edges
        ))


class HistoricalTests(unittest.TestCase):

    def test_create_then_drop_is_recorded(self):

        collector = dg.extract_structured(
            "CREATE TABLE public.t (id int);"
            "DROP TABLE public.t;", "f.sql"
        )

        identity = table("t")

        self.assertTrue(collector.registry.is_declared(identity))
        self.assertTrue(collector.registry.was_dropped(identity))

    def test_drop_then_recreate(self):

        collector = dg.extract_structured(
            "CREATE TABLE public.t (id int);"
            "DROP TABLE public.t;"
            "CREATE TABLE public.t (id bigint);", "f.sql"
        )

        operations = [
            event["operation"]
            for event in collector.registry.events
            if event["identity"]["name"] == "t"
        ]

        self.assertEqual(operations, ["create", "drop", "create"])

    def test_historical_never_asserts_live_state(self):

        collector = dg.extract_structured(
            "CREATE TABLE public.t (id int);", "f.sql"
        )

        # Registry exposes declarations, not an affirmed catalog.
        self.assertTrue(hasattr(collector.registry, "declared"))
        self.assertFalse(hasattr(collector.registry, "exists"))


class GraphCoreTests(unittest.TestCase):

    def test_forward_reverse_correspondence(self):

        g = graph_of([("a", "b"), ("b", "c")])

        self.assertEqual(
            list(g.forward[table("a")]), [table("b")]
        )
        self.assertEqual(
            list(g.reverse[table("b")]), [table("a")]
        )
        self.assertEqual(g.check_invariants(), [])

    def test_parallel_edges_preserved(self):

        g = dg.DependencyGraph([
            edge(table("a"), table("b"), line=1),
            edge(table("a"), table("b"), line=2),
        ])

        ids = g.forward[table("a")][table("b")]

        self.assertEqual(len(ids), 2)
        edge_lines = [g.edges[i].evidence[0].line for i in ids]
        self.assertEqual(edge_lines, [1, 2])

    def test_isolated_node_accessible(self):

        # A state-only self edge keeps the node without creating structure.
        g2 = dg.DependencyGraph([
            edge(table("a"), table("b")),
            edge(table("z"), table("z"), relation="ownership",
                 category=dg.STATE),
        ])

        self.assertIn(table("z"), g2.nodes)

    def test_empty_graph(self):

        g = dg.DependencyGraph([])

        self.assertEqual(len(g), 0)
        self.assertEqual(g.sorted_nodes(), [])
        self.assertEqual(
            dg.strongly_connected_components(g)["components"], []
        )


class TraversalTests(unittest.TestCase):

    def test_direct_and_transitive(self):

        g = graph_of([("a", "b"), ("b", "c"), ("c", "d")])

        walk = dg.bounded_walk(g, table("a"))

        reached = {node.name: depth for node, depth in walk["results"]}

        self.assertEqual(reached, {"b": 1, "c": 2, "d": 3})

    def test_reverse_direction(self):

        g = graph_of([("a", "b"), ("b", "c")])

        walk = dg.bounded_walk(g, table("c"), direction="reverse")
        reached = {node.name for node, _ in walk["results"]}

        self.assertEqual(reached, {"b", "a"})

    def test_unknown_root(self):

        g = graph_of([("a", "b")])

        walk = dg.bounded_walk(g, table("zzz"))

        self.assertEqual(walk["status"], "unknown_root")

    def test_depth_limit(self):

        g = graph_of([("a", "b"), ("b", "c"), ("c", "d")])

        walk = dg.bounded_walk(g, table("a"), max_depth=1)
        reached = {node.name for node, _ in walk["results"]}

        self.assertEqual(reached, {"b"})
        self.assertIn("depth_limit", walk["reasons"])

    def test_zero_depth(self):

        g = graph_of([("a", "b")])

        walk = dg.bounded_walk(g, table("a"), max_depth=0)

        self.assertEqual(walk["results"], [])
        self.assertTrue(walk["truncated"])

    def test_node_limit(self):

        g = graph_of([(f"n{i}", f"n{i + 1}") for i in range(50)])

        walk = dg.bounded_walk(g, table("n0"), max_nodes=3)

        self.assertTrue(walk["truncated"])
        self.assertIn("node_limit", walk["reasons"])

    def test_edge_limit(self):

        g = graph_of([(f"n{i}", f"n{i + 1}") for i in range(50)])

        walk = dg.bounded_walk(g, table("n0"), max_edges=2)

        self.assertTrue(walk["truncated"])
        self.assertIn("edge_limit", walk["reasons"])

    def test_invalid_limits_raise(self):

        g = graph_of([("a", "b")])

        with self.assertRaises(ValueError):
            dg.bounded_walk(g, table("a"), max_depth=-1)

        with self.assertRaises(ValueError):
            dg.bounded_walk(g, table("a"), max_nodes=0)

    def test_matches_reference_reachable_set(self):

        pairs = [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d"), ("d", "e")]
        g = graph_of(pairs)

        adjacency = {}
        for source, target in pairs:
            adjacency.setdefault(source, []).append(target)

        expected = reference_reachable(adjacency, "a") - {"a"}
        walk = dg.bounded_walk(g, table("a"))
        actual = {node.name for node, _ in walk["results"]}

        self.assertEqual(actual, expected)

    def test_relation_filter(self):

        g = dg.DependencyGraph([
            edge(table("a"), table("b"), relation="foreign_key"),
            edge(table("a"), table("c"), relation="index_on"),
        ])

        walk = dg.bounded_walk(
            g, table("a"), relation_filter={"index_on"}
        )

        self.assertEqual([node.name for node, _ in walk["results"]], ["c"])


class PathTests(unittest.TestCase):

    def test_minimal_path(self):

        g = graph_of([("a", "b"), ("b", "c"), ("c", "d")])

        result = dg.shortest_path(g, table("a"), table("d"))

        self.assertEqual(result["status"], "found")
        self.assertEqual([n.name for n in result["path"]],
                         ["a", "b", "c", "d"])

    def test_same_node(self):

        g = graph_of([("a", "b")])

        self.assertEqual(
            dg.shortest_path(g, table("a"), table("a"))["status"],
            "same_node",
        )

    def test_no_path(self):

        g = graph_of([("a", "b")])

        self.assertEqual(
            dg.shortest_path(g, table("b"), table("a"))["status"],
            "no_path",
        )

    def test_unknown_target(self):

        g = graph_of([("a", "b")])

        self.assertEqual(
            dg.shortest_path(g, table("a"), table("zzz"))["status"],
            "unknown_target",
        )

    def test_path_length_matches_reference_bfs(self):

        pairs = [("a", "b"), ("b", "c"), ("a", "c"), ("c", "d")]
        g = graph_of(pairs)

        # Reference: BFS distance.
        adjacency = {}
        for s, t in pairs:
            adjacency.setdefault(s, []).append(t)

        distances = {"a": 0}
        queue = deque(["a"])
        while queue:
            node = queue.popleft()
            for target in adjacency.get(node, ()):
                if target not in distances:
                    distances[target] = distances[node] + 1
                    queue.append(target)

        result = dg.shortest_path(g, table("a"), table("d"))
        self.assertEqual(len(result["path"]) - 1, distances["d"])


class SCCAndCondensationTests(unittest.TestCase):

    def test_two_node_cycle(self):

        g = graph_of([("a", "b"), ("b", "a")])
        scc = dg.strongly_connected_components(g)

        self.assertEqual(len(scc["circular"]), 1)
        self.assertEqual(len(scc["components"]), 1)

    def test_three_node_cycle(self):

        g = graph_of([("a", "b"), ("b", "c"), ("c", "a")])
        scc = dg.strongly_connected_components(g)

        self.assertEqual(len(scc["circular"]), 1)
        self.assertEqual(len(scc["circular"][0]), 3)

    def test_acyclic_graph_has_no_circular(self):

        g = graph_of([("a", "b"), ("b", "c")])
        scc = dg.strongly_connected_components(g)

        self.assertEqual(scc["circular"], [])

    def test_single_node_selfloop_is_circular(self):

        g = graph_of([("a", "a")])
        scc = dg.strongly_connected_components(g)

        self.assertEqual(len(scc["circular"]), 1)
        self.assertEqual(len(scc["circular"][0]), 1)

    def test_rls_state_not_circular(self):

        g = dg.DependencyGraph([
            edge(table("a"), table("a"), relation="rls_enabled",
                 category=dg.STATE),
        ])
        scc = dg.strongly_connected_components(g)

        self.assertEqual(scc["circular"], [])

    def test_condensation_is_dag(self):

        g = graph_of([("a", "b"), ("b", "a"), ("b", "c"), ("c", "d")])
        condensed = dg.condensation(g)

        self.assertTrue(condensed["acyclic"])

    def test_condensation_mapping_complete(self):

        g = graph_of([("a", "b"), ("b", "a"), ("c", "d")])
        condensed = dg.condensation(g)

        mapping = condensed["mapping"]

        self.assertEqual(set(mapping), {
            "public.a", "public.b", "public.c", "public.d"
        })

    def test_isolated_component_preserved(self):

        g = dg.DependencyGraph([
            edge(table("a"), table("b")),
            edge(table("z"), table("z"), relation="ownership",
                 category=dg.STATE),
        ])
        scc = dg.strongly_connected_components(g)

        members = {m.name for group in scc["components"] for m in group}
        self.assertIn("z", members)


class TopologyTests(unittest.TestCase):

    def test_dependency_comes_first(self):

        g = graph_of([("a", "b"), ("b", "c")])
        result = dg.topological_order(g)

        self.assertEqual(result["status"], "ordered")
        self.assertEqual(result["objects"],
                         ["public.c", "public.b", "public.a"])

    def test_cycle_is_not_ordered_flat_but_condensed(self):

        g = graph_of([("a", "b"), ("b", "a")])
        result = dg.topological_order(g)

        self.assertEqual(result["status"], "ordered")
        self.assertEqual(len(result["components"]), 1)

    def test_parallel_edges_do_not_break_indegree(self):

        g = dg.DependencyGraph([
            edge(table("a"), table("b"), line=1),
            edge(table("a"), table("b"), line=2),
            edge(table("b"), table("c")),
        ])

        result = dg.topological_order(g)

        self.assertEqual(result["status"], "ordered")
        self.assertEqual(result["objects"],
                         ["public.c", "public.b", "public.a"])

    def test_deterministic_order(self):

        pairs = [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d")]
        first = dg.topological_order(graph_of(pairs))["objects"]
        second = dg.topological_order(graph_of(list(reversed(pairs))))[
            "objects"
        ]
        self.assertEqual(first, second)


class ImpactTests(unittest.TestCase):

    def test_direct_and_indirect(self):

        g = graph_of([
            ("payments", "orders"), ("orders", "customers"),
        ])

        impact = dg.impact_analysis(g, table("customers"))

        self.assertEqual(impact["status"], "complete")
        self.assertIn("public.orders", impact["direct_dependents"])
        self.assertIn("public.payments", impact["indirect_dependents"])

    def test_paths_have_explanatory_nodes(self):

        g = graph_of([("payments", "orders"), ("orders", "customers")])

        impact = dg.impact_analysis(g, table("customers"))
        payments_path = [p for p in impact["paths"]
                         if p["nodes"][0] == "public.payments"]

        self.assertTrue(payments_path)
        self.assertEqual(payments_path[0]["nodes"],
                         ["public.payments", "public.orders",
                          "public.customers"])

    def test_unknown_target(self):

        g = graph_of([("a", "b")])

        self.assertEqual(
            dg.impact_analysis(g, table("zzz"))["status"], "unknown_target"
        )

    def test_declares_scope_and_no_execution(self):

        g = graph_of([("a", "b")])
        impact = dg.impact_analysis(g, table("b"))

        self.assertFalse(impact.get("sql_executed", False))


class LimitAndDeterminismTests(unittest.TestCase):

    def test_hash_seed_independence(self):

        script = (
            "import json,sys;"
            f"sys.path.insert(0, r'{SRC}');"
            "from sql_toolkit import dependency_graph_v2 as dg;"
            "g=dg.DependencyGraph(["
            "dg.DependencyEdge(dg.ObjectIdentity('table',schema='public',"
            "name='b'),dg.ObjectIdentity('table',schema='public',name='a'),"
            "'foreign_key',"
            "(dg.Evidence('f',1,1,0,'lexer_token','X'),),dg.RESOLVED)]);"
            "print(json.dumps(dg.topological_order(g)['objects']))"
        )

        outputs = set()

        for seed in ("0", "1", "12345"):

            env = dict(os.environ, PYTHONHASHSEED=seed)
            result = subprocess.run(
                [sys.executable, "-c", script],
                capture_output=True, text=True, env=env, check=False,
            )
            outputs.add(result.stdout.strip())

        self.assertEqual(len(outputs), 1)
        self.assertIn("public.a", outputs.pop())

    def test_json_serializable(self):

        g = graph_of([("a", "b")])

        payload = [e.as_dict() for e in g.edges]

        json.dumps(payload)


class ScaleTests(unittest.TestCase):

    def test_ten_thousand_node_chain_no_recursion_error(self):

        size = 10000

        edges = [
            edge(table(f"n{i}"), table(f"n{i + 1}"))
            for i in range(size)
        ]

        graph = dg.DependencyGraph(edges)

        scc = dg.strongly_connected_components(graph)
        self.assertEqual(len(scc["components"]), size + 1)

        walk = dg.bounded_walk(
            graph, table("n0"), max_depth=20000, max_nodes=20000,
            max_edges=20000,
        )
        self.assertEqual(len(walk["results"]), size)

        order = dg.topological_order(graph)
        self.assertEqual(order["status"], "ordered")

    def test_branching_graph_bounded(self):

        size = 1000
        edges = []

        for i in range(size):
            edges.append(edge(table(f"n{i}"), table(f"n{i + 1}")))
            if i % 10 == 0:
                edges.append(edge(table(f"n{i}"), table("hub")))

        graph = dg.DependencyGraph(edges)

        start = time.perf_counter()
        scc = dg.strongly_connected_components(graph)
        elapsed = time.perf_counter() - start

        self.assertEqual(len(scc["components"]), size + 2)
        self.assertLess(elapsed, 10.0)
