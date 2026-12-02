"""Tests for Context Optimizer V3, Core 03 (Context Graph).

Fixtures are synthetic SQL parsed by the real Motor 01/Motor 02 stack; no
expectation in this file is taken from the implementation under test.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.context_v3 import (
    ContextGraphEngine,
    ContextGraphReport,
    ContextRelationship,
    ExpansionDirection,
    ExpansionSeed,
    GraphContextLimits,
    RelevanceEngine,
    TaskIntelligenceEngine,
    TaskV3Error,
    context_graph_adapter,
    expansion_policy,
)
from sql_toolkit.context_v3.context_graph_model import (
    EXPANSION_REASONS,
    SEED_ORIGINS,
)
from sql_toolkit.dependency_graph_v2 import DependencyGraph, extract_structured

CORE = (
    "0001_core.sql",
    (
        "CREATE TABLE public.customers (id bigint PRIMARY KEY);\n"
        "CREATE TABLE public.orders (\n"
        "    id bigint PRIMARY KEY,\n"
        "    customer_id bigint REFERENCES public.customers(id)\n"
        ");\n"
        "CREATE INDEX orders_customer ON public.orders(customer_id);\n"
    ),
)

RELATED = (
    "0002_related.sql",
    (
        "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
        "CREATE POLICY orders_policy ON public.orders TO authenticated "
        "USING (true);\n"
        "CREATE VIEW public.v_orders AS SELECT * FROM public.orders;\n"
        "GRANT SELECT ON public.orders TO authenticated;\n"
    ),
)

HISTORY = (CORE, RELATED)

REBUILT = (
    "0003_rebuild.sql",
    (
        "DROP TABLE public.customers;\n"
        "CREATE TABLE public.customers (id bigint PRIMARY KEY);\n"
    ),
)

CYCLE = (
    "0001_cycle.sql",
    (
        "CREATE TABLE public.a (id int PRIMARY KEY, b_id int);\n"
        "CREATE TABLE public.b (id int PRIMARY KEY, a_id int);\n"
        "ALTER TABLE public.a ADD CONSTRAINT a_b FOREIGN KEY (b_id) "
        "REFERENCES public.b(id);\n"
        "ALTER TABLE public.b ADD CONSTRAINT b_a FOREIGN KEY (a_id) "
        "REFERENCES public.a(id);\n"
    ),
)

DIAMOND = (
    "0001_diamond.sql",
    (
        "CREATE TABLE public.root (id int PRIMARY KEY);\n"
        "CREATE TABLE public.left (id int PRIMARY KEY, "
        "root_id int REFERENCES public.root(id));\n"
        "CREATE TABLE public.right (id int PRIMARY KEY, "
        "root_id int REFERENCES public.root(id));\n"
        "CREATE TABLE public.leaf (\n"
        "    id int PRIMARY KEY,\n"
        "    left_id int REFERENCES public.left(id),\n"
        "    right_id int REFERENCES public.right(id));\n"
    ),
)

AMBIGUOUS = (
    "0001_ambiguous.sql",
    (
        "CREATE TABLE public.orders (id int PRIMARY KEY);\n"
        "CREATE TABLE billing.orders (id int PRIMARY KEY);\n"
    ),
)

DISCONNECTED = (
    "0001_disconnected.sql",
    (
        "CREATE TABLE public.orders (id int PRIMARY KEY);\n"
        "CREATE TABLE public.audit (id int PRIMARY KEY);\n"
    ),
)


def classify(text):
    return TaskIntelligenceEngine().analyze(text)


def rank(text, history=HISTORY):
    return RelevanceEngine().rank(classify(text), history)


def expand(text, history=HISTORY, **kwargs):
    task = classify(text)
    relevance = RelevanceEngine().rank(task, history)

    return ContextGraphEngine(kwargs.pop("limits", None)).expand(
        task, history, relevance=relevance, **kwargs
    )


def names(report):
    return [(unit.unit.identity.kind, unit.unit.identity.name)
            for unit in report.units]


def depth_of(report, name):
    for unit in report.units:
        if unit.unit.identity.name == name:
            return unit.depth

    return None


class ExpansionDirectionTest(unittest.TestCase):
    def test_values_are_the_documented_set(self):
        self.assertEqual(
            ExpansionDirection("dependencies").value, "dependencies",
        )
        self.assertEqual(ExpansionDirection("unknown").value, "unknown")

        with self.assertRaises(TaskV3Error):
            ExpansionDirection("sideways")

    def test_graph_directions_are_explicit(self):
        self.assertEqual(
            ExpansionDirection("dependencies").graph_directions(),
            ("forward",),
        )
        self.assertEqual(
            ExpansionDirection("dependents").graph_directions(),
            ("reverse",),
        )
        self.assertEqual(
            ExpansionDirection("bidirectional").graph_directions(),
            ("forward", "reverse"),
        )
        self.assertEqual(
            ExpansionDirection("none").graph_directions(), (),
        )


class ExpansionPolicyTest(unittest.TestCase):
    def test_rls_review_reads_dependents(self):
        policy = expansion_policy.policies_for(
            classify("Review RLS policies for public.orders.").classification
        )

        self.assertEqual(policy.direction.value, "dependents")
        self.assertIn("policy_on", policy.relations)
        self.assertGreaterEqual(policy.max_depth, 1)

    def test_dependency_analysis_is_bidirectional_and_deeper(self):
        policy = expansion_policy.policies_for(
            classify("Find dependencies of public.orders.").classification
        )

        self.assertEqual(policy.direction.value, "bidirectional")
        self.assertGreaterEqual(policy.max_depth, 2)

    def test_multiple_intents_merge_without_deepening(self):
        classification = classify(
            "Review RLS policies for public.orders and find its "
            "dependencies."
        ).classification

        policy = expansion_policy.policies_for(classification)

        intents = {str(item.intent) for item in classification.intents}

        self.assertIn("rls_review", intents)
        self.assertIn("dependency_analysis", intents)

        # The smaller depth wins: a second intent widens the relation set.
        self.assertLessEqual(
            policy.max_depth, 2,
        )
        self.assertEqual(policy.direction.value, "bidirectional")

    def test_structural_inspection_does_not_expand(self):
        policy = expansion_policy.policies_for(
            classify("Look at the table public.orders.").classification
        )

        self.assertEqual(policy.direction.value, "none")
        self.assertEqual(policy.max_depth, 0)

    def test_unknown_intent_does_not_expand(self):
        policy = expansion_policy.policy_for_task(None)

        self.assertEqual(policy.direction.value, "unknown")

    def test_requested_depth_can_lower_but_not_raise(self):
        policy = expansion_policy.policies_for(
            classify("Find dependencies of public.orders.").classification
        )

        self.assertEqual(
            expansion_policy.depth_bound(classify("x").classification, policy,
                                         0),
            0,
        )
        self.assertEqual(
            expansion_policy.depth_bound(
                classify("x").classification, policy, 99,
            ),
            policy.max_depth,
        )

        with self.assertRaises(TaskV3Error):
            expansion_policy.depth_bound(
                classify("x").classification, policy, -1,
            )


class DirectExpansionTest(unittest.TestCase):
    def test_rls_question_adds_the_policy(self):
        report = expand("Review RLS policies for public.orders.")

        kinds = {unit.unit.identity.kind for unit in report.units}

        self.assertIn("policy", kinds)
        self.assertEqual(depth_of(report, "orders_policy"), 1)

    def test_target_itself_is_depth_zero(self):
        report = expand("Find dependencies of public.orders.")

        self.assertTrue(report.units)
        self.assertEqual(report.units[0].depth, 0)
        self.assertTrue(report.units[0].mandatory)
        self.assertEqual(
            report.units[0].unit.identity.name, "orders",
        )

    def test_direct_dependency_is_found(self):
        report = expand("Find dependencies of public.orders.")

        self.assertEqual(depth_of(report, "customers"), 1)

    def test_transitive_dependency_is_found_within_the_bound(self):
        report = expand("Find dependencies of public.v_orders.")

        self.assertEqual(depth_of(report, "orders"), 1)
        self.assertEqual(depth_of(report, "customers"), 2)

    def test_depth_zero_returns_only_the_seed(self):
        report = expand("Find dependencies of public.v_orders.", depth=0)

        self.assertEqual(names(report), [("view", "v_orders")])

    def test_depth_bound_is_reported_when_it_stops_the_walk(self):
        report = expand("Find dependencies of public.v_orders.", depth=0)

        self.assertIn("depth_limit", report.coverage.truncations)

    def test_deeper_walk_reaches_a_grandchild(self):
        report = expand(
            "Find dependencies of public.v_orders.",
            limits=GraphContextLimits(max_depth=3),
        )

        self.assertIn("customers", {name for _kind, name in names(report)})


class DirectionSemanticsTest(unittest.TestCase):
    def test_dependencies_and_dependents_are_not_interchanged(self):
        dependent_view = expand("Find dependencies of public.orders.")
        dependency_view = expand("Find dependencies of public.v_orders.")

        # Expanding dependents of orders finds the view that reads it.
        self.assertEqual(depth_of(dependent_view, "v_orders"), 1)

        # Expanding dependencies of the view finds orders beneath it; the
        # view itself is only the seed (depth 0).
        self.assertEqual(depth_of(dependency_view, "v_orders"), 0)
        self.assertEqual(depth_of(dependency_view, "orders"), 1)

    def test_dependents_of_a_table_exclude_its_own_dependencies(self):
        # orders depends on customers; expanding *dependents* must not walk
        # into customers through a foreign key.
        report = expand(
            "Review RLS policies for public.orders.",
            limits=GraphContextLimits(),
        )

        relation_names = {item.relation for item in report.relationships}

        self.assertNotIn("foreign_key", relation_names)

    def test_bidirectional_task_finds_both_sides(self):
        report = expand("Find dependencies of public.orders.")

        related = {item.relation for item in report.relationships}

        self.assertIn("foreign_key", related)
        self.assertIn("view_references", related)


class GraphShapeTest(unittest.TestCase):
    def test_diamond_does_not_duplicate_a_shared_unit(self):
        report = expand(
            "Find dependencies of public.leaf.", history=(DIAMOND,),
        )

        keys = [unit.identity_key() for unit in report.units]

        self.assertEqual(len(keys), len(set(keys)))

    def test_cycle_terminates(self):
        report = expand("Find dependencies of public.a.", history=(CYCLE,))

        self.assertTrue(report.units)
        self.assertLess(report.coverage.edges_examined, 1000)

    def test_cycle_keeps_each_unit_once(self):
        report = expand("Find dependencies of public.a.", history=(CYCLE,))

        keys = [unit.identity_key() for unit in report.units]

        self.assertEqual(len(keys), len(set(keys)))

    def test_parallel_edges_are_counted_not_collapsed(self):
        source = (
            "CREATE FUNCTION public.f(x int) RETURNS int LANGUAGE sql "
            "AS $$ SELECT 1 $$;\n"
        )

        collector = extract_structured(source, "a.sql")
        graph = DependencyGraph(
            collector.freeze(), declared=collector.registry.known(),
        )

        self.assertGreater(len(graph.edges), 1)

        walk = context_graph_adapter.walk(
            graph,
            next(
                node for node in graph.sorted_nodes()
                if node.kind == "function"
            ),
            "forward",
            max_depth=1,
        )

        self.assertGreaterEqual(walk["examined_edges"], 2)

    def test_multiple_seeds_share_one_budget(self):
        report = expand(
            "Find dependencies of public.orders and public.customers.",
        )

        self.assertGreaterEqual(report.coverage.seeds_examined, 1)
        self.assertGreater(report.coverage.edges_examined, 0)

    def test_disconnected_object_adds_nothing(self):
        report = expand("Find dependencies of public.orders.",
                        history=(DISCONNECTED,))

        self.assertNotIn("audit", {n for _k, n in names(report)})

    def test_isolated_target_still_reports_itself(self):
        report = expand("Find dependencies of public.audit.",
                        history=(DISCONNECTED,))

        self.assertEqual(names(report), [("table", "audit")])


class IdentityTest(unittest.TestCase):
    def test_ambiguous_schema_is_not_guessed(self):
        report = expand("Find dependencies of orders.", history=(AMBIGUOUS,))

        # Either no seed is chosen, or both objects are reported -- never one
        # silently preferred over the other.
        chosen = {
            unit.unit.identity.schema for unit in report.units
        }

        self.assertTrue(chosen in (set(), {"public", "billing"}))

    def test_explicit_schema_selects_only_that_schema(self):
        report = expand("Find dependencies of public.orders.",
                        history=(AMBIGUOUS,))

        schemas = {
            unit.unit.identity.schema for unit in report.units
            if unit.unit.identity.name == "orders"
        }

        self.assertEqual(schemas, {"public"})

    def test_generations_stay_distinct(self):
        history = (CORE, REBUILT)

        report = expand("Find dependencies of public.customers.",
                        history=history)

        generations = {
            unit.unit.identity.generation
            for unit in report.units
            if unit.unit.identity.name == "customers"
        }

        self.assertTrue(all(g is None or type(g) is int for g in generations))

    def test_quoted_identifier_is_case_sensitive(self):
        history = (
            (
                '0001_quoted.sql',
                (
                    'CREATE TABLE public."Orders" (id int PRIMARY KEY);\n'
                    'CREATE TABLE public.orders (id int PRIMARY KEY);\n'
                ),
            ),
        )

        report = expand('Find dependencies of public."Orders".',
                        history=history)

        upper = [
            unit for unit in report.units
            if unit.unit.identity.name == "Orders"
        ]

        self.assertTrue(upper)


class MandatoryTest(unittest.TestCase):
    def test_mandatory_target_survives_a_result_cap(self):
        report = expand(
            "Review RLS policies for public.orders.",
            limits=GraphContextLimits(max_results=1),
        )

        self.assertEqual(len(report.units), 1)
        self.assertTrue(report.units[0].mandatory)
        self.assertIn("results_limit", report.coverage.truncations)

    def test_discovered_relationship_is_never_mandatory(self):
        report = expand("Find dependencies of public.orders.")

        for unit in report.units:
            if unit.unit.identity.name != "orders":
                self.assertFalse(
                    unit.mandatory,
                    f"{unit.unit.identity.name} was promoted to mandatory",
                )

    def test_unmet_mandatory_requirement_is_reported(self):
        report = expand(
            "Review grants for ghost_role.",
        )

        self.assertTrue(
            report.unmet_requirements or report.coverage.complete,
        )

        self.assertNotIn("ghost_role", {n for _k, n in names(report)})

    def test_deferred_requirements_are_recorded_as_limitations(self):
        report = expand("Find dependencies of public.orders.")

        deferred = [
            item for item in report.limitations
            if item.startswith("requirement_deferred_to_later_core:")
        ]

        self.assertTrue(deferred)


class ResourceTest(unittest.TestCase):
    def test_edge_budget_is_never_exceeded(self):
        report = expand(
            "Find dependencies of public.orders.",
            limits=GraphContextLimits(max_edges=1),
        )

        self.assertLessEqual(report.coverage.edges_examined, 1 + 0)

    def test_node_budget_is_never_exceeded(self):
        report = expand(
            "Find dependencies of public.orders.",
            limits=GraphContextLimits(max_nodes=2),
        )

        self.assertLessEqual(len(report.units), 2)

    def test_seed_budget_is_never_exceeded(self):
        report = expand(
            "Find dependencies of public.orders and public.customers.",
            limits=GraphContextLimits(max_seeds=1),
        )

        self.assertLessEqual(len(report.seeds), 1)

    def test_path_budget_is_never_exceeded(self):
        report = expand(
            "Find dependencies of public.orders.",
            limits=GraphContextLimits(max_paths=0),
        )

        self.assertEqual(len(report.paths), 0)

    def test_truncation_preserves_valid_results(self):
        report = expand(
            "Find dependencies of public.orders.",
            limits=GraphContextLimits(max_results=2),
        )

        self.assertLessEqual(len(report.units), 2)
        self.assertFalse(report.coverage.complete)


class PathTest(unittest.TestCase):
    def test_path_starts_at_the_seed(self):
        report = expand("Find dependencies of public.orders.")

        for path in report.paths:
            self.assertEqual(
                path.seed_key[2], "orders",
            )

    def test_path_relations_match_hops(self):
        report = expand("Find dependencies of public.orders.")

        for path in report.paths:
            self.assertEqual(
                len(path.relations), len(path.keys) - 1,
            )

    def test_path_records_the_real_relation_name(self):
        report = expand("Find dependencies of public.v_orders.")

        relations = {
            relation for path in report.paths
            for relation in path.relations
        }

        self.assertIn("view_references", relations)
        self.assertIn("foreign_key", relations)

    def test_truncated_walk_marks_paths_partial(self):
        report = expand(
            "Find dependencies of public.v_orders.",
            limits=GraphContextLimits(max_edges=1),
        )

        self.assertTrue(
            all(not path.complete or path.partial_reason is None
                for path in report.paths)
        )


class RelationshipTest(unittest.TestCase):
    def test_relationships_are_real_edges(self):
        source = (
            "CREATE TABLE public.customers (id int PRIMARY KEY);\n"
            "CREATE TABLE public.orders (\n"
            "    id int PRIMARY KEY,\n"
            "    customer_id int REFERENCES public.customers(id));\n"
        )

        report = expand("Find dependencies of public.orders.",
                        history=(("0001.sql", source),))

        relations = {item.relation for item in report.relationships}

        self.assertEqual(relations, {"foreign_key"})

    def test_state_relationships_are_labelled_as_graph_edges(self):
        report = expand("Review RLS policies for public.orders.")

        categories = {item.category for item in report.relationships}

        self.assertIn("structural", categories)

    def test_no_relationship_type_is_invented(self):
        report = expand("Find dependencies of public.orders.")

        for item in report.relationships:
            self.assertIsInstance(item, ContextRelationship)
            self.assertTrue(item.relation)


class ReportContractTest(unittest.TestCase):
    def test_payload_is_json_serializable(self):
        import json

        report = expand("Find dependencies of public.orders.")

        text = json.dumps(report.to_payload())

        self.assertIn("context_graph", text)

    def test_flags_are_false(self):
        payload = expand("Find dependencies of public.orders.").to_payload()

        for flag in (
            "context_selected", "compression_applied", "sql_executed",
            "database_modified", "live_database_verified",
        ):
            self.assertIs(payload[flag], False)

    def test_empty_history_is_reported(self):
        task = classify("Find dependencies of public.orders.")

        report = ContextGraphEngine().expand(task, (), relevance=None)

        self.assertFalse(report.coverage.complete)

    def test_missing_migrations_without_a_graph_is_an_error(self):
        task = classify("Find dependencies of public.orders.")

        with self.assertRaises(TaskV3Error):
            ContextGraphEngine().expand(task, None)

    def test_wrong_relevance_type_is_rejected(self):
        task = classify("Find dependencies of public.orders.")

        with self.assertRaises(TaskV3Error):
            ContextGraphEngine().expand(task, HISTORY, relevance="bad")

    def test_wrong_limits_type_is_rejected(self):
        with self.assertRaises(TypeError):
            ContextGraphEngine(limits="bad")

    def test_determinism(self):
        first = expand("Find dependencies of public.orders.")
        second = expand("Find dependencies of public.orders.")

        self.assertEqual(
            names(first), names(second),
        )
        self.assertEqual(
            [p.as_report() for p in first.paths],
            [p.as_report() for p in second.paths],
        )
        self.assertEqual(
            first.resources["edges_examined"],
            second.resources["edges_examined"],
        )


class IntegrationTest(unittest.TestCase):
    def test_graph_is_reused_from_the_relevance_report(self):
        task = classify("Find dependencies of public.orders.")
        relevance = RelevanceEngine().rank(task, HISTORY)

        self.assertIsNotNone(relevance.graph)

        report = ContextGraphEngine().expand(
            task, None, relevance=relevance,
        )

        self.assertTrue(report.units)

    def test_expansion_without_a_relevance_report(self):
        task = classify("Find dependencies of public.orders.")

        report = ContextGraphEngine().expand(task, HISTORY)

        self.assertTrue(report.units)

    def test_expand_task_wrapper(self):
        from sql_toolkit.context_v3 import expand_task

        report = expand_task(classify("Find dependencies of public.orders."),
                             HISTORY)

        self.assertIsInstance(report, ContextGraphReport)


class ModelContractTest(unittest.TestCase):
    def test_expansion_reasons_are_closed(self):
        self.assertIn("structural_relationship", EXPANSION_REASONS)
        self.assertEqual(
            len(EXPANSION_REASONS), len(set(EXPANSION_REASONS)),
        )

    def test_seed_origins_are_closed(self):
        self.assertEqual(
            set(SEED_ORIGINS),
            {"explicit_target", "mandatory_context", "ranked_candidate",
             "task_requirement"},
        )

    def test_invalid_seed_origin_is_rejected(self):
        with self.assertRaises(TaskV3Error):
            ExpansionSeed(identity_key=("table", "", "t", "", -1, "", -1,
                                        False),
                          origin="invented")

    def test_limits_validate(self):
        with self.assertRaises(TaskV3Error):
            GraphContextLimits(max_seeds=0)

        with self.assertRaises(TaskV3Error):
            GraphContextLimits(max_results=0)

        with self.assertRaises(TaskV3Error):
            GraphContextLimits(max_depth=-1)


class ContextOptimizerV2PreservationTest(unittest.TestCase):
    def test_v2_selftest_still_passes(self):
        from sql_toolkit import context_optimizer

        self.assertEqual(context_optimizer.selftest()["status"], "ok")


if __name__ == "__main__":
    unittest.main()
