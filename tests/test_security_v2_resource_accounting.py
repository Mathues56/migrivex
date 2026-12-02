"""Resource separation and bounded accounting tests."""

import unittest

from sql_toolkit.security_v2.change_engine import (
    SecurityChangeEngine,
)
from sql_toolkit.security_v2.limits import (
    ResourceBudget,
    SecurityLimits,
)
from sql_toolkit.security_v2.object_adapter import (
    ObjectSecurityAstAdapter,
)
from sql_toolkit.security_v2.object_rules import (
    ObjectSecurityValidator,
)
from sql_toolkit.security_v2.rls_validation import (
    RlsSemanticValidator,
)
from sql_toolkit.security_v2.validation_engine import (
    SecurityValidationEngine,
)
from sql_toolkit.security_v2.validation_model import (
    MigrationSource,
    ValidationOptions,
)

TABLE = "CREATE TABLE public.orders (id int);"


class ResourceAccountingTests(unittest.TestCase):

    def make_adapter(self):
        adapter = ObjectSecurityAstAdapter()

        report = adapter.ingest(
            TABLE,
            "001.sql",
        )

        self.assertTrue(report.coverage_complete)

        return adapter

    def test_ingestion_budget_unchanged(self):
        adapter = self.make_adapter()

        before = adapter.budget.snapshot()

        diagnostic = ResourceBudget()

        RlsSemanticValidator(
            adapter,
            diagnostic_budget=diagnostic,
        ).validate("public", "orders")

        self.assertEqual(
            adapter.budget.snapshot(),
            before,
        )

        self.assertGreater(
            diagnostic.used["findings"],
            0,
        )

    def test_diagnostic_limit_is_not_ingestion_failure(self):
        adapter = self.make_adapter()

        diagnostic = ResourceBudget(
            SecurityLimits(max_findings=0)
        )

        report = RlsSemanticValidator(
            adapter,
            diagnostic_budget=diagnostic,
        ).validate("public", "orders")

        self.assertFalse(report.complete)

        self.assertTrue(adapter.budget.complete)

        self.assertIn(
            "findings_limit",
            report.reasons,
        )

        self.assertNotIn(
            "historical_stream_incomplete",
            report.reasons,
        )

    def test_later_object_validator_not_misclassified(self):
        adapter = self.make_adapter()

        diagnostic = ResourceBudget(
            SecurityLimits(max_findings=0)
        )

        diagnostic.reserve("findings")

        report = ObjectSecurityValidator(
            adapter,
            diagnostic_budget=diagnostic,
        ).validate()

        self.assertNotIn(
            "historical_stream_incomplete",
            report.reasons,
        )

    def test_later_change_validator_not_misclassified(self):
        adapter = self.make_adapter()

        diagnostic = ResourceBudget(
            SecurityLimits(max_findings=0)
        )

        diagnostic.reserve("findings")

        report = SecurityChangeEngine(
            adapter,
            diagnostic_budget=diagnostic,
        ).review()

        self.assertNotIn(
            "historical_stream_incomplete",
            report.reasons,
        )

    def test_shared_diagnostic_limit(self):
        adapter = self.make_adapter()

        diagnostic = ResourceBudget(
            SecurityLimits(max_findings=1)
        )

        validator = RlsSemanticValidator(
            adapter,
            diagnostic_budget=diagnostic,
        )

        first = validator.validate(
            "public", "orders"
        )

        second = validator.validate(
            "public", "orders"
        )

        self.assertEqual(
            len(first.findings) + len(second.findings),
            1,
        )

        self.assertEqual(
            diagnostic.used["findings"],
            1,
        )

        self.assertTrue(adapter.budget.complete)

    def test_diagnostic_evidence_limit_is_atomic(self):
        adapter = self.make_adapter()

        diagnostic = ResourceBudget(
            SecurityLimits(max_evidence=0)
        )

        report = RlsSemanticValidator(
            adapter,
            diagnostic_budget=diagnostic,
        ).validate("public", "orders")

        self.assertFalse(report.complete)

        self.assertEqual(
            diagnostic.used["findings"],
            0,
        )

        self.assertEqual(
            diagnostic.used["evidence"],
            0,
        )

    def test_engine_work_bound(self):
        for limit in (0, 1, 2, 5, 100):
            with self.subTest(limit=limit):
                engine = SecurityValidationEngine(
                    options=ValidationOptions(
                        max_analysis_work=limit
                    )
                )

                result = engine.review((
                    MigrationSource(
                        "001.sql",
                        TABLE,
                    ),
                ))

                self.assertLessEqual(
                    result.coverage.analysis_work_reserved,
                    limit,
                )

    def test_engine_ingestion_coverage_preserved(self):
        engine = SecurityValidationEngine(
            security_limits=SecurityLimits(
                max_findings=0
            )
        )

        result = engine.review((
            MigrationSource(
                "001.sql",
                TABLE,
            ),
        ))

        self.assertEqual(
            result.coverage.files_analyzed,
            1,
        )

        self.assertEqual(
            result.coverage.statements_applied,
            1,
        )

        self.assertNotIn(
            "historical_stream_incomplete",
            result.coverage.reasons,
        )

    def test_true_ingestion_failure_remains_visible(self):
        adapter = ObjectSecurityAstAdapter()

        adapter.ingest(
            "SELECT 1;",
            "001.sql",
        )

        report = RlsSemanticValidator(
            adapter,
            diagnostic_budget=ResourceBudget(),
        ).validate("public", "orders")

        self.assertFalse(report.complete)

    def test_reviews_have_independent_budgets(self):
        engine = SecurityValidationEngine()

        sources = (
            MigrationSource(
                "001.sql",
                TABLE,
            ),
        )

        first = engine.review(sources)
        second = engine.review(sources)

        self.assertEqual(
            first.coverage,
            second.coverage,
        )

        self.assertEqual(
            first.response,
            second.response,
        )


if __name__ == "__main__":
    unittest.main()
