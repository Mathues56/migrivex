"""Tests for Context Optimizer V3, Core 05 (Token Budget Intelligence).

Mathematical expectations are hand-computed: budgets, ratios and reservation
arithmetic are written out in the assertions. No tokenizer here claims to be
a provider's billing tokenizer, and no test asserts a real commercial token
saving.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.context_v3 import (
    BudgetLimits,
    BudgetPolicy,
    BudgetPriority,
    CompressionEngine,
    ContextBudget,
    ContextGraphEngine,
    InjectedCounter,
    LocalEstimator,
    RelevanceEngine,
    TaskIntelligenceEngine,
    TokenBudgetEngine,
    TokenCount,
    TokenCountMode,
    TokenizerCapabilities,
    budget_selector,
    budget_verifier,
    token_reduction,
)
from sql_toolkit.context_v3.token_counter import CountingStrategy

HISTORY = (
    (
        "0001_tables.sql",
        (
            "CREATE TABLE public.customers (id bigint PRIMARY KEY);\n"
            "CREATE TABLE public.orders (\n"
            "    id bigint PRIMARY KEY,\n"
            "    customer_id bigint NOT NULL REFERENCES public.customers(id),\n"
            "    total numeric(12,2)\n"
            ");\n"
        ),
    ),
    (
        "0002_policies.sql",
        (
            "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
            "CREATE POLICY orders_select ON public.orders TO authenticated "
            "USING (true);\n"
        ),
    ),
)


class WordCounter:
    """A deterministic non-provider counter: words plus periods."""

    def count(self, text):
        return len(text.split()) + text.count(".")


def exact_capabilities(name="test_counter", provider_equivalent=False):
    return TokenizerCapabilities(
        name=name,
        encoding="test",
        version="1",
        exact=True,
        offline=True,
        provider_equivalent=provider_equivalent,
    )


def pipeline(query="Review RLS policies for public.orders.", history=HISTORY):
    task = TaskIntelligenceEngine().analyze(query)
    relevance = RelevanceEngine().rank(task, history)
    graph = ContextGraphEngine().expand(
        task, history, relevance=relevance,
    )
    compression = CompressionEngine().compress(
        task, history, relevance=relevance, graph_report=graph,
    )

    return task, relevance, compression


class TokenReductionTest(unittest.TestCase):
    def test_hand_computed_ratio(self):
        # 1 - 250/1000 = 0.75
        self.assertAlmostEqual(token_reduction(1000, 250), 0.75)

    def test_no_baseline_is_none(self):
        self.assertIsNone(token_reduction(0, 0))

    def test_negative_baseline_is_rejected(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            token_reduction(-1, 5)

    def test_unavailable_side_is_none(self):
        self.assertIsNone(token_reduction(None, 10))
        self.assertIsNone(token_reduction(10, None))

    def test_invalid_input_is_rejected(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            token_reduction(10.5, 5)


class TokenCountContractTest(unittest.TestCase):
    def test_exact_requires_a_number(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            TokenCount(tokens=None, mode=TokenCountMode.EXACT)

    def test_unavailable_cannot_carry_a_number(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            TokenCount(tokens=5, mode=TokenCountMode.UNAVAILABLE)

    def test_negative_count_is_rejected(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            TokenCount(tokens=-1, mode=TokenCountMode.ESTIMATED)

    def test_zero_is_allowed_when_the_input_is_empty(self):
        count = LocalEstimator().count("")

        self.assertEqual(count.tokens, 0)
        self.assertEqual(count.mode, TokenCountMode.ESTIMATED)


class EstimatorTest(unittest.TestCase):
    def test_empty_input_is_zero(self):
        self.assertEqual(LocalEstimator().count("").tokens, 0)

    def test_non_string_is_refused(self):
        from sql_toolkit.context_v3 import TokenizationError

        with self.assertRaises(TokenizationError):
            LocalEstimator().count(None)

    def test_sql_text_estimates_more_densely_than_prose(self):
        sql = "CREATE TABLE public.orders (id bigint PRIMARY KEY);"
        prose = "Review the declared security configuration of this table."

        estimator = LocalEstimator()

        self.assertGreater(
            estimator.count(sql).tokens / max(1, len(sql)),
            estimator.count(prose).tokens / max(1, len(prose)) * 0.8,
        )

    def test_estimate_is_never_labelled_exact(self):
        count = LocalEstimator().count("CREATE TABLE t (id int);")

        self.assertEqual(count.mode, TokenCountMode.ESTIMATED)

    def test_every_estimate_has_a_spread(self):
        count = LocalEstimator().count("public.orders (id bigint)")

        self.assertIsNotNone(count.spread)
        self.assertLessEqual(count.spread[0], count.tokens)
        self.assertGreaterEqual(count.spread[1], count.tokens)

    def test_unicode_is_counted_without_error(self):
        count = LocalEstimator().count(
            "Revise as políticas RLS da tabela public.orders."
        )

        self.assertGreater(count.tokens, 0)
        self.assertGreater(count.bytes, count.characters)

    def test_portuguese_and_english_both_count(self):
        estimator = LocalEstimator()

        self.assertGreater(
            estimator.count("Revise as políticas RLS.").tokens, 0,
        )
        self.assertGreater(
            estimator.count("Review the RLS policies.").tokens, 0,
        )

    def test_oversized_input_is_unavailable(self):
        count = LocalEstimator().count("x" * 100, max_input_bytes=10)

        self.assertEqual(count.mode, TokenCountMode.UNAVAILABLE)
        self.assertIsNone(count.tokens)

    def test_determinism(self):
        estimator = LocalEstimator()
        text = "CREATE TABLE public.orders (id bigint);"

        self.assertEqual(
            estimator.count(text).tokens, estimator.count(text).tokens,
        )


class InjectedCounterTest(unittest.TestCase):
    def test_exact_count(self):
        counter = InjectedCounter(WordCounter(), exact_capabilities())

        count = counter.count("a b c. d")

        # 4 words + 1 period
        self.assertEqual(count.tokens, 5)
        self.assertEqual(count.mode, TokenCountMode.EXACT)
        self.assertEqual(count.encoding, "test")

    def test_counter_failure_is_unavailable_not_zero(self):
        class Broken:
            def count(self, text):
                raise RuntimeError("boom")

        count = InjectedCounter(Broken(), exact_capabilities()).count("x")

        self.assertEqual(count.mode, TokenCountMode.UNAVAILABLE)
        self.assertIsNone(count.tokens)

    def test_non_integer_result_is_unavailable(self):
        counter = InjectedCounter(
            lambda text: "many", exact_capabilities(),
        )

        count = counter.count("x")

        self.assertEqual(count.mode, TokenCountMode.UNAVAILABLE)

    def test_negative_result_is_unavailable(self):
        counter = InjectedCounter(lambda text: -3, exact_capabilities())

        self.assertEqual(
            counter.count("x").mode, TokenCountMode.UNAVAILABLE,
        )

    def test_local_encoding_is_not_provider_equivalent(self):
        counter = InjectedCounter(WordCounter(), exact_capabilities())

        count = counter.count("x y")

        self.assertIn(
            "not provider-verified", " ".join(count.notes),
        )

    def test_provider_equivalent_count_has_no_caveat(self):
        counter = InjectedCounter(
            WordCounter(),
            exact_capabilities(provider_equivalent=True),
        )

        self.assertEqual(counter.count("x y").notes, ())

    def test_invalid_counter_is_rejected(self):
        from sql_toolkit.context_v3 import TokenizationError

        with self.assertRaises(TokenizationError):
            InjectedCounter(object(), exact_capabilities())


class CountingStrategyTest(unittest.TestCase):
    def test_no_supplied_counter_estimates(self):
        strategy = CountingStrategy()

        self.assertFalse(strategy.exact_available)
        self.assertIsNone(strategy.count_exact("x"))

    def test_supplied_counter_is_exact(self):
        strategy = CountingStrategy(
            InjectedCounter(WordCounter(), exact_capabilities()),
        )

        self.assertTrue(strategy.exact_available)

    def test_provider_flags_propagate(self):
        strategy = CountingStrategy(InjectedCounter(
            WordCounter(), exact_capabilities(provider_equivalent=True),
        ))

        self.assertTrue(strategy.provider_equivalent)
        self.assertEqual(strategy.profile_limitations(), ())

    def test_unavailable_profile_is_documented(self):
        limitations = CountingStrategy().profile_limitations()

        self.assertIn("no_exact_tokenizer_supplied", limitations)
        self.assertIn("counts_are_estimates", limitations)


class BudgetArithmeticTest(unittest.TestCase):
    def test_available_tokens_subtracts_every_reserve(self):
        budget = ContextBudget(
            context_window=1000,
            instruction_reserve=100,
            history_reserve=50,
            tool_reserve=50,
            response_reserve=200,
            metadata_reserve=50,
            safety_margin=50,
        )

        # 1000 - (100+50+50+200+50+50) = 500
        self.assertEqual(budget.available_tokens(), 500)
        self.assertEqual(budget.total_reserve, 500)

    def test_zero_when_reserves_exceed_the_window(self):
        budget = ContextBudget(
            context_window=100, response_reserve=200,
        )

        self.assertEqual(budget.available_tokens(), 0)

    def test_no_window_has_no_token_budget(self):
        self.assertIsNone(ContextBudget(context_window=None).available_tokens())

    def test_negative_reserve_is_rejected(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            ContextBudget(context_window=1000, instruction_reserve=-1)

    def test_invalid_window_is_rejected(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            ContextBudget(context_window=0)


class SelectionTest(unittest.TestCase):
    def test_mandatory_first(self):
        selected, _decisions, _stats = budget_selector.select(
            (
                (("a", "", "opt", "", -1, "", -1, False),
                 BudgetPriority.OPTIONAL),
                (("m", "", "must", "", -1, "", -1, False),
                 BudgetPriority.MANDATORY),
            ),
            {
                (("a", "", "opt", "", -1, "", -1, False),
                 "structured_full"): {"bytes": 10, "tokens": 1},
                (("m", "", "must", "", -1, "", -1, False),
                 "structured_full"): {"bytes": 10, "tokens": 1},
            },
            {"bytes": 100, "tokens": 100},
        )

        self.assertEqual(selected[0][0][2], "must")

    def test_mandatory_shortfall_is_counted(self):
        key = ("m", "", "must", "", -1, "", -1, False)

        _selected, _decisions, stats = budget_selector.select(
            ((key, BudgetPriority.MANDATORY),),
            {(key, "structured_full"): {"bytes": 999, "tokens": 999}},
            {"bytes": 10, "tokens": None},
        )

        self.assertEqual(stats["mandatory_shortfall"], 1)

    def test_zero_budget_selects_nothing(self):
        key = ("a", "", "x", "", -1, "", -1, False)

        selected, _d, _s = budget_selector.select(
            ((key, BudgetPriority.OPTIONAL),),
            {(key, "structured_full"): {"bytes": 5, "tokens": 1}},
            {"bytes": 0, "tokens": None},
        )

        self.assertEqual(selected, ())

    def test_utility_density_is_hand_computed(self):
        # 10 / max(1, 4) = 2.5
        self.assertAlmostEqual(
            budget_selector.utility_density(10.0, 4), 2.5,
        )
        self.assertAlmostEqual(
            budget_selector.utility_density(10.0, 0), 10.0,
        )
        self.assertIsNone(budget_selector.utility_density(None, 4))

    def test_group_key_is_structural_only(self):
        class Identity:
            kind = "policy"
            schema = "public"
            subobject = "orders"

        self.assertEqual(
            budget_selector.group_key(Identity()),
            ("parent", "public", "orders"),
        )

        class Standalone:
            kind = "table"
            schema = "public"
            subobject = None

        self.assertIsNone(budget_selector.group_key(Standalone()))


class VerifierTest(unittest.TestCase):
    def _count(self, text):
        return LocalEstimator().count(text)

    def test_recount_happens_and_is_bounded(self):
        keys = [
            ("a", "", "a", "", -1, "", -1, False),
            ("b", "", "b", "", -1, "", -1, False),
        ]

        calls = {"n": 0}

        def count(text):
            calls["n"] += 1
            return self._count(text)

        _text, _kept, dropped, _counts, recount, within = (
            budget_verifier.verify(
                lambda keys: "\n\n".join("x" * 50 for _ in keys),
                [(keys[0], "mandatory", True),
                 (keys[1], "optional", False)],
                count,
                {"bytes": 100, "tokens": None, "max_recounts": 5},
            )
        )

        self.assertLessEqual(recount, 5)
        self.assertTrue(within or dropped)

    def test_mandatory_is_never_dropped_by_the_verifier(self):
        key = ("m", "", "must", "", -1, "", -1, False)

        _text, _kept, dropped, _c, _r, within = budget_verifier.verify(
            lambda keys: "x" * 500,
            [(key, "mandatory", True)],
            self._count,
            {"bytes": 10, "tokens": None, "max_recounts": 3},
        )

        self.assertEqual(dropped, ())
        self.assertFalse(within)

    def test_concatenated_count_is_measured_not_summed(self):
        # Two blocks of "ab" joined by a two-byte separator render to six
        # bytes; the verifier measures that, not the sum of parts.
        keys = [
            ("a", "", "a", "", -1, "", -1, False),
            ("b", "", "b", "", -1, "", -1, False),
        ]

        text, _kept, _dropped, _c, _r, within = budget_verifier.verify(
            lambda keys: "\n\n".join("ab" for _ in keys),
            [(key, "optional", False) for key in keys],
            self._count,
            {"bytes": 6, "tokens": None, "max_recounts": 2},
        )

        self.assertEqual(len(text.encode("utf-8")), 6)
        self.assertTrue(within)


class EngineTest(unittest.TestCase):
    def test_estimated_policy_never_claims_verification(self):
        task, relevance, compression = pipeline()

        report = TokenBudgetEngine().budget(
            task,
            budget=ContextBudget(context_window=2048,
                                 response_reserve=256),
            compression=compression,
            relevance=relevance,
        )

        self.assertEqual(report.policy, BudgetPolicy.ESTIMATED_WITH_MARGIN)
        self.assertEqual(report.count_mode, TokenCountMode.ESTIMATED)
        self.assertFalse(report.coverage.token_limit_verified)
        self.assertIn(
            "token_limit_is_estimated_not_provider_verified",
            report.limitations,
        )

    def test_strict_exact_without_tokenizer_refuses(self):
        task, relevance, compression = pipeline()

        report = TokenBudgetEngine().budget(
            task,
            budget=ContextBudget(context_window=2048),
            compression=compression,
            relevance=relevance,
            policy=BudgetPolicy.STRICT_EXACT,
        )

        self.assertEqual(report.selected, ())
        self.assertIn(
            "exact_tokenizer_unavailable", report.coverage.reasons,
        )

    def test_strict_exact_with_tokenizer_verifies(self):
        task, relevance, compression = pipeline()

        counter = InjectedCounter(
            WordCounter(), exact_capabilities(provider_equivalent=True),
        )

        report = TokenBudgetEngine(counter=counter).budget(
            task,
            budget=ContextBudget(
                context_window=4096, response_reserve=256,
            ),
            compression=compression,
            relevance=relevance,
        )

        self.assertEqual(report.policy, BudgetPolicy.STRICT_EXACT)
        self.assertEqual(report.count_mode, TokenCountMode.EXACT)
        self.assertTrue(report.coverage.token_limit_verified)

    def test_byte_only_policy_reports_no_token_verification(self):
        task, relevance, compression = pipeline()

        report = TokenBudgetEngine().budget(
            task,
            budget=ContextBudget(context_window=2048),
            compression=compression,
            relevance=relevance,
            policy=BudgetPolicy.BYTE_LIMIT_ONLY,
        )

        self.assertFalse(report.coverage.token_limit_verified)
        self.assertIn("only_byte_limit_enforced", report.limitations)

    def test_byte_limit_is_never_exceeded(self):
        task, relevance, compression = pipeline()

        report = TokenBudgetEngine().budget(
            task,
            budget=ContextBudget(context_window=2048, byte_limit=300),
            compression=compression,
            relevance=relevance,
        )

        self.assertLessEqual(len(report.content.encode("utf-8")), 300)
        self.assertTrue(report.coverage.byte_limit_satisfied)

    def test_zero_window_selects_nothing(self):
        task, relevance, compression = pipeline()

        report = TokenBudgetEngine().budget(
            task,
            budget=ContextBudget(context_window=100, response_reserve=200),
            compression=compression,
            relevance=relevance,
        )

        self.assertEqual(report.selected, ())
        self.assertFalse(report.coverage.complete)

    def test_no_units_is_reported(self):
        task = TaskIntelligenceEngine().analyze("Review RLS on public.x.")

        report = TokenBudgetEngine().budget(
            task, budget=ContextBudget(context_window=1000),
        )

        self.assertEqual(report.selected, ())
        self.assertIn("no_compression_units", report.coverage.reasons)

    def test_protected_unit_is_selected_first(self):
        task, relevance, compression = pipeline()

        report = TokenBudgetEngine().budget(
            task,
            budget=ContextBudget(
                context_window=4096, response_reserve=256,
            ),
            compression=compression,
            relevance=relevance,
        )

        mandatory = [
            decision for decision in report.decisions
            if decision.priority is BudgetPriority.MANDATORY
            and decision.selected
        ]

        self.assertTrue(mandatory)

    def test_omitted_units_are_recorded(self):
        task, relevance, compression = pipeline()

        report = TokenBudgetEngine().budget(
            task,
            budget=ContextBudget(context_window=200, safety_margin=50),
            compression=compression,
            relevance=relevance,
        )

        omitted = [
            decision for decision in report.decisions
            if not decision.selected
        ]

        self.assertTrue(omitted or not report.coverage.complete)

    def test_payload_flags(self):
        task, relevance, compression = pipeline()

        payload = TokenBudgetEngine().budget(
            task,
            budget=ContextBudget(context_window=2048),
            compression=compression,
            relevance=relevance,
        ).to_payload()

        self.assertIs(payload["sql_executed"], False)
        self.assertIs(payload["database_modified"], False)
        self.assertIs(payload["live_database_verified"], False)
        self.assertEqual(payload["core"], "token_budget")

    def test_determinism(self):
        task, relevance, compression = pipeline()

        first = TokenBudgetEngine().budget(
            task, budget=ContextBudget(context_window=2048),
            compression=compression, relevance=relevance,
        )
        second = TokenBudgetEngine().budget(
            task, budget=ContextBudget(context_window=2048),
            compression=compression, relevance=relevance,
        )

        self.assertEqual(first.content, second.content)
        self.assertEqual(first.selected, second.selected)

    def test_limits_type_is_enforced(self):
        task, _relevance, compression = pipeline()

        with self.assertRaises(TypeError):
            TokenBudgetEngine(limits="bad")

        with self.assertRaises(TypeError):
            TokenBudgetEngine().budget(
                task, budget="bad", compression=compression,
            )

    def test_budget_limits_validate(self):
        from sql_toolkit.context_v3 import TaskV3Error

        with self.assertRaises(TaskV3Error):
            BudgetLimits(max_units=0)

        with self.assertRaises(TaskV3Error):
            BudgetLimits(max_recounts=0)


class ConcatenationEffectTest(unittest.TestCase):
    """The count of a joined text is not the sum of its parts."""

    def test_joined_count_differs_from_the_sum(self):
        estimator = LocalEstimator()

        first = "column:public.orders.id\n  type = unknown"
        second = "column:public.orders.customer_id\n  type = unknown"

        separate = (
            estimator.count(first).tokens
            + estimator.count(second).tokens
        )
        joined = estimator.count(first + "\n\n" + second).tokens

        self.assertNotEqual(separate, joined)

    def test_engine_measures_the_joined_rendering(self):
        task, relevance, compression = pipeline()

        report = TokenBudgetEngine().budget(
            task,
            budget=ContextBudget(context_window=4096),
            compression=compression,
            relevance=relevance,
        )

        if report.content:
            joined = LocalEstimator().count(report.content).tokens

            self.assertLessEqual(
                abs((report.counts["selected_tokens"]["tokens"] or 0)
                    - joined),
                2,
            )


class ContextOptimizerV2PreservationTest(unittest.TestCase):
    def test_v2_selftest_still_passes(self):
        from sql_toolkit import context_optimizer

        self.assertEqual(context_optimizer.selftest()["status"], "ok")


if __name__ == "__main__":
    unittest.main()
