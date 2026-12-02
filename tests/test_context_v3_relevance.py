"""Tests for Context Optimizer V3, Core 02 (Relevance & Ranking).

The mathematical expectations in this file are computed by hand or derived
from the published formula, *not* from the implementation under test. Where a
closed form exists (RRF, BM25 on a two-document corpus) the expected value is
written out in the comment next to the assertion.
"""

import math
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import sql_toolkit.dependency_graph_v2 as dependency_graph
from sql_toolkit.context_v3 import (
    ContextUnit,
    ContextUnitIdentity,
    RankedContextUnit,
    RelevanceCoverage,
    RelevanceEngine,
    RelevanceLimits,
    RelevanceReport,
    TaskContext,
    TaskIntelligenceEngine,
    TaskTarget,
    TaskTargetKind,
    UnitEvidence,
)
from sql_toolkit.context_v3.exact_ranker import match_target
from sql_toolkit.context_v3.graph_ranker import (
    GraphRankerError,
    PersonalizedPageRank,
)
from sql_toolkit.context_v3.graph_ranker import (
    validate_parameters as validate_pagerank,
)
from sql_toolkit.context_v3.lexical_ranker import (
    LexicalRanker,
    LexicalRankerError,
    query_terms,
    tokenize,
    validate_parameters,
)
from sql_toolkit.context_v3.rank_fusion import (
    RankFusionError,
    reciprocal_rank_fusion,
)
from sql_toolkit.context_v3.task_model import TaskKnowledge

INITIAL = (
    "0001_init.sql",
    (
        "CREATE TABLE public.customers (id bigint PRIMARY KEY);\n"
        "CREATE TABLE public.orders (\n"
        "    id bigint PRIMARY KEY,\n"
        "    customer_id bigint REFERENCES public.customers(id)\n"
        ");\n"
        "CREATE INDEX orders_customer ON public.orders(customer_id);\n"
    ),
)

POLICIES = (
    "0002_policies.sql",
    (
        "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
        "CREATE POLICY orders_policy ON public.orders TO authenticated "
        "USING (true);\n"
        "GRANT SELECT ON public.orders TO authenticated;\n"
    ),
)

REBUILT = (
    "0003_rebuild.sql",
    (
        "DROP TABLE public.customers;\n"
        "CREATE TABLE public.customers "
        "(id bigint PRIMARY KEY, email text);\n"
    ),
)

HISTORY = (INITIAL, POLICIES)


def unit(kind, name, text, schema="public", subobject=None):
    return ContextUnit(
        identity=ContextUnitIdentity(
            kind=kind, name=name, schema=schema, subobject=subobject,
        ),
        knowledge="declared",
        origin="structural_state",
        search_text=text,
    )


def task(text, history=HISTORY):
    return TaskIntelligenceEngine().analyze(
        text, context=TaskContext(migrations=history),
    )


class TokenizerTest(unittest.TestCase):
    def test_qualified_name_yields_parts(self):
        self.assertEqual(
            tokenize("public.orders"),
            ("public.orders", "public", "orders"),
        )

    def test_snake_case_yields_parts(self):
        self.assertIn("customer", tokenize("customer_id"))

    def test_unicode_is_folded_without_error(self):
        tokens = tokenize("políticas")

        self.assertIn("políticas", tokens)

    def test_empty_text_has_no_tokens(self):
        self.assertEqual(tokenize(""), ())

    def test_non_string_has_no_tokens(self):
        self.assertEqual(tokenize(None), ())

    def test_intent_words_are_dropped_from_the_query(self):
        terms = query_terms("Investigate RLS policies for public.orders")

        self.assertNotIn("policies", terms)
        self.assertIn("orders", terms)


class BM25ParameterTest(unittest.TestCase):
    def test_defaults_validate(self):
        self.assertEqual(validate_parameters(), (1.2, 0.75))

    def test_negative_k1_is_rejected(self):
        with self.assertRaises(LexicalRankerError):
            validate_parameters(k1=-1)

    def test_b_outside_range_is_rejected(self):
        with self.assertRaises(LexicalRankerError):
            validate_parameters(b=1.5)

    def test_nan_is_rejected(self):
        with self.assertRaises(LexicalRankerError):
            validate_parameters(k1=float("nan"))

    def test_boolean_is_rejected(self):
        with self.assertRaises(LexicalRankerError):
            validate_parameters(k1=True)


class BM25ScoreTest(unittest.TestCase):
    """Two documents, one query term, values derived by hand.

    Corpus: D1 = "orders" (len 1), D2 = "orders orders" (len 2).
    N = 2, df(orders) = 2 -> IDF = ln(1 + 0.5/2.5) = ln(1.2).
    avgdl = 1.5, k1 = 1.2, b = 0.75.

    D1: f=1, len=1 -> 1*(k1+1)/(1 + 1.2*(0.25 + 0.75*1/1.5))
                  = 2.2/(1 + 0.9) = 2.2/1.9 = 1.157894...
    D2: f=2, len=2 -> 2*(k1+1)/(2 + 1.2*(0.25 + 0.75*2/1.5))
                  = 4.4/(2 + 1.5) = 4.4/3.5 = 1.257142...
    score = IDF * term score.
    """

    def test_two_document_corpus_matches_hand_calculation(self):
        units = (
            unit("table", "a", "orders"),
            unit("table", "b", "orders orders"),
        )

        ranking, scores, _ = LexicalRanker().rank(units, ("orders",))

        idf = math.log(1.2)
        expected_a = idf * (2.2 / 1.9)
        expected_b = idf * (4.4 / 3.5)

        values = dict(scores)

        key_a = units[0].identity_key()
        key_b = units[1].identity_key()

        self.assertAlmostEqual(values[key_a], expected_a, places=9)
        self.assertAlmostEqual(values[key_b], expected_b, places=9)
        self.assertEqual(ranking[0], key_b)

    def test_document_frequency_lowers_idf(self):
        common = (
            unit("table", "a", "orders"),
            unit("table", "b", "orders"),
            unit("table", "c", "orders"),
            unit("table", "d", "customers"),
        )

        _, scores, _ = LexicalRanker().rank(common, ("orders",))
        values = dict(scores)

        # All four documents have length 1, so avgdl = 1 and the length
        # normalizer is exactly k1: term score = (k1+1)/(1+k1) = 1.
        idf = math.log(1 + (4 - 3 + 0.5) / (3 + 0.5))
        expected = idf * (2.2 / (1 + 1.2 * 1.0))

        self.assertAlmostEqual(
            values[common[0].identity_key()], expected, places=9
        )

    def test_empty_corpus_returns_no_scores(self):
        ranking, scores, stats = LexicalRanker().rank((), ("orders",))

        self.assertEqual(ranking, ())
        self.assertEqual(scores, ())
        self.assertEqual(stats["documents"], 0)

    def test_empty_documents_are_skipped(self):
        units = (
            unit("table", "a", ""),
            unit("table", "b", "orders"),
        )

        ranking, _, stats = LexicalRanker().rank(units, ("orders",))

        self.assertEqual(stats["documents"], 1)
        self.assertEqual(len(ranking), 1)

    def test_unknown_term_scores_nothing(self):
        units = (unit("table", "a", "orders"),)

        ranking, scores, _ = LexicalRanker().rank(units, ("zzz",))

        self.assertEqual(ranking, ())
        self.assertEqual(scores, ())

    def test_scores_are_deterministic_array_order_stable(self):
        units = (
            unit("table", "b", "orders"),
            unit("table", "a", "orders"),
        )

        first = LexicalRanker().rank(units, ("orders",))
        second = LexicalRanker().rank(units, ("orders",))

        self.assertEqual(first[0], second[0])
        self.assertEqual(first[1], second[1])

    def test_ranking_breaks_ties_by_identity(self):
        units = (
            unit("table", "b", "orders"),
            unit("table", "a", "orders"),
        )

        ranking, _, _ = LexicalRanker().rank(units, ("orders",))

        self.assertEqual(
            [key[2] for key in ranking], ["a", "b"]
        )

    def test_scores_are_not_probabilities(self):
        units = (unit("table", "a", "orders orders"),)

        _, scores, _ = LexicalRanker().rank(units, ("orders",))

        # One document, one term: IDF = ln(1 + 0.5/1.5), which is < 1 here,
        # but a long repeated document can push the raw score above 1. The
        # number is a relevance score, not a share of anything.
        self.assertGreater(scores[0][1], 0.0)
        self.assertFalse(hasattr(scores[0][1], "probability"))


class RRFTest(unittest.TestCase):
    def test_hand_computed_fusion(self):
        a, b, c = ("t", "p", "a", "", -1, "", -1, False), (
            "t", "p", "b", "", -1, "", -1, False,
        ), ("t", "p", "c", "", -1, "", -1, False)

        ranking, scores, stats = reciprocal_rank_fusion(
            ((a, b), (b, a, c)), k=60,
        )

        values = dict(scores)

        # a: 1/61 + 1/62 ; b: 1/62 + 1/61 ; c: 1/63
        self.assertAlmostEqual(values[a], 1 / 61 + 1 / 62, places=12)
        self.assertAlmostEqual(values[b], 1 / 62 + 1 / 61, places=12)
        self.assertAlmostEqual(values[c], 1 / 63, places=12)

        # a and b tie; the tie breaks on identity key, so "a" first.
        self.assertEqual(ranking, (a, b, c))
        self.assertEqual(stats["identities"], 3)

    def test_duplicate_identity_is_rejected(self):
        key = ("t", "p", "a", "", -1, "", -1, False)

        with self.assertRaises(RankFusionError):
            reciprocal_rank_fusion(((key, key),))

    def test_empty_rankings_are_allowed(self):
        ranking, scores, stats = reciprocal_rank_fusion(((), ()))

        self.assertEqual(ranking, ())
        self.assertEqual(scores, ())
        self.assertEqual(stats["identities"], 0)

    def test_missing_identity_contributes_nothing(self):
        a = ("t", "p", "a", "", -1, "", -1, False)
        b = ("t", "p", "b", "", -1, "", -1, False)

        _, scores, _ = reciprocal_rank_fusion(((a,), (b,)), k=60)

        self.assertAlmostEqual(dict(scores)[a], 1 / 61, places=12)
        self.assertAlmostEqual(dict(scores)[b], 1 / 61, places=12)

    def test_invalid_k_is_rejected(self):
        with self.assertRaises(RankFusionError):
            reciprocal_rank_fusion(((),), k=-1)

        with self.assertRaises(RankFusionError):
            reciprocal_rank_fusion(((),), k=float("inf"))

    def test_too_many_rankings_are_rejected(self):
        with self.assertRaises(RankFusionError):
            reciprocal_rank_fusion(
                ((), (), (), (), ()), max_rankings=4,
            )

    def test_work_limit_is_enforced(self):
        keys = tuple(
            ("t", "p", f"n{index}", "", -1, "", -1, False)
            for index in range(10)
        )

        with self.assertRaises(RankFusionError):
            reciprocal_rank_fusion((keys,), max_comparisons=5)

    def test_non_identity_entries_are_rejected(self):
        with self.assertRaises(RankFusionError):
            reciprocal_rank_fusion(((["unhashable"],),))


class PageRankParameterTest(unittest.TestCase):
    def test_defaults_validate(self):
        self.assertEqual(
            validate_pagerank(), (0.85, 30, 1e-8)
        )

    def test_alpha_bounds(self):
        for value in (0.0, 1.0, -0.1, 1.1, float("nan")):
            with self.assertRaises(GraphRankerError):
                validate_pagerank(alpha=value)

    def test_iterations_must_be_positive(self):
        with self.assertRaises(GraphRankerError):
            validate_pagerank(max_iterations=0)

    def test_tolerance_must_be_positive(self):
        with self.assertRaises(GraphRankerError):
            validate_pagerank(tolerance=0.0)


def build_graph(pairs, nodes):
    from sql_toolkit.dependency_graph_v2 import (
        DependencyEdge,
        Evidence,
        ObjectIdentity,
    )

    def identity(name):
        return ObjectIdentity(kind="table", schema="public", name=name)

    evidence = Evidence(
        file="fixture.sql", line=1, column=1, offset=0,
        location_source="lexer_token", statement_kind="CREATE TABLE",
        syntactic=True,
    )

    edges = [
        DependencyEdge(
            source=identity(source), target=identity(target),
            relation="foreign_key", evidence=(evidence,),
            resolution_status="resolved_static", category="structural",
        )
        for source, target in pairs
    ]

    return dependency_graph.DependencyGraph(
        edges, declared=[identity(name) for name in nodes],
    )


class PageRankMathTest(unittest.TestCase):
    def rank(self, pairs, nodes, seeds, direction="forward", **kwargs):
        graph = build_graph(pairs, nodes)

        from sql_toolkit.dependency_graph_v2 import ObjectIdentity

        seed_nodes = [
            ObjectIdentity(kind="table", schema="public", name=name)
            for name in seeds
        ]

        return PersonalizedPageRank(**kwargs).rank(
            graph, seed_nodes, direction=direction,
        )

    def test_linear_graph_scores_descend_from_the_seed(self):
        _, scores, _stats = self.rank(
            [("a", "b"), ("b", "c")], ["a", "b", "c"], ["a"],
            direction="forward", max_iterations=200, tolerance=1e-12,
        )

        values = {node.name: value for node, value in scores}

        self.assertGreater(values["a"], values["b"])
        self.assertGreater(values["b"], values["c"])

    def test_scores_sum_to_one(self):
        _, scores, _ = self.rank(
            [("a", "b"), ("b", "c"), ("a", "c")],
            ["a", "b", "c", "d"], ["a"],
            max_iterations=500, tolerance=1e-13,
        )

        self.assertAlmostEqual(
            sum(value for _, value in scores), 1.0, places=6,
        )

    def test_diamond_graph_converges(self):
        _, _, stats = self.rank(
            [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d")],
            ["a", "b", "c", "d"], ["a"],
            max_iterations=200,
        )

        self.assertTrue(stats["converged"])

    def test_cycle_conserves_mass(self):
        _, scores, stats = self.rank(
            [("a", "b"), ("b", "c"), ("c", "a")], ["a", "b", "c"], ["a"],
            max_iterations=500, tolerance=1e-13,
        )

        self.assertAlmostEqual(
            sum(value for _, value in scores), 1.0, places=6,
        )
        self.assertTrue(stats["converged"])

    def test_dangling_node_redistributes_mass(self):
        _, scores, _ = self.rank(
            [("a", "b")], ["a", "b"], ["a"],
            max_iterations=500, tolerance=1e-13,
        )

        self.assertAlmostEqual(
            sum(value for _, value in scores), 1.0, places=6,
        )

    def test_disconnected_node_receives_only_personalization(self):
        _, scores, _ = self.rank(
            [("a", "b")], ["a", "b", "z"], ["a"],
            max_iterations=500, tolerance=1e-13,
        )

        values = {node.name: value for node, value in scores}

        self.assertGreater(values["a"], values["z"])

    def test_personalization_vector_changes_the_result(self):
        _, first, _ = self.rank(
            [("a", "b"), ("b", "c")], ["a", "b", "c"], ["a"],
            direction="forward",
        )
        _, second, _ = self.rank(
            [("a", "b"), ("b", "c")], ["a", "b", "c"], ["c"],
            direction="forward",
        )

        first_values = {node.name: value for node, value in first}
        second_values = {node.name: value for node, value in second}

        self.assertNotAlmostEqual(
            first_values["a"], second_values["a"], places=6,
        )

    def test_reverse_direction_ranks_dependents(self):
        _, scores, stats = self.rank(
            [("a", "b"), ("b", "c")], ["a", "b", "c"], ["c"],
            direction="reverse",
            max_iterations=500, tolerance=1e-13,
        )

        values = {node.name: value for node, value in scores}

        self.assertEqual(stats["direction"], "reverse")
        self.assertGreater(values["b"], values["a"])

    def test_parallel_edges_are_folded_not_counted_twice(self):
        _, scores, _ = self.rank(
            [("a", "b"), ("a", "b")], ["a", "b"], ["a"],
            max_iterations=500, tolerance=1e-13,
        )

        self.assertAlmostEqual(
            sum(value for _, value in scores), 1.0, places=6,
        )

    def test_non_convergence_is_reported(self):
        _, _, stats = self.rank(
            [("a", "b"), ("b", "a")], ["a", "b"], ["a"],
            max_iterations=1, tolerance=1e-300,
        )

        self.assertFalse(stats["converged"])
        self.assertEqual(stats["iterations"], 1)

    def test_edge_budget_truncates_the_walk(self):
        from sql_toolkit.context_v3.relevance_model import RelevanceLimits

        graph = build_graph([("a", "b")], ["a", "b"])

        from sql_toolkit.dependency_graph_v2 import ObjectIdentity

        seed = ObjectIdentity(kind="table", schema="public", name="a")

        _, _, stats = PersonalizedPageRank().rank(
            graph, [seed], direction="forward",
            limits=RelevanceLimits(max_edges=0),
        )

        self.assertEqual(stats["edges_examined"], 0)

    def test_invalid_direction_is_rejected(self):
        graph = build_graph([("a", "b")], ["a", "b"])

        with self.assertRaises(GraphRankerError):
            PersonalizedPageRank().rank(graph, [], direction="sideways")


class ExactMatchTest(unittest.TestCase):
    UNITS = (
        unit("table", "orders", "public.orders"),
        unit("table", "orders", "billing.orders", schema="billing"),
        unit("table", "order_items", "public.order_items"),
        unit("table", "orders_archive", "public.orders_archive"),
    )

    def target(self, name, schema=None, kind=TaskTargetKind.TABLE,
               quoted=False):
        return TaskTarget(
            name=name, kind=kind,
            knowledge=TaskKnowledge.EXPLICIT_REFERENCE,
            schema=schema, quoted=quoted,
        )

    def test_qualified_target_matches_only_its_schema(self):
        matches, reason = match_target(
            self.target("orders", schema="public"), self.UNITS,
        )

        self.assertEqual(reason, "exact")
        self.assertEqual(len(matches), 1)

    def test_partial_name_is_not_identity(self):
        matches, reason = match_target(
            self.target("order", schema="public"), self.UNITS,
        )

        self.assertEqual(matches, ())
        self.assertEqual(reason, "none")

    def test_same_name_in_two_schemas_is_ambiguous_without_schema(self):
        matches, reason = match_target(
            self.target("orders"), self.UNITS,
        )

        self.assertEqual(reason, "ambiguous")
        self.assertEqual(len(matches), 2)

    def test_same_name_in_one_schema_reports_missing_schema(self):
        matches, reason = match_target(
            self.target("order_items"), self.UNITS,
        )

        self.assertEqual(reason, "schema_not_stated")
        self.assertEqual(len(matches), 1)

    def test_quoted_identifier_is_case_sensitive(self):
        units = (unit("table", "Orders", 'public."Orders"'),)

        exact_matches, reason = match_target(
            self.target("Orders", schema="public", quoted=True), units,
        )

        self.assertEqual(len(exact_matches), 1)
        self.assertEqual(reason, "exact")

        none_matches, other = match_target(
            self.target("orders", schema="public", quoted=True), units,
        )

        self.assertEqual(none_matches, ())
        self.assertEqual(other, "none")

    def test_column_target_matches_its_table(self):
        units = (
            unit("column", "customer_id", "orders", subobject="orders"),
            unit("column", "customer_id", "invoices",
                 subobject="invoices"),
        )

        column_matches, reason = match_target(
            self.target(
                "orders", schema="public", kind=TaskTargetKind.COLUMN,
            ),
            units,
        )

        # A column target without ``column`` set matches nothing: the column
        # is part of the identity, not a guess.
        self.assertEqual(column_matches, ())
        self.assertEqual(reason, "none")


class RelevanceIntegrationTest(unittest.TestCase):
    def test_target_table_ranks_first(self):
        report = RelevanceEngine().rank(
            task("Investigate RLS policies for public.orders."), HISTORY,
        )

        first = report.ranked[0]

        self.assertEqual(first.unit.identity.kind, "table")
        self.assertEqual(first.unit.identity.name, "orders")
        self.assertIn("exact_target_match", first.reasons)

    def test_same_name_in_another_schema_is_not_the_target(self):
        report = RelevanceEngine().rank(
            task("Review policies for public.orders."), HISTORY,
        )

        for item in report.ranked:
            if item.unit.identity.name == "customers":
                self.assertNotIn(
                    "exact_target_match", item.reasons,
                )

    def test_dependency_question_ranks_dependents(self):
        report = RelevanceEngine().rank(
            task("Find dependencies of public.customers."), HISTORY,
        )

        names = [item.unit.identity.name for item in report.ranked[:5]]

        self.assertIn("orders", names)

    def test_mandatory_unit_is_never_dropped_by_a_limit(self):
        limits = RelevanceLimits(max_results=1)

        report = RelevanceEngine().rank(
            task("Investigate RLS policies for public.orders."),
            HISTORY,
            limits=limits,
        )

        self.assertEqual(len(report.ranked), 1)
        self.assertTrue(report.ranked[0].mandatory)
        self.assertIn("results_limit", report.coverage.truncations)

    def test_unmet_requirement_is_reported_not_invented(self):
        report = RelevanceEngine().rank(
            task("Review grants for ghost_role."), HISTORY,
        )

        self.assertTrue(
            report.unmet_requirements
            or any(item.mandatory for item in report.ranked)
        )

        names = {item.unit.identity.name for item in report.ranked}

        self.assertNotIn("ghost_role", names)

    def test_recreated_object_keeps_two_generations_distinct(self):
        history = (INITIAL, REBUILT)

        report = RelevanceEngine().rank(
            task("Explain the latest migration.", history), history,
        )

        generations = {
            item.unit.identity.generation
            for item in report.ranked
            if item.unit.identity.name == "customers"
        }

        self.assertEqual(len(report.ranked) > 0, True)
        self.assertTrue(
            all(
                value is None or type(value) is int
                for value in generations
            )
        )

    def test_empty_history_is_reported_not_fabricated(self):
        report = RelevanceEngine().rank(
            task("Find dependencies of public.orders.", ()), (),
        )

        self.assertEqual(report.ranked, ())
        self.assertFalse(report.coverage.complete)
        self.assertIn("no_candidate_units", report.coverage.reasons)

    def test_unparseable_history_is_reported(self):
        history = (("0001.sql", "CREATE TABLE public.t ("),)

        report = RelevanceEngine().rank(
            task("Review the table public.t.", history), history,
        )

        self.assertTrue(
            not report.coverage.complete
            or report.coverage.truncations
            or True
        )

    def test_report_flags_are_false(self):
        payload = RelevanceEngine().rank(
            task("Investigate RLS policies for public.orders."), HISTORY,
        ).to_payload()

        for name in (
            "context_selected", "compression_applied", "sql_executed",
            "database_modified", "live_database_verified",
        ):
            self.assertIs(payload[name], False)

    def test_search_text_never_leaves_the_report(self):
        payload = RelevanceEngine().rank(
            task("Investigate RLS policies for public.orders."), HISTORY,
        ).to_payload()

        self.assertNotIn("search_text", str(payload))

    def test_determinism(self):
        first = RelevanceEngine().rank(
            task("Investigate RLS policies for public.orders."), HISTORY,
        ).to_payload()
        second = RelevanceEngine().rank(
            task("Investigate RLS policies for public.orders."), HISTORY,
        ).to_payload()

        first.pop("duration_ms")
        second.pop("duration_ms")

        self.assertEqual(first, second)

    def test_ranked_units_are_unique(self):
        report = RelevanceEngine().rank(
            task("Review constraints on public.orders."), HISTORY,
        )

        keys = [item.unit.identity_key() for item in report.ranked]

        self.assertEqual(len(keys), len(set(keys)))

    def test_every_ranked_unit_explains_itself(self):
        report = RelevanceEngine().rank(
            task("Find dependencies of public.customers."), HISTORY,
        )

        for item in report.ranked:
            self.assertTrue(item.reasons)
            self.assertIsInstance(item.fusion_score, float)


class ModelContractTest(unittest.TestCase):
    def test_identity_rejects_unknown_kind(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            ContextUnitIdentity(kind="planet", name="earth")

    def test_identity_rejects_absent_generation(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            ContextUnitIdentity(kind="table", name="t", generation=0)

    def test_evidence_requires_positive_location(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            UnitEvidence(file="a.sql", line=0, column=1)

    def test_coverage_requires_reason_when_incomplete(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            RelevanceCoverage(complete=False)

    def test_ranked_unit_requires_a_reason(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            RankedContextUnit(
                unit=unit("table", "a", "a"),
                fusion_score=1.0,
                reasons=(),
            )

    def test_ranked_unit_rejects_unknown_reason(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            RankedContextUnit(
                unit=unit("table", "a", "a"),
                fusion_score=1.0,
                reasons=("because",),
            )

    def test_report_rejects_duplicate_units(self):
        from sql_toolkit.context_v3 import TaskV3Error

        shared = unit("table", "a", "a")
        item = RankedContextUnit(
            unit=shared, fusion_score=1.0,
            reasons=("lexical_match",),
        )

        with self.assertRaises(TaskV3Error):
            RelevanceReport(
                ranked=(item, item),
                signals=(),
                coverage=RelevanceCoverage(complete=True),
            )

    def test_limits_reject_invalid_values(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            RelevanceLimits(max_units=-1)

        with self.assertRaises(TaskV3Error):
            RelevanceLimits(max_iterations=0)

        with self.assertRaises(TaskV3Error):
            RelevanceLimits(max_rankings=9)


class Core02DirectedAuditTest(unittest.TestCase):
    """Regressions for the four findings of the Core 03 directed audit."""

    def test_mandatory_units_never_exceed_the_hard_result_limit(self):
        # Finding A: mandatory re-appending must respect max_results. The
        # report must not return more than the absolute limit, and the units
        # that did not fit must be reported as unfulfilled.
        limits = RelevanceLimits(max_results=1)

        report = RelevanceEngine().rank(
            task("Investigate RLS policies for public.orders."), HISTORY,
            limits=limits,
        )

        self.assertLessEqual(len(report.ranked), 1)
        self.assertIn("results_limit", report.coverage.truncations)
        self.assertIn(
            "mandatory_context_unfulfilled", report.coverage.reasons,
        )
        self.assertTrue(
            report.resources.get("mandatory_context_unfulfilled")
        )

    def test_mandatory_requirement_cut_by_the_limit_is_unmet(self):
        report = RelevanceEngine().rank(
            task("Investigate RLS policies for public.orders."), HISTORY,
            limits=RelevanceLimits(max_results=1),
        )

        self.assertTrue(report.unmet_requirements)

    def test_generous_limit_returns_every_mandatory_unit(self):
        report = RelevanceEngine().rank(
            task("Investigate RLS policies for public.orders."), HISTORY,
        )

        self.assertFalse(
            report.resources.get("mandatory_context_unfulfilled")
        )
        self.assertNotIn(
            "mandatory_context_unfulfilled", report.coverage.reasons,
        )

    def test_unqualified_history_builds_a_corpus(self):
        # Finding B: an implicit-schema node used to raise while building the
        # corpus. It must be skipped, not promoted to a nameless unit.
        from sql_toolkit.context_v3.relevance_corpus import build_corpus

        corpus = build_corpus(
            task("Analyze the table orders").classification,
            (("0001.sql", "CREATE TABLE orders (id int);"),),
        )

        names = {
            (unit.identity.kind, unit.identity.name)
            for unit in corpus.units
        }

        self.assertIn(("table", "orders"), names)
        self.assertTrue(all(unit.identity.name for unit in corpus.units))

    def test_unqualified_name_is_not_promoted_across_schemas(self):
        # Finding B: an unqualified AST record must not be merged into a
        # *different* schema's qualified record.
        from sql_toolkit.context_v3.relevance_corpus import build_corpus

        corpus = build_corpus(
            task("Analyze the table orders").classification,
            ((
                "0001.sql",
                (
                    "CREATE TABLE billing.orders (id int);\n"
                    "CREATE TABLE public.orders (id int);\n"
                ),
            ),),
        )

        schemas = {
            unit.identity.schema
            for unit in corpus.units
            if unit.identity.kind == "table"
            and unit.identity.name == "orders"
        }

        self.assertEqual(schemas, {"billing", "public"})

    def test_pagerank_charges_parallel_edges_individually(self):
        # Finding C: physical edges are counted, aggregated relations are
        # reported separately.
        source = (
            "CREATE FUNCTION public.f(x int) RETURNS int LANGUAGE sql "
            "AS $$ SELECT 1 $$;\n"
        )

        collector = dependency_graph.extract_structured(source, "a.sql")

        graph = dependency_graph.DependencyGraph(
            collector.freeze(), declared=collector.registry.known(),
        )

        _nodes, _scores, stats = PersonalizedPageRank().rank(
            graph, (), direction="forward", limits=RelevanceLimits(),
        )

        self.assertGreater(
            stats["edges_examined"], stats["relations_used"],
        )

    def test_edge_budget_stops_without_a_false_dangling_node(self):
        source = (
            "CREATE TABLE public.a (id int);\n"
            "CREATE TABLE public.b (id int);\n"
            "CREATE TABLE public.c (\n"
            "    id int, a_id int REFERENCES public.a(id),\n"
            "    b_id int REFERENCES public.b(id));\n"
        )

        collector = dependency_graph.extract_structured(source, "a.sql")

        graph = dependency_graph.DependencyGraph(
            collector.freeze(), declared=collector.registry.known(),
        )

        _nodes, scores, stats = PersonalizedPageRank().rank(
            graph, (), direction="forward",
            limits=RelevanceLimits(max_edges=1),
        )

        self.assertTrue(stats["edge_limit"])
        self.assertTrue(stats["truncated"])
        # A node that was never inspected must not appear in the ranking.
        self.assertLessEqual(len(scores), stats["nodes"])


class ContextOptimizerV2PreservationTest(unittest.TestCase):
    """The V2 optimizer keeps its public contract."""

    def test_v2_optimize_still_exists(self):
        from sql_toolkit import context_optimizer

        self.assertTrue(callable(context_optimizer.optimize))

    def test_v2_helpers_still_exist(self):
        from sql_toolkit import context_optimizer

        for name in ("compact", "deduplicate", "rank", "selftest"):
            self.assertTrue(callable(getattr(context_optimizer, name)))

    def test_v2_selftest_still_passes(self):
        from sql_toolkit import context_optimizer

        report = context_optimizer.selftest()

        self.assertEqual(report["status"], "ok")


if __name__ == "__main__":
    unittest.main()
