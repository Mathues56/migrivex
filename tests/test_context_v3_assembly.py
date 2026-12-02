"""Tests for Context Optimizer V3, Core 08 (Context Assembly + integration)."""

import tempfile
import unittest
from pathlib import Path

from sql_toolkit.context_v3 import (
    ContextOptimizerV3,
    ContextOptions,
    ContextStatus,
    ContractError,
    SectionKind,
    build_document,
    validate_document,
)
from sql_toolkit.context_v3.limits import TaskV3Error

POSITIVE_SQL = (
    "CREATE TABLE public.customers (id bigint PRIMARY KEY);\n"
    "CREATE TABLE public.orders (\n"
    "    id bigint PRIMARY KEY,\n"
    "    customer_id bigint REFERENCES public.customers(id),\n"
    "    owner_id bigint\n"
    ");\n"
    "CREATE ROLE authenticated;\n"
    "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
    "CREATE POLICY p ON public.orders TO authenticated "
    "USING (owner_id = 1);\n"
)

MISSING_SQL = (
    "CREATE TABLE public.orders (id bigint PRIMARY KEY, owner_id bigint);\n"
    "CREATE POLICY p ON public.orders USING (owner_id = 1);\n"
)

POSITIVE_RLS = (("0001.sql", POSITIVE_SQL),)

MISSING_RLS = (("0001.sql", MISSING_SQL),)


def optimize(history, query, **options):
    return ContextOptimizerV3().optimize(
        history, query,
        options=ContextOptions(**options) if options else None,
    )


class IntegrationTest(unittest.TestCase):
    def test_runs_all_cores_and_completes(self):
        result = optimize(
            POSITIVE_RLS, "Review RLS policies for public.orders.",
            token_budget=4096,
        )

        self.assertEqual(result.status, ContextStatus.COMPLETE_WITHIN_MODEL)

        stages = {d.stage for d in result.decisions}
        for stage in (
            "task", "ranking", "expansion", "compression", "budget",
            "evidence", "recovery", "assembly",
        ):
            self.assertIn(stage, stages)

    def test_text_request(self):
        result = optimize(POSITIVE_RLS, "Review RLS policies for public.orders.")

        kinds = {s.kind for s in result.sections}
        self.assertIn(SectionKind.TASK, kinds)
        self.assertIn(SectionKind.STRUCTURAL, kinds)

    def test_structured_request(self):
        request = {
            "intent": "rls_review",
            "targets": [
                {"kind": "table", "schema": "public", "name": "orders"},
            ],
        }
        result = optimize(POSITIVE_RLS, request)

        kinds = [s.kind for s in result.sections]
        self.assertIn(SectionKind.TASK, kinds)

    def test_missing_rls_is_partial_and_reported(self):
        result = optimize(MISSING_RLS, "Review RLS policies for public.orders.")

        self.assertEqual(result.status, ContextStatus.PARTIAL)

        unmet = result.section(SectionKind.UNMET)

        self.assertIsNotNone(unmet)

        statuses = dict(result.requirements)

        self.assertEqual(
            statuses.get("TASK-RLS-STATE"), "unsatisfied",
        )

    def test_mandatory_requirement_recall_positive_fixture(self):
        result = optimize(
            POSITIVE_RLS, "Review RLS policies for public.orders.",
        )

        mandatory = dict(result.requirements)

        for key in (
            "TASK-RLS-TABLE-DEFINITION", "TASK-RLS-STATE",
            "TASK-RLS-POLICIES",
        ):
            self.assertTrue(
                mandatory[key].startswith("satisfied"),
                f"{key} should be satisfied in a positive fixture",
            )

    def test_qualified_identities(self):
        result = optimize(
            POSITIVE_RLS, "Review RLS policies for public.orders.",
        )

        structural = result.section(SectionKind.STRUCTURAL)

        self.assertTrue(any(
            "orders" in item for item in structural.items
        ))


class CoverageAndStatusTest(unittest.TestCase):
    def test_complete_coverage_has_no_reason(self):
        result = optimize(
            POSITIVE_RLS, "Review RLS policies for public.orders.",
        )

        if result.coverage.complete:
            self.assertEqual(result.coverage.reasons, ())

    def test_partial_coverage_has_reason(self):
        result = optimize(MISSING_RLS, "Review RLS policies for public.orders.")

        self.assertFalse(result.coverage.complete)
        self.assertTrue(result.coverage.reasons)

    def test_no_sql_claim(self):
        result = optimize(POSITIVE_RLS, "Review RLS policies for public.orders.")
        document = build_document(result, query="x")

        self.assertFalse(document["sql_executed"])
        self.assertFalse(document["database_modified"])
        self.assertFalse(document["live_database_verified"])


class DocumentTest(unittest.TestCase):
    def _document(self, **options):
        text, document = ContextOptimizerV3().optimize_document(
            POSITIVE_RLS, "Review RLS policies for public.orders.",
            options=ContextOptions(**options) if options else None,
        )

        return text, document

    def test_document_is_valid(self):
        _text, document = self._document()

        self.assertEqual(validate_document(document), [])

    def test_document_serializes_within_limit(self):
        text, _document = self._document(max_output_bytes=20000)

        self.assertLessEqual(len(text.encode("utf-8")), 20000)

    def test_deterministic_output(self):
        first, _ = self._document()
        second, _ = self._document()

        self.assertEqual(first, second)

    def test_estimate_never_claims_exact(self):
        _text, document = self._document()

        budget = document["budget"]

        self.assertEqual(budget["count_mode"], "estimated")
        self.assertIsNone(budget["exact_tokens"])
        self.assertFalse(budget["token_limit_verified"])

    def test_requirements_split(self):
        _text, document = self._document()

        self.assertTrue(document["requirements"]["satisfied"])

    def test_reduced_document_stays_valid(self):
        _text, document = ContextOptimizerV3().optimize_document(
            POSITIVE_RLS, "Review RLS policies for public.orders.",
            options=ContextOptions(max_output_bytes=3000),
        )

        self.assertEqual(validate_document(document), [])
        self.assertIn("response_reduced_to_fit", document["limitations"])

    def test_minimal_impossible_raises(self):
        with self.assertRaises(ContractError):
            ContextOptimizerV3().optimize_document(
                POSITIVE_RLS, "Review RLS policies for public.orders.",
                options=ContextOptions(max_output_bytes=300),
            )


class ContractValidationTest(unittest.TestCase):
    def _valid(self):
        _text, document = ContextOptimizerV3().optimize_document(
            POSITIVE_RLS, "Review RLS policies for public.orders.",
        )

        return document

    def test_missing_key_detected(self):
        document = self._valid()
        document.pop("coverage")

        self.assertIn("missing:coverage", validate_document(document))

    def test_estimate_as_exact_detected(self):
        document = self._valid()
        document["budget"]["count_mode"] = "estimated"
        document["budget"]["exact_tokens"] = 10

        self.assertIn(
            "budget:estimate_as_exact", validate_document(document),
        )

    def test_false_complete_with_reason_detected(self):
        document = self._valid()
        document["coverage"] = {"complete": True, "reasons": ["x"]}

        self.assertIn(
            "coverage:complete_with_reason", validate_document(document),
        )

    def test_live_claim_detected(self):
        document = self._valid()
        document["live_database_verified"] = True

        self.assertIn(
            "flag:live_database_verified", validate_document(document),
        )


class TokenizerTest(unittest.TestCase):
    def test_exact_without_tokenizer_is_unavailable(self):
        result = optimize(
            POSITIVE_RLS, "Review RLS policies for public.orders.",
            count_mode="exact",
        )

        self.assertEqual(result.status, ContextStatus.TOKENIZER_UNAVAILABLE)

    def test_exact_with_tokenizer_succeeds(self):
        from sql_toolkit.context_v3 import (
            InjectedCounter,
            TokenizerCapabilities,
        )

        class Counter:
            def count(self, text):
                return len(text.split())

        injected = InjectedCounter(
            Counter(),
            TokenizerCapabilities(
                name="test", encoding="utf-8", version="1", exact=True,
            ),
        )

        result = ContextOptimizerV3().optimize(
            POSITIVE_RLS, "Review RLS policies for public.orders.",
            options=ContextOptions(count_mode="exact", token_budget=4096),
            tokenizer=injected,
        )

        self.assertNotEqual(
            result.status, ContextStatus.TOKENIZER_UNAVAILABLE,
        )


class BudgetTest(unittest.TestCase):
    def test_tight_budget_is_partial_not_over(self):
        result = optimize(
            POSITIVE_RLS, "Review RLS policies for public.orders.",
            token_budget=256,
        )

        self.assertIn(
            result.status,
            (ContextStatus.PARTIAL, ContextStatus.COMPLETE_WITHIN_MODEL),
        )

    def test_resources_are_reported(self):
        result = optimize(POSITIVE_RLS, "Review RLS policies for public.orders.")

        self.assertIn("token_budget", result.resources)
        self.assertIn("budget", result.resources)


class CacheEquivalenceTest(unittest.TestCase):
    def test_cold_and_warm_sections_equal(self):
        with tempfile.TemporaryDirectory() as tmp:
            options = ContextOptions(
                token_budget=4096, use_cache=True, cache_root=tmp,
            )

            engine = ContextOptimizerV3()

            cold = engine.optimize(
                POSITIVE_RLS, "Review RLS policies for public.orders.",
                options=options,
            )
            warm = engine.optimize(
                POSITIVE_RLS, "Review RLS policies for public.orders.",
                options=options,
            )

            self.assertFalse(cold.metadata.cache_used)
            self.assertTrue(warm.metadata.cache_used)

            self.assertEqual(
                [s.items for s in cold.sections],
                [s.items for s in warm.sections],
            )
            self.assertEqual(cold.requirements, warm.requirements)
            self.assertEqual(
                cold.coverage.reasons, warm.coverage.reasons,
            )

    def test_cache_failure_is_reported_not_fatal(self):
        options = ContextOptions(
            token_budget=4096, use_cache=True,
            cache_root="\x00invalid\x00",
        )

        result = ContextOptimizerV3().optimize(
            POSITIVE_RLS, "Review RLS policies for public.orders.",
            options=options,
        )

        self.assertIn(
            result.status,
            (ContextStatus.COMPLETE_WITHIN_MODEL, ContextStatus.PARTIAL),
        )


class ProjectDirectoryTest(unittest.TestCase):
    def test_directory_project_is_loaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            migrations = Path(tmp) / "migrations"
            migrations.mkdir()
            (migrations / "0001.sql").write_text(
                "CREATE TABLE public.orders (id bigint PRIMARY KEY);\n",
                encoding="utf-8",
            )

            result = ContextOptimizerV3().optimize(
                tmp, "Review the table public.orders.",
            )

            self.assertEqual(result.metadata.files, 1)

    def test_symlink_migration_is_skipped_by_resolver(self):
        with tempfile.TemporaryDirectory() as tmp:
            migrations = Path(tmp) / "migrations"
            migrations.mkdir()
            real = Path(tmp) / "real.sql"
            real.write_text("CREATE TABLE public.t (id int);", encoding="utf-8")

            try:
                (migrations / "0001.sql").symlink_to(real)
            except (OSError, NotImplementedError):
                self.skipTest("symlink unsupported")

            result = ContextOptimizerV3().optimize(
                tmp, "Review the table public.t.",
            )

            self.assertEqual(result.metadata.files, 0)


class InvalidRequestTest(unittest.TestCase):
    def test_empty_query_rejected(self):
        with self.assertRaises((ValueError, TaskV3Error)):
            optimize(POSITIVE_RLS, "")


if __name__ == "__main__":
    unittest.main()
