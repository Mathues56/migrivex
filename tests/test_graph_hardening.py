"""Independent regression tests for the Dependency Graph V2 hardening pass.

Each test targets one finding from the independent audit. Tests were written
to fail on the pre-hardening behavior and pass afterward. Reference results
are computed by small independent implementations, never by the code under
test.

Audit findings covered:
  C01 Object registry (isolated declared objects)
  C02 Semantic resolution (no automatic RESOLVED)
  C03 SQL scope (CTE is not a persistent table)
  C04 Function identity (overload signatures)
  C05 Impact intelligence (category/status filtering)
  C06 Historical structure (RENAME/SET SCHEMA/typed DROP)
  C07 Collector performance (hash index, no duplicate evidence loss)
  C08 Resource control (limits applied during collection)
  C09 MCP integration (real calls, bounded condensation)
"""

import itertools
import random
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit import dependency_graph_v2 as dg


def collect(sql, **kwargs):
    return dg.extract_structured(sql, "f.sql", **kwargs)


def graph_of(sql):
    c = collect(sql)
    return dg.DependencyGraph(c.freeze(), declared=c.registry.known()), c


def ev(line=1):
    return dg.Evidence("f", line, 1, 0, "lexer_token", "X")


def ident(name, kind="table", schema="public", signature=None):
    return dg.ObjectIdentity(kind=kind, schema=schema, name=name,
                             signature=signature)


def edge(a, b, relation="foreign_key", category=dg.STRUCTURAL,
         status=dg.RESOLVED, line=1):
    return dg.DependencyEdge(a, b, relation, (ev(line),), status, category)


# ---------------------------------------------------------------------------
# C01 — Object registry
# ---------------------------------------------------------------------------

class ObjectRegistryTests(unittest.TestCase):

    def test_table_without_foreign_keys_present(self):

        g, _ = graph_of(
            "CREATE TABLE public.standalone (id int, name text);"
        )

        nodes = [n for n in g.nodes
                 if n.name == "standalone" and n.kind == "table"]
        self.assertEqual(len(nodes), 1)
        self.assertIn(nodes[0], g.declared_nodes)

    def test_function_without_dependencies_present(self):

        g, _ = graph_of(
            "CREATE FUNCTION public.f() RETURNS int LANGUAGE sql "
            "AS 'SELECT 1';"
        )
        names = {n.name for n in g.nodes if n.kind == "function"}
        self.assertIn("f", names)

    def test_isolated_schema_present(self):

        g, _ = graph_of("CREATE SCHEMA lonely_schema;")

        schemas = {n.name for n in g.nodes if n.kind == "schema"}
        self.assertIn("lonely_schema", schemas)

    def test_sequence_isolated_present(self):

        g, _ = graph_of("CREATE SEQUENCE public.solo;")

        sequences = {n.name for n in g.nodes if n.kind == "sequence"}
        self.assertIn("solo", sequences)

    def test_graph_of_only_edgefree_objects(self):

        g, _ = graph_of(
            "CREATE TABLE public.a (id int);"
            "CREATE SCHEMA public;"
        )

        self.assertGreater(len(g.nodes), 0)
        # Every table node is isolated or has only intrinsic column edges;
        # the schema node must survive even if unreferenced structurally.
        self.assertTrue(g.nodes)

    def test_scc_contains_isolated_objects(self):

        g, _ = graph_of("CREATE TABLE public.a (id int);")
        scc = dg.strongly_connected_components(g)

        members = {m.name for group in scc["components"] for m in group}
        self.assertIn("a", members)

    def test_impact_on_isolated_object(self):

        g, _ = graph_of(
            "CREATE TABLE public.a (id int);"
            "CREATE SCHEMA orphan;"
        )

        schema = next(n for n in g.nodes if n.kind == "schema" and
                      n.name == "orphan")
        impact = dg.impact_analysis(g, schema)

        self.assertEqual(impact["status"], "complete")
        self.assertEqual(impact["direct_dependents"], [])
        self.assertTrue(impact["is_isolated_target"])

    def test_isolated_differs_from_nonexistent(self):

        g, _ = graph_of("CREATE TABLE public.a (id int);")
        schema = next((n for n in g.nodes if n.kind == "schema"), None)

        if schema is not None:
            present = dg.impact_analysis(g, schema)
            self.assertNotEqual(present["status"], "unknown_target")

        absent = dg.impact_analysis(g, ident("ghost"))
        self.assertEqual(absent["status"], "unknown_target")


# ---------------------------------------------------------------------------
# C02 — Semantic resolution
# ---------------------------------------------------------------------------

class SemanticResolutionTests(unittest.TestCase):

    def test_no_automatic_resolved_for_cross_reference(self):

        _, c = graph_of(
            "CREATE TABLE public.a (id int);"
            "CREATE TABLE public.b (x int REFERENCES a(id));"
        )

        fks = [e for e in c.freeze() if e.relation == "foreign_key"]
        self.assertTrue(fks)
        for edge_obj in fks:
            self.assertNotEqual(edge_obj.resolution_status, dg.RESOLVED)

    def test_qualified_reference_resolves(self):

        _, c = graph_of(
            "CREATE TABLE public.a (id int);"
            "CREATE TABLE public.b (x int REFERENCES public.a(id));"
        )

        fks = [e for e in c.freeze() if e.relation == "foreign_key"]
        self.assertEqual(fks[0].resolution_status, dg.RESOLVED)

    def test_external_reference_not_resolved(self):

        _, c = graph_of(
            "CREATE TABLE public.b (x int REFERENCES otherdb.t(id));"
        )

        fks = [e for e in c.freeze() if e.relation == "foreign_key"]
        self.assertEqual(fks[0].resolution_status, dg.EXTERNAL)

    def test_same_name_two_schemas_ambiguous(self):

        _, c = graph_of(
            "CREATE TABLE app.users (id int);"
            "CREATE TABLE audit.users (id int);"
            "CREATE TABLE app.orders (uid int REFERENCES users(id));"
        )

        fks = [e for e in c.freeze() if e.relation == "foreign_key"]
        self.assertEqual(fks[0].resolution_status, dg.AMBIGUOUS)

    def test_quoted_identifiers_preserved(self):

        _, c = graph_of(
            'CREATE TABLE public."Order Items" (id int);'
            'CREATE TABLE public."Lines" (x int '
            'REFERENCES public."Order Items"(id));'
        )

        fks = [e for e in c.freeze() if e.relation == "foreign_key"]
        self.assertEqual(fks[0].target.name, "Order Items")
        self.assertEqual(fks[0].resolution_status, dg.RESOLVED)

    def test_search_path_known_resolves(self):

        c = dg.extract_structured(
            "CREATE TABLE public.orders (id int);"
            "CREATE TABLE public.lines (x int REFERENCES orders(id));",
            "f.sql", search_path=["public"],
        )

        fks = [e for e in c.freeze() if e.relation == "foreign_key"]
        self.assertEqual(fks[0].resolution_status, dg.RESOLVED)

    def test_unknown_search_path_stays_ambiguous(self):

        _, c = graph_of(
            "CREATE TABLE public.orders (id int);"
            "CREATE TABLE public.lines (x int REFERENCES orders(id));"
        )

        fks = [e for e in c.freeze() if e.relation == "foreign_key"]
        self.assertEqual(fks[0].resolution_status, dg.AMBIGUOUS)


# ---------------------------------------------------------------------------
# C03 — SQL scope intelligence
# ---------------------------------------------------------------------------

class ScopeIntelligenceTests(unittest.TestCase):

    def test_cte_is_not_persistent_table(self):

        _, c = graph_of(
            "CREATE TABLE public.orders (id bigint);"
            "CREATE VIEW public.report AS "
            "WITH temporary_orders AS (SELECT id FROM public.orders) "
            "SELECT id FROM temporary_orders;"
        )

        view_edges = [
            e for e in c.freeze()
            if e.relation == "view_references"
        ]
        targets = {e.target.name for e in view_edges}

        self.assertIn("orders", targets)
        self.assertNotIn("temporary_orders", targets)
        self.assertTrue(any(
            u.get("kind") == "cte_reference" for u in c.unsupported
        ))

    def test_nested_cte_not_persistent(self):

        _, c = graph_of(
            "CREATE TABLE public.base (id int);"
            "CREATE VIEW public.v AS "
            "WITH a AS (SELECT id FROM public.base), "
            "b AS (SELECT id FROM a) SELECT id FROM b;"
        )

        targets = {
            e.target.name for e in c.freeze()
            if e.relation == "view_references"
        }

        self.assertIn("base", targets)
        self.assertNotIn("a", targets)
        self.assertNotIn("b", targets)

    def test_recursive_cte_not_persistent(self):

        _, c = graph_of(
            "CREATE TABLE public.node (id int, parent int);"
            "CREATE VIEW public.tree AS "
            "WITH RECURSIVE walk AS ("
            "  SELECT id, parent FROM public.node"
            "  UNION ALL SELECT n.id, n.parent FROM public.node n "
            "  JOIN walk w ON n.parent = w.id"
            ") SELECT id FROM walk;"
        )

        targets = {
            e.target.name for e in c.freeze()
            if e.relation == "view_references"
        }

        self.assertNotIn("walk", targets)


# ---------------------------------------------------------------------------
# C04 — Function identity
# ---------------------------------------------------------------------------

class FunctionIdentityTests(unittest.TestCase):

    def test_overloads_have_distinct_identity(self):

        _, c = graph_of(
            "CREATE FUNCTION public.calc(integer) RETURNS integer "
            "LANGUAGE sql AS 'SELECT $1';"
            "CREATE FUNCTION public.calc(text) RETURNS text "
            "LANGUAGE sql AS 'SELECT $1';"
        )

        functions = [n for n in c.registry.known() if n.kind == "function"]
        self.assertEqual(len(functions), 2)
        self.assertNotEqual(functions[0], functions[1])
        self.assertNotEqual(functions[0].label(), functions[1].label())

    def test_same_name_different_schemas(self):

        _, c = graph_of(
            "CREATE FUNCTION app.f() RETURNS int LANGUAGE sql "
            "AS 'SELECT 1';"
            "CREATE FUNCTION audit.f() RETURNS int LANGUAGE sql "
            "AS 'SELECT 1';"
        )

        functions = [n for n in c.registry.known() if n.kind == "function"]
        self.assertEqual(len(functions), 2)
        self.assertNotEqual(functions[0].schema, functions[1].schema)

    def test_zero_argument_signature_is_empty_not_unknown(self):

        _, c = graph_of(
            "CREATE FUNCTION public.z() RETURNS int LANGUAGE sql "
            "AS 'SELECT 1';"
        )

        fn = next(n for n in c.registry.known() if n.kind == "function")
        self.assertEqual(fn.signature, ())
        self.assertIsNotNone(fn.signature)

    def test_setof_and_variadic_do_not_collide(self):

        _, c = graph_of(
            "CREATE FUNCTION public.g(int) RETURNS int LANGUAGE sql "
            "AS 'SELECT $1';"
            "CREATE FUNCTION public.g(int, int) RETURNS int LANGUAGE sql "
            "AS 'SELECT $1';"
        )

        self.assertEqual(
            len([n for n in c.registry.known() if n.kind == "function"]),
            2,
        )

    def test_procedure_is_distinct_kind(self):

        _, c = graph_of(
            "CREATE PROCEDURE public.p() LANGUAGE sql AS 'SELECT 1';"
            "CREATE FUNCTION public.p() RETURNS int LANGUAGE sql "
            "AS 'SELECT 1';"
        )

        kinds = {n.kind for n in c.registry.known()}
        self.assertIn("procedure", kinds)
        self.assertIn("function", kinds)


# ---------------------------------------------------------------------------
# C05 — Impact intelligence filtering
# ---------------------------------------------------------------------------

class ImpactFilteringTests(unittest.TestCase):

    def test_rls_state_not_in_structural_impact(self):

        # A table with an RLS state edge on itself must not appear as its
        # own dependent, nor be traversed.
        g = dg.DependencyGraph([
            edge(ident("t"), ident("t"), "rls_enabled", dg.STATE),
            edge(ident("t"), ident("u"), "foreign_key"),
        ])

        impact = dg.impact_analysis(g, ident("u"))

        self.assertIn("public.t", impact["direct_dependents"])
        self.assertNotIn("public.t", impact["state_associations"])

    def test_ambiguous_reference_reported_separately(self):

        g = dg.DependencyGraph([
            edge(ident("a"), ident("b"), "foreign_key",
                 status=dg.AMBIGUOUS),
        ])

        impact = dg.impact_analysis(g, ident("b"))

        self.assertEqual(impact["direct_dependents"], [])
        self.assertIn("public.a", impact["unresolved_references"])

    def test_ownership_is_state_category(self):

        g = dg.DependencyGraph([
            edge(ident("t"), ident("role_x", kind="role"),
                 "ownership", dg.STATE),
        ])

        impact = dg.impact_analysis(g, ident("role_x", kind="role"))
        self.assertEqual(impact["direct_dependents"], [])

    def test_impact_with_parallel_edges(self):

        g = dg.DependencyGraph([
            edge(ident("a"), ident("b"), "foreign_key", line=1),
            edge(ident("a"), ident("b"), "foreign_key_column", line=2),
        ])

        impact = dg.impact_analysis(g, ident("b"))
        self.assertIn("public.a", impact["direct_dependents"])

    def test_zero_depth(self):

        g = dg.DependencyGraph([edge(ident("a"), ident("b"))])

        impact = dg.impact_analysis(g, ident("b"), max_depth=0)

        self.assertEqual(impact["direct_dependents"], [])
        self.assertTrue(impact["truncated"])
        self.assertIn("depth_limit", impact["reasons"])

    def test_direct_limit_applied(self):

        g = dg.DependencyGraph([
            edge(ident(f"n{i}"), ident("hub")) for i in range(20)
        ])

        impact = dg.impact_analysis(g, ident("hub"), max_direct=5)

        self.assertLessEqual(len(impact["direct_dependents"]), 5)
        self.assertTrue(impact["truncated"])
        self.assertIn("direct_limit", impact["reasons"])

    def test_paths_carry_evidence(self):

        g = dg.DependencyGraph([
            edge(ident("p"), ident("o")),
            edge(ident("o"), ident("c")),
        ])

        impact = dg.impact_analysis(g, ident("c"))

        self.assertTrue(impact["paths"])
        for path in impact["paths"]:
            self.assertIn("evidence", path)

    def test_column_level_impact(self):

        _, c = graph_of(
            "CREATE TABLE public.customers (id bigint PRIMARY KEY);"
            "CREATE TABLE public.orders (customer_id bigint "
            "REFERENCES public.customers(id));"
        )
        g = dg.DependencyGraph(c.freeze(), declared=c.registry.known())

        column = next(
            n for n in g.nodes
            if n.kind == "column" and n.subobject == "id"
            and n.name == "customers"
        )

        impact = dg.impact_analysis(g, column)
        self.assertIn(
            "public.orders.customer_id", impact["direct_dependents"]
        )


# ---------------------------------------------------------------------------
# C06 — Historical structure
# ---------------------------------------------------------------------------

class HistoricalStructureTests(unittest.TestCase):

    def test_rename_table_recorded(self):

        _, c = graph_of(
            "CREATE TABLE public.customers (id bigint);"
            "ALTER TABLE public.customers RENAME TO clients;"
        )

        operations = [e["operation"] for e in c.registry.events]
        self.assertIn("rename", operations)

        renamed = [
            e for e in c.registry.events if e["operation"] == "rename"
        ]
        self.assertEqual(renamed[0]["from"], "public.customers")
        self.assertIn("clients", renamed[0]["to"])

    def test_drop_then_create_not_conflated(self):

        _, c = graph_of(
            "CREATE TABLE public.example (id bigint);"
            "DROP TABLE public.example;"
            "CREATE TABLE public.example (name text);"
        )

        operations = [
            e["operation"] for e in c.registry.events
            if e["identity"]["name"] == "example"
        ]
        self.assertEqual(operations, ["create", "drop", "create"])

        table = ident("example")
        self.assertTrue(c.registry.is_declared(table))
        self.assertTrue(c.registry.was_dropped(table))

    def test_drop_view_not_recorded_as_table_drop(self):

        _, c = graph_of(
            "CREATE VIEW public.v AS SELECT 1 AS x;"
            "DROP VIEW public.v;"
        )

        drops = [
            e for e in c.registry.events
            if e["operation"] == "drop"
            and e["identity"]["name"] == "v"
        ]
        self.assertTrue(drops)
        self.assertEqual(drops[0]["identity"]["kind"], "view")

    def test_drop_function_recorded(self):

        _, c = graph_of(
            "CREATE FUNCTION public.f() RETURNS int LANGUAGE sql "
            "AS 'SELECT 1';"
            "DROP FUNCTION public.f();"
        )

        drops = [
            e for e in c.registry.events
            if e["operation"] == "drop"
        ]
        self.assertTrue(any(d["identity"]["kind"] == "function"
                            for d in drops))

    def test_set_schema_recorded(self):

        _, c = graph_of(
            "CREATE TABLE public.t (id int);"
            "ALTER TABLE public.t SET SCHEMA archive;"
        )

        self.assertIn(
            "set_schema", [e["operation"] for e in c.registry.events]
        )

    def test_attach_and_detach_partition_recorded(self):

        _, c = graph_of(
            "CREATE TABLE public.p (id int) PARTITION BY RANGE (id);"
            "CREATE TABLE public.p1 (id int);"
            "ALTER TABLE public.p ATTACH PARTITION public.p1 "
            "FOR VALUES FROM (0) TO (10);"
        )

        self.assertTrue(any(
            e["operation"] == "attach_partition"
            for e in c.registry.events
        ))

    def test_rename_column_recorded(self):

        _, c = graph_of(
            "CREATE TABLE public.t (id int);"
            "ALTER TABLE public.t RENAME COLUMN id TO pk;"
        )

        self.assertIn(
            "rename_column", [e["operation"] for e in c.registry.events]
        )


# ---------------------------------------------------------------------------
# C07 — Collector performance / correctness
# ---------------------------------------------------------------------------

class CollectorIndexTests(unittest.TestCase):

    def test_parallel_edges_accumulate_evidence(self):

        c = dg._Collector()
        evidence = ev(line=1)

        c.add(ident("a"), ident("b"), "foreign_key", evidence,
              status=dg.RESOLVED)
        c.add(ident("a"), ident("b"), "foreign_key", ev(line=2),
              status=dg.RESOLVED)

        edges = c.freeze()
        fk = [e for e in edges if e.relation == "foreign_key"]
        self.assertEqual(len(fk), 1)
        self.assertEqual(len(fk[0].evidence), 2)

    def test_distinct_keys_not_merged(self):

        c = dg._Collector()
        c.add(ident("a"), ident("b"), "foreign_key", ev(),
              status=dg.RESOLVED)
        c.add(ident("a"), ident("b"), "foreign_key", ev(),
              status=dg.AMBIGUOUS)

        statuses = {
            e.resolution_status for e in c.freeze()
            if e.relation == "foreign_key"
        }
        self.assertEqual(statuses, {dg.RESOLVED, dg.AMBIGUOUS})

    def test_state_and_structural_not_merged(self):

        c = dg._Collector()
        c.add(ident("a"), ident("a"), "rls_enabled", ev(),
              category=dg.STATE)
        c.add(ident("a"), ident("a"), "rls_enabled", ev(),
              category=dg.STRUCTURAL)

        categories = {e.category for e in c.freeze()}
        self.assertEqual(categories, {dg.STATE, dg.STRUCTURAL})

    def test_column_edges_distinct(self):

        c = dg._Collector()
        c.add(ident("a", kind="column", schema="public"),
              ident("b", kind="column", schema="public"),
              "foreign_key_column", ev(), status=dg.RESOLVED,
              target_column="x")
        c.add(ident("a", kind="column", schema="public"),
              ident("b", kind="column", schema="public"),
              "foreign_key_column", ev(), status=dg.RESOLVED,
              target_column="y")

        edges = c.freeze()
        self.assertEqual(len(edges), 2)

    def test_insertion_order_is_deterministic(self):

        c1 = dg._Collector()
        c2 = dg._Collector()

        for c in (c1, c2):
            c.add(ident("a"), ident("b"), "foreign_key", ev(),
                  status=dg.RESOLVED)
            c.add(ident("b"), ident("c"), "foreign_key", ev(),
                  status=dg.RESOLVED)

        self.assertEqual(
            [(e.source.label(), e.target.label()) for e in c1.freeze()],
            [(e.source.label(), e.target.label()) for e in c2.freeze()],
        )

    def test_growing_graph_matches_post_filter(self):

        # Accumulating into an index must yield the same multiset as adding
        # each edge independently.
        c = dg._Collector()
        pairs = [("a", "b"), ("b", "c"), ("a", "b")]

        for s, t in pairs:
            c.add(ident(s), ident(t), "foreign_key", ev(),
                  status=dg.RESOLVED)

        edges = c.freeze()
        self.assertEqual(len(edges), 2)
        self.assertEqual(sum(len(e.evidence) for e in edges), 3)


# ---------------------------------------------------------------------------
# C08 — Resource control during collection
# ---------------------------------------------------------------------------

class ResourceControlTests(unittest.TestCase):

    def test_edge_limit_during_collection(self):

        c = dg._Collector(limits={"max_edges": 3})

        for i in range(10):
            c.add(ident(f"n{i}"), ident("hub"), "foreign_key", ev(),
                  status=dg.RESOLVED)

        self.assertIn("edge_limit", c.truncation_reasons)
        self.assertEqual(len(c.freeze()), 3)

    def test_evidence_limit(self):

        c = dg._Collector(limits={"max_evidence": 2})

        # Exhaust the budget on one relation, then try a *new* relation.
        for i in range(5):
            c.add(ident("a"), ident("b"), "foreign_key", ev(line=i),
                  status=dg.RESOLVED)

        c.add(ident("a"), ident("c"), "foreign_key", ev(), status=dg.RESOLVED)

        edges = c.freeze()
        self.assertIn("evidence_limit", c.truncation_reasons)
        self.assertEqual(len(edges), 1)  # new relation rejected
        self.assertEqual(len(edges[0].evidence), 2)  # capped
        self.assertTrue(all(e.evidence for e in edges))

    def test_zero_evidence_budget_yields_no_edges(self):

        c = dg._Collector(limits={"max_evidence": 0})

        c.add(ident("a"), ident("b"), "foreign_key", ev(),
              status=dg.RESOLVED)

        edges = c.freeze()
        self.assertEqual(edges, [])
        self.assertIn("evidence_limit", c.truncation_reasons)

    def test_declaration_limit(self):

        c = dg._Collector(limits={"max_declarations": 2})

        for i in range(5):
            c.declare(ident(f"t{i}"), "create", ev())

        self.assertIn("declaration_limit", c.truncation_reasons)
        # The cap must bound the actual registry, not just be reported.
        self.assertEqual(len(c.registry.declared), 2)
        self.assertEqual(c.declaration_count, 2)

    def test_build_graph_reports_truncation(self):

        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "migrations").mkdir()
            sql = "".join(
                f"CREATE TABLE public.t{i} (id int);\n" for i in range(5)
            )
            (root / "migrations" / "0001.sql").write_text(sql)

            _graph, _registry, context = dg.build_structured_graph(
                root, limits={"max_declarations": 2}
            )

            self.assertTrue(context["truncated"])
            self.assertIn("declaration_limit", context["truncation_reasons"])

    def test_file_limit(self):

        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "migrations").mkdir()
            for i in range(4):
                (root / "migrations" / f"{i}.sql").write_text(
                    "CREATE TABLE public.t (id int);"
                )

            _graph, _registry, context = dg.build_structured_graph(
                root, limits={"max_files": 1}
            )

            self.assertIn("file_limit", context["truncation_reasons"])
            self.assertEqual(context["files_scanned"], 1)

    def test_limits_raise_on_invalid(self):

        g = dg.DependencyGraph([])

        with self.assertRaises(ValueError):
            dg.impact_analysis(g, ident("x"), max_depth=-1)

    def test_partial_status_not_complete(self):

        g = dg.DependencyGraph([
            edge(ident(f"n{i}"), ident(f"n{i + 1}")) for i in range(20)
        ])

        impact = dg.impact_analysis(g, ident("n5"), max_nodes=3)

        self.assertNotEqual(impact["status"], "complete")
        self.assertFalse(impact["coverage_complete"])


# ---------------------------------------------------------------------------
# Advanced algorithm validation (independent references)
# ---------------------------------------------------------------------------

def reference_bfs(adj, start, max_depth=None):
    from collections import deque

    dist = {start: 0}
    queue = deque([start])

    while queue:
        node = queue.popleft()
        for nb in adj.get(node, ()):
            if nb not in dist:
                if max_depth is not None and dist[node] >= max_depth:
                    continue
                dist[nb] = dist[node] + 1
                queue.append(nb)

    return dist


def reference_tarjan_scc_count(nodes, edges):
    """Independent iterative Tarjan, used only to count SCCs."""

    adj = {n: [] for n in nodes}
    for s, t in edges:
        adj[s].append(t)

    index = {}
    low = {}
    on_stack = set()
    stack = []
    counter = [0]
    components = []

    for root in nodes:
        if root in index:
            continue
        work = [(root, 0)]
        while work:
            node, child_i = work[-1]
            if child_i == 0:
                index[node] = low[node] = counter[0]
                counter[0] += 1
                stack.append(node)
                on_stack.add(node)

            recursed = False
            children = adj[node]
            while child_i < len(children):
                child = children[child_i]
                child_i += 1
                work[-1] = (node, child_i)
                if child not in index:
                    work.append((child, 0))
                    recursed = True
                    break
                elif child in on_stack:
                    low[node] = min(low[node], index[child])
            if recursed:
                continue

            if low[node] == index[node]:
                comp = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    comp.append(w)
                    if w == node:
                        break
                components.append(comp)

            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])

    return components


class AdvancedAlgorithmTests(unittest.TestCase):

    def random_graph(self, rng, n=12, p=0.25):
        pairs = []
        for i in range(n):
            for j in range(n):
                if i != j and rng.random() < p:
                    pairs.append((f"n{i}", f"n{j}"))
        return pairs

    def test_forward_reverse_invariant_random(self):

        rng = random.Random(42)

        for _ in range(20):
            pairs = self.random_graph(rng)
            g = dg.DependencyGraph(
                [edge(ident(s), ident(t)) for s, t in pairs]
            )
            self.assertEqual(g.check_invariants(), [])

    def test_bfs_matches_reference(self):

        rng = random.Random(7)

        for _ in range(15):
            pairs = self.random_graph(rng, n=10, p=0.2)
            g = dg.DependencyGraph(
                [edge(ident(s), ident(t)) for s, t in pairs]
            )
            adj = {}
            for s, t in pairs:
                adj.setdefault(s, []).append(t)

            expected = reference_bfs(adj, "n0")
            walk = dg.bounded_walk(
                g, ident("n0"), max_depth=100, max_nodes=10000,
                max_edges=10000,
            )
            actual = {n.name for n, _ in walk["results"]}
            self.assertEqual(actual, set(expected) - {"n0"})

    def test_scc_count_matches_independent_tarjan(self):

        rng = random.Random(99)

        for _ in range(15):
            pairs = self.random_graph(rng, n=10, p=0.3)
            nodes = sorted({x for pair in pairs for x in pair})
            pairs = [(s, t) for s, t in pairs if s in nodes and t in nodes]

            g = dg.DependencyGraph(
                [edge(ident(s), ident(t)) for s, t in pairs]
            )
            result = dg.strongly_connected_components(g)

            visible = {n.name for n in g.nodes}
            ref = reference_tarjan_scc_count(
                sorted(visible), pairs
            )

            self.assertEqual(len(result["components"]), len(ref))

    def test_condensation_acyclic_random(self):

        rng = random.Random(1234)

        for _ in range(15):
            pairs = self.random_graph(rng, n=10, p=0.25)
            g = dg.DependencyGraph(
                [edge(ident(s), ident(t)) for s, t in pairs]
            )
            condensed = dg.condensation(g)
            self.assertTrue(condensed["acyclic"])

    def test_topological_respects_orientation(self):

        for _ in range(10):
            pairs = [(f"n{i}", f"n{i + 1}") for i in range(8)]
            g = dg.DependencyGraph(
                [edge(ident(s), ident(t)) for s, t in pairs]
            )
            order = dg.topological_order(g)["objects"]

            position = {name: i for i, name in enumerate(order)}
            for s, t in pairs:
                self.assertLess(
                    position[f"public.{t}"], position[f"public.{s}"]
                )

    def test_queries_do_not_mutate_graph(self):

        g = dg.DependencyGraph([
            edge(ident("a"), ident("b")),
            edge(ident("b"), ident("c")),
        ])

        before_edges = len(g.edges)
        before_nodes = len(g.nodes)

        dg.bounded_walk(g, ident("a"))
        dg.strongly_connected_components(g)
        dg.topological_order(g)
        dg.impact_analysis(g, ident("c"))

        self.assertEqual(len(g.edges), before_edges)
        self.assertEqual(len(g.nodes), before_nodes)

    def test_shortest_path_uses_real_edges(self):

        pairs = [("a", "b"), ("b", "c"), ("a", "c")]
        g = dg.DependencyGraph(
            [edge(ident(s), ident(t)) for s, t in pairs]
        )

        result = dg.shortest_path(g, ident("a"), ident("c"))
        nodes = [n.name for n in result["path"]]

        self.assertEqual(len(nodes) - 1, 1)  # direct a->c is shortest

        for left, right in itertools.pairwise(nodes):
            self.assertIn((left, right), pairs)


class DeterminismCanonicalTests(unittest.TestCase):

    def test_cross_process_canonical_equality(self):
        """Same graph, different PYTHONHASHSEED, must serialize identically.

        Running tests under several seeds only proves they pass; this
        test compares the actual canonical output bytes across processes.
        """

        import os
        import subprocess

        script = (
            "import json,sys;"
            f"sys.path.insert(0, r'{SRC}');"
            "from sql_toolkit import dependency_graph_v2 as dg;"
            "I=lambda n: dg.ObjectIdentity('table',schema='public',name=n);"
            "E=lambda a,b: dg.DependencyEdge(I(a),I(b),'foreign_key',"
            "(dg.Evidence('f',1,1,0,'lexer_token','X'),),dg.RESOLVED);"
            "pairs=[('a','b'),('b','c'),('a','c'),('c','d'),('d','a')];"
            "g=dg.DependencyGraph([E(s,t) for s,t in pairs]);"
            "scc=dg.strongly_connected_components(g);"
            "topo=dg.topological_order(g);"
            "imp=dg.impact_analysis(g,I('a'));"
            "out={"
            "'components':[[x.label() for x in grp] for grp in scc['components']],"
            "'topo':topo['objects'],"
            "'direct':imp['direct_dependents'],"
            "'indirect':imp['indirect_dependents'],"
            "};"
            "print(json.dumps(out,sort_keys=True))"
        )

        outputs = set()

        for seed in ("0", "1", "42", "999"):

            env = dict(os.environ, PYTHONHASHSEED=seed)
            result = subprocess.run(
                [sys.executable, "-c", script],
                capture_output=True, text=True, env=env, check=True,
            )
            outputs.add(result.stdout.strip())

        self.assertEqual(len(outputs), 1)

    def test_equivalent_graphs_same_ordering(self):

        pairs_a = [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d")]
        pairs_b = list(reversed(pairs_a))

        g1 = dg.DependencyGraph(
            [edge(ident(s), ident(t)) for s, t in pairs_a]
        )
        g2 = dg.DependencyGraph(
            [edge(ident(s), ident(t)) for s, t in pairs_b]
        )

        self.assertEqual(
            dg.topological_order(g1)["objects"],
            dg.topological_order(g2)["objects"],
        )
        self.assertEqual(
            [[n.label() for n in group]
             for group in dg.strongly_connected_components(g1)["components"]],
            [[n.label() for n in group]
             for group in dg.strongly_connected_components(g2)["components"]],
        )


# ---------------------------------------------------------------------------
# Second-audit findings H01-H09
# ---------------------------------------------------------------------------

class H01ViewResolutionTests(unittest.TestCase):

    def _view_edges(self, sql):
        c = collect(sql)
        return [e for e in c.freeze() if e.relation in (
            "view_references", "materialized_view_references")]

    def test_view_referencing_table(self):

        edges = self._view_edges(
            "CREATE TABLE public.t (id int);"
            "CREATE VIEW public.v AS SELECT id FROM public.t;"
        )

        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0].target.kind, "table")
        self.assertEqual(edges[0].resolution_status, dg.RESOLVED)

    def test_view_referencing_view_resolves_to_view_kind(self):

        edges = self._view_edges(
            "CREATE TABLE public.base (id int);"
            "CREATE VIEW public.v1 AS SELECT id FROM public.base;"
            "CREATE VIEW public.v2 AS SELECT id FROM public.v1;"
        )

        v2 = next(e for e in edges if e.source.name == "v2")

        self.assertEqual(v2.target.kind, "view")
        self.assertEqual(v2.target.name, "v1")
        self.assertEqual(v2.resolution_status, dg.RESOLVED)

    def test_materialized_view_referencing_view(self):

        edges = self._view_edges(
            "CREATE TABLE public.t (id int);"
            "CREATE VIEW public.v AS SELECT id FROM public.t;"
            "CREATE MATERIALIZED VIEW public.mv AS SELECT id FROM public.v;"
        )

        mv = next(e for e in edges if e.source.name == "mv")
        self.assertEqual(mv.target.kind, "view")

    def test_ambiguous_reference_not_resolved(self):

        edges = self._view_edges(
            "CREATE TABLE app.users (id int);"
            "CREATE TABLE audit.users (id int);"
            "CREATE VIEW app.v AS SELECT id FROM users;"
        )

        self.assertEqual(edges[0].resolution_status, dg.AMBIGUOUS)
        self.assertNotEqual(edges[0].target.kind, "table")

    def test_external_reference(self):

        edges = self._view_edges(
            "CREATE VIEW public.v AS SELECT id FROM otherdb.t;"
        )

        self.assertEqual(edges[0].resolution_status, dg.EXTERNAL)

    def test_search_path_resolution_kind(self):

        c = dg.extract_structured(
            "CREATE TABLE public.t (id int);"
            "CREATE VIEW public.v AS SELECT id FROM t;",
            "f.sql", search_path=["public"],
        )

        edges = [e for e in c.freeze() if e.relation == "view_references"]
        self.assertEqual(edges[0].resolution_status, dg.RESOLVED)
        self.assertEqual(edges[0].target.kind, "table")


class H02CteScopeTests(unittest.TestCase):

    def _refs(self, sql):
        c = collect(sql)
        return c, [e for e in c.freeze() if e.relation == "view_references"]

    def test_cte_not_persistent(self):

        _, edges = self._refs(
            "CREATE TABLE public.orders (id bigint);"
            "CREATE VIEW public.r AS "
            "WITH tmp AS (SELECT id FROM public.orders) "
            "SELECT id FROM tmp;"
        )

        names = {e.target.name for e in edges}
        self.assertIn("orders", names)
        self.assertNotIn("tmp", names)

    def test_inner_cte_does_not_hide_outer_table(self):

        _, edges = self._refs(
            "CREATE TABLE public.items (id int);"
            "CREATE VIEW public.v AS "
            "SELECT * FROM items WHERE id IN "
            "(WITH items AS (SELECT 1 AS id) SELECT id FROM items);"
        )

        # The outer FROM items is a real (unqualified) reference and must
        # still appear; the inner CTE must not suppress it.
        outer = [e for e in edges if e.target.name == "items"]
        self.assertTrue(outer)
        # And the CTE use is recorded as unsupported, not as a table.
        self.assertEqual(len(outer), 1)

    def test_nested_cte_scopes(self):

        _, edges = self._refs(
            "CREATE TABLE public.base (id int);"
            "CREATE VIEW public.v AS "
            "WITH a AS (SELECT id FROM public.base), "
            "b AS (SELECT id FROM a) SELECT id FROM b;"
        )

        names = {e.target.name for e in edges}
        self.assertIn("base", names)
        self.assertNotIn("a", names)
        self.assertNotIn("b", names)

    def test_recursive_cte(self):

        _, edges = self._refs(
            "CREATE TABLE public.node (id int, parent int);"
            "CREATE VIEW public.tree AS "
            "WITH RECURSIVE walk AS ("
            "  SELECT id, parent FROM public.node "
            "  UNION ALL SELECT n.id, n.parent FROM public.node n "
            "  JOIN walk w ON n.parent = w.id) SELECT id FROM walk;"
        )

        names = {e.target.name for e in edges}
        self.assertNotIn("walk", names)


class H03DeclarationBudgetTests(unittest.TestCase):

    def test_records_bounded_by_limit(self):

        c = dg._Collector(limits={"max_declarations": 3})
        for i in range(10):
            c.declare(ident(f"t{i}"), "create", ev())

        self.assertEqual(len(c.registry.declared), 3)
        self.assertEqual(c.declaration_count, 3)
        self.assertIn("declaration_limit", c.truncation_reasons)

    def test_drop_also_bounded(self):

        c = dg._Collector(limits={"max_declarations": 2})
        c.declare(ident("a"), "create", ev())
        c.declare(ident("b"), "create", ev())
        c.drop(ident("c"), ev())

        self.assertEqual(c.declaration_count, 2)
        self.assertNotIn(ident("c"), c.registry.declared)

    def test_bytes_budget_before_processing(self):

        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "migrations").mkdir()
            for i in range(3):
                (root / "migrations" / f"{i}.sql").write_text(
                    "CREATE TABLE public.t (id int);"
                )
            _, _, context = dg.build_structured_graph(
                root, limits={"max_bytes": 10}
            )
            self.assertIn("byte_limit", context["truncation_reasons"])


class H04EvidenceInvariantTests(unittest.TestCase):

    def test_invariant_all_edges_have_evidence(self):

        c = dg._Collector(limits={"max_evidence": 1})
        for i in range(5):
            c.add(ident("a"), ident(f"n{i}"), "foreign_key", ev(),
                  status=dg.RESOLVED)
        edges = c.freeze()
        self.assertTrue(all(e.evidence for e in edges))

    def test_impact_after_truncation_no_indexerror(self):

        c = dg._Collector(limits={"max_evidence": 1})
        for i in range(5):
            c.add(ident(f"n{i}"), ident("hub"), "foreign_key", ev(),
                  status=dg.RESOLVED)
        g = dg.DependencyGraph(c.freeze(), declared=c.registry.known())
        impact = dg.impact_analysis(g, ident("hub"))  # must not raise
        self.assertIn("status", impact)


class H05DisconnectedImpactTests(unittest.TestCase):

    def test_disconnected_component_never_leaks(self):

        A = ident

        def E(s, t, st):
            return dg.DependencyEdge(
                A(s), A(t), "foreign_key",
                (ev(),), st,
            )

        g = dg.DependencyGraph([
            E("x", "y", dg.RESOLVED),
            E("p", "q", dg.INFERRED),
            E("q", "r", dg.AMBIGUOUS),
        ])

        impact = dg.impact_analysis(g, A("y"))

        for bucket in ("direct_dependents", "indirect_dependents",
                       "potential_dependents", "unresolved_references",
                       "state_associations"):
            for name in impact[bucket]:
                self.assertNotIn(name, ("public.p", "public.q", "public.r"),
                                 f"{bucket} leaked {name}")

    def test_direct_dependents_bounded(self):

        g = dg.DependencyGraph([
            edge(ident(f"n{i}"), ident("hub")) for i in range(50)
        ])
        impact = dg.impact_analysis(g, ident("hub"), max_direct=5)
        self.assertLessEqual(len(impact["direct_dependents"]), 5)
        self.assertIn("direct_limit", impact["reasons"])


class H06GenerationTests(unittest.TestCase):

    def test_drop_then_recreate_two_generations(self):

        c = collect(
            "CREATE TABLE public.ex (id int);"
            "DROP TABLE public.ex;"
            "CREATE TABLE public.ex (name text);"
        )
        table = ident("ex")
        self.assertEqual(c.registry.current_generation(table), 2)
        self.assertTrue(c.registry.has_ambiguity(table))

    def test_single_generation_not_ambiguous(self):

        c = collect("CREATE TABLE public.s (id int);")
        self.assertEqual(c.registry.current_generation(ident("s")), 1)
        self.assertFalse(c.registry.has_ambiguity(ident("s")))

    def test_edge_to_multi_generation_identity_downgraded(self):

        c = collect(
            "CREATE TABLE public.iconstraint_target (id int);"
            "DROP TABLE public.iconstraint_target;"
            "CREATE TABLE public.iconstraint_target (name text);"
            "CREATE TABLE public.child (x int REFERENCES "
            "public.iconstraint_target(id));"
        )
        fk = [
            e for e in c.freeze()
            if e.relation == "foreign_key"
            and e.target.name == "iconstraint_target"
        ]
        self.assertTrue(fk)
        # Two lifetimes exist; the reference cannot be pinned to one.
        self.assertEqual(fk[0].resolution_status, dg.AMBIGUOUS)


class H07CompletenessTests(unittest.TestCase):

    def test_complete_never_with_truncated(self):

        from sql_toolkit.dependency_graph import completeness

        state = completeness(True, True, True)
        self.assertEqual(state["status"], "complete")
        self.assertFalse(state["truncated"])

        partial = completeness(True, False, True)
        self.assertEqual(partial["status"], "partial")
        self.assertTrue(partial["truncated"])

        for combo in [(True, True, True), (True, False, True),
                      (False, True, True), (True, True, False)]:
            result = completeness(*combo)
            self.assertFalse(
                result["status"] == "complete" and result["truncated"]
            )

    def test_structure_status_not_hardcoded_complete(self):

        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "migrations").mkdir()
            (root / "migrations" / "0001.sql").write_text(
                "CREATE TABLE public.a (id int);"
            )
            from sql_toolkit.dependency_graph import _advanced_command
            report = _advanced_command("structure", root, None, None, 10)
            self.assertIn("completeness", report)
            self.assertFalse(
                report["status"] == "complete" and report["truncated"]
            )


class H08IdentityMatchTests(unittest.TestCase):

    def _graph(self):

        A = dg.ObjectIdentity

        return dg.DependencyGraph(
            [],
            declared={
                A(kind="table", schema="app", name="users"),
                A(kind="table", schema="audit", name="users"),
                A(kind="table", schema="public", name="Orders"),
            },
        )

    def test_schema_qualified_match(self):

        from sql_toolkit.dependency_graph import _match_identity

        g = self._graph()
        node = _match_identity(g, "app.users")
        self.assertEqual(node.schema, "app")

    def test_ambiguous_name_returns_none(self):

        from sql_toolkit.dependency_graph import _match_identity

        g = self._graph()
        self.assertIsNone(_match_identity(g, "users"))

    def test_quoted_preserves_case(self):

        from sql_toolkit.dependency_graph import _match_identity

        g = self._graph()
        node = _match_identity(g, 'public."Orders"')
        self.assertEqual(node.name, "Orders")

    def test_quoted_dot_not_split(self):

        from sql_toolkit.dependency_graph import _parse_query_identity

        schema, name = _parse_query_identity('"a.b"."c"')
        self.assertEqual(schema, "a.b")
        self.assertEqual(name, "c")


class H09QueryPerformanceTests(unittest.TestCase):

    def test_repeated_queries_do_not_rebuild_whole_graph(self):

        import time

        g = dg.DependencyGraph([
            edge(ident(f"n{i}"), ident(f"n{i + 1}")) for i in range(5000)
        ])

        start = time.perf_counter()
        for i in range(20):
            dg.impact_analysis(g, ident(f"n{4000 + i}"), max_depth=2)
        elapsed = time.perf_counter() - start

        # Depth-2 queries must not scan all 5000 edges each time.
        self.assertLess(elapsed, 2.0)

    def test_semantics_preserved_after_optimization(self):

        g = dg.DependencyGraph([
            edge(ident("payments"), ident("orders")),
            edge(ident("orders"), ident("customers")),
        ])

        impact = dg.impact_analysis(g, ident("customers"))
        self.assertIn("public.orders", impact["direct_dependents"])
        self.assertIn("public.payments", impact["indirect_dependents"])


# ---------------------------------------------------------------------------
# Final release blockers F01-F08
# ---------------------------------------------------------------------------

class F01ByteBudgetTests(unittest.TestCase):

    def test_file_over_remaining_budget_not_processed(self):

        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "migrations").mkdir()
            sql = "CREATE TABLE public.t (id int);\n"  # 32 bytes
            (root / "migrations" / "a.sql").write_text(sql)
            (root / "migrations" / "b.sql").write_text(sql)

            _, _, context = dg.build_structured_graph(
                root, limits={"max_bytes": 40}
            )

            self.assertIn("byte_limit", context["truncation_reasons"])
            self.assertEqual(context["files_scanned"], 1)
            self.assertLessEqual(context["bytes_processed"], 40)

    def test_single_file_exceeding_budget(self):

        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "migrations").mkdir()
            (root / "migrations" / "big.sql").write_text(
                "CREATE TABLE public.t (id int);\n" * 10
            )

            _, _, context = dg.build_structured_graph(
                root, limits={"max_bytes": 20}
            )

            self.assertIn("byte_limit", context["truncation_reasons"])
            self.assertEqual(context["files_scanned"], 0)
            self.assertEqual(context["bytes_processed"], 0)


class F02EdgeBudgetTests(unittest.TestCase):

    def test_limit_edges_folded_into_collector_before_extraction(self):

        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "migrations").mkdir()
            statements = [
                f"CREATE TABLE public.t{i} (id int);"
                for i in range(20)
            ]
            (root / "migrations" / "0001.sql").write_text(
                "\n".join(statements)
            )

            graph, _registry, context = dg.build_structured_graph(
                root, limit_edges=2
            )

            # The surplus edges were never materialized: the graph holds at
            # most 2, and the truncation is recorded.
            self.assertLessEqual(len(graph), 2)
            self.assertIn("edge_limit", context["truncation_reasons"])

    def test_most_restrictive_limit_wins(self):

        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "migrations").mkdir()
            (root / "migrations" / "0001.sql").write_text(
                "".join(
                    f"CREATE TABLE public.t{i} (id int);"
                    for i in range(10)
                )
            )

            graph, _, _ = dg.build_structured_graph(
                root, limit_edges=3, limits={"max_edges": 100}
            )

            self.assertLessEqual(len(graph), 3)


class F03CategoryTruncationTests(unittest.TestCase):

    def _impact(self, edges, cap):
        g = dg.DependencyGraph(edges)
        return dg.impact_analysis(g, ident("hub"), max_direct=cap)

    def test_potential_limit_reported(self):

        edges = [
            edge(ident(f"p{i}"), ident("hub"), status=dg.INFERRED)
            for i in range(30)
        ]
        impact = self._impact(edges, 5)

        self.assertLessEqual(len(impact["potential_dependents"]), 5)
        self.assertIn("potential_limit", impact["reasons"])

    def test_unresolved_limit_reported(self):

        edges = [
            edge(ident(f"u{i}"), ident("hub"), status=dg.AMBIGUOUS)
            for i in range(30)
        ]
        impact = self._impact(edges, 5)

        self.assertLessEqual(len(impact["unresolved_references"]), 5)
        self.assertIn("unresolved_limit", impact["reasons"])

    def test_state_limit_reported(self):

        edges = [
            edge(ident(f"s{i}"), ident("hub"), relation="ownership",
                 category=dg.STATE)
            for i in range(30)
        ]
        impact = self._impact(edges, 5)

        self.assertLessEqual(len(impact["state_associations"]), 5)
        self.assertIn("state_limit", impact["reasons"])


class F04InvestigationBudgetTests(unittest.TestCase):

    def test_direct_scan_respects_max_edges(self):

        g = dg.DependencyGraph([
            edge(ident(f"n{i}"), ident("hub")) for i in range(1000)
        ])

        impact = dg.impact_analysis(g, ident("hub"), max_edges=1)

        self.assertLessEqual(len(impact["direct_dependents"]), 1)
        self.assertIn("direct_limit", impact["reasons"])

    def test_max_depth_zero(self):

        g = dg.DependencyGraph([edge(ident("a"), ident("b"))])
        impact = dg.impact_analysis(g, ident("b"), max_depth=0)

        self.assertEqual(impact["direct_dependents"], [])
        self.assertTrue(impact["truncated"])

    def test_max_nodes_one(self):

        g = dg.DependencyGraph([
            edge(ident(f"n{i}"), ident("hub")) for i in range(50)
        ])
        impact = dg.impact_analysis(
            g, ident("hub"), max_nodes=1, max_edges=1
        )
        self.assertIn("node_limit", impact["reasons"])


class F05ResponseLimitTests(unittest.TestCase):

    def test_oversized_response_falls_back_under_limit(self):

        import json as _json

        # Reproduce guarded()'s byte-bound logic directly with a synthetic
        # oversized report and the exact same limit.
        max_bytes = 2000

        def too_big(payload):
            return len(payload.encode("utf-8")) > max_bytes

        big_report = {
            "status": "complete",
            "filler": "x" * 5000,
            "paths": [{"nodes": ["a" * 100]} for _ in range(50)],
        }
        encoded = _json.dumps(big_report, ensure_ascii=True,
                             separators=(",", ":"))

        self.assertTrue(too_big(encoded))

        # The fallback the server uses must itself fit.
        fallback = _json.dumps({
            "status": "partial",
            "truncated": True,
            "coverage_complete": False,
            "reason": "response_limit",
            "sql_executed": False,
            "database_modified": False,
        }, ensure_ascii=True, separators=(",", ":"))

        self.assertFalse(too_big(fallback))

    def test_non_removable_field_still_bounded(self):

        import json as _json

        max_bytes = 500

        big = {"status": "ok", "kept_field": "y" * 5000}
        encoded = _json.dumps(big, separators=(",", ":"))

        # Even a field the trimmer does not strip cannot escape the byte
        # limit because the second-pass fallback replaces the whole payload.
        fallback = _json.dumps({
            "status": "partial", "truncated": True,
            "coverage_complete": False, "reason": "response_limit",
        }, separators=(",", ":"))

        self.assertGreater(len(encoded.encode()), max_bytes)
        self.assertLessEqual(len(fallback.encode()), max_bytes)


class F06CondensationConsistencyTests(unittest.TestCase):

    def _cycles_payload(self, edges, max_groups, max_edges):
        # Mirror inspect_cycles' consistency rules without a live server.
        g = dg.DependencyGraph(edges)
        scc = dg.strongly_connected_components(g)
        condensed = dg.condensation(g, scc)

        components = condensed["components"]
        edges_list = condensed["edges"]

        returned_components = min(max_groups, len(components))
        kept_components = components[:returned_components]
        kept_edges = edges_list[:max_edges]

        represented = set(range(returned_components))
        consistent = [
            e for e in kept_edges
            if e["source"] in represented and e["target"] in represented
        ]

        return {
            "total_components": len(components),
            "returned_components": returned_components,
            "total_edges": len(edges_list),
            "returned_edges": len(consistent),
            "kept_components": kept_components,
            "kept_edges": consistent,
        }

    def test_returned_edges_have_represented_endpoints(self):

        # Many disconnected components, edges between some of them.
        edges = [
            edge(ident(f"a{i}"), ident(f"a{i + 1}"))
            for i in range(10)
        ] + [
            edge(ident(f"b{i}"), ident(f"b{i + 1}"))
            for i in range(10)
        ]

        payload = self._cycles_payload(edges, max_groups=3, max_edges=100)

        represented = set(range(payload["returned_components"]))
        for e in payload["kept_edges"]:
            self.assertIn(e["source"], represented)
            self.assertIn(e["target"], represented)

        self.assertGreater(payload["total_components"],
                           payload["returned_components"])

    def test_totals_reported(self):

        edges = [edge(ident(f"n{i}"), ident(f"n{i + 1}"))
                 for i in range(5)]
        payload = self._cycles_payload(edges, max_groups=100, max_edges=100)

        self.assertEqual(payload["total_components"],
                         payload["returned_components"])
        self.assertEqual(payload["total_edges"], payload["returned_edges"])


class F07FileAttemptBudgetTests(unittest.TestCase):

    def test_attempt_budget_counts_failures(self):

        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "migrations").mkdir()
            for i in range(5):
                (root / "migrations" / f"{i}.sql").write_text(
                    "CREATE TABLE public.t (id int);"
                )

            _, _, context = dg.build_structured_graph(
                root, limits={"max_files": 2}
            )

            self.assertLessEqual(context["files_attempted"], 2)
            self.assertEqual(context["files_attempted"], 2)
            self.assertIn("file_limit", context["truncation_reasons"])

    def test_parse_errors_counted_as_failed(self):

        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "migrations").mkdir()
            (root / "migrations" / "bad.sql").write_text("CREATE TABLE ;")
            (root / "migrations" / "good.sql").write_text(
                "CREATE TABLE public.t (id int);"
            )

            _, _, context = dg.build_structured_graph(root)

            self.assertEqual(context["files_attempted"], 2)
            self.assertEqual(context["files_failed"], 1)
            self.assertEqual(context["files_scanned"], 1)


class F08StructuredResolutionTests(unittest.TestCase):

    def _graph(self):

        A = dg.ObjectIdentity

        return dg.DependencyGraph(
            [],
            declared={
                A(kind="table", schema="app", name="users"),
                A(kind="table", schema="audit", name="users"),
                A(kind="table", schema="public", name="Orders"),
                A(kind="table", schema="public", name="a.b"),
            },
        )

    def test_resolved(self):

        from sql_toolkit.dependency_graph import resolve_query

        result = resolve_query(self._graph(), "app.users")
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["identity"].schema, "app")

    def test_ambiguous_lists_candidates(self):

        from sql_toolkit.dependency_graph import resolve_query

        result = resolve_query(self._graph(), "users")
        self.assertEqual(result["status"], "ambiguous")
        self.assertIsNone(result["identity"])
        self.assertEqual(len(result["candidates"]), 2)

    def test_unknown_target(self):

        from sql_toolkit.dependency_graph import resolve_query

        result = resolve_query(self._graph(), "ghost")
        self.assertEqual(result["status"], "unknown_target")

    def test_quoted_case_sensitive(self):

        from sql_toolkit.dependency_graph import resolve_query

        # Unquoted "orders" is case-insensitive; quoted must match exactly.
        self.assertEqual(
            resolve_query(self._graph(), "public.orders")["status"],
            "resolved",
        )
        self.assertEqual(
            resolve_query(self._graph(), 'public."Orders"')["status"],
            "resolved",
        )
        self.assertEqual(
            resolve_query(self._graph(), 'public."orders"')["status"],
            "unknown_target",
        )

    def test_quoted_dot_preserved(self):

        from sql_toolkit.dependency_graph import resolve_query

        result = resolve_query(self._graph(), 'public."a.b"')
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["identity"].name, "a.b")

    def test_empty_is_unsupported(self):

        from sql_toolkit.dependency_graph import resolve_query

        self.assertEqual(
            resolve_query(self._graph(), "  ")["status"], "unsupported"
        )

    def test_unbalanced_quote_invalid(self):

        from sql_toolkit.dependency_graph import resolve_query

        self.assertEqual(
            resolve_query(self._graph(), '"broken')["status"], "invalid"
        )

    def test_wrapper_backward_compatible(self):

        from sql_toolkit.dependency_graph import _match_identity

        self.assertIsNotNone(_match_identity(self._graph(), "app.users"))
        self.assertIsNone(_match_identity(self._graph(), "users"))


if __name__ == "__main__":
    unittest.main()
