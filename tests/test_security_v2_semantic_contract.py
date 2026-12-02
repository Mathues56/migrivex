"""Conservative semantic contract regression tests."""

import unittest

from sql_toolkit.security_v2.policy_adapter import (
    PolicyAstAdapter,
)
from sql_toolkit.security_v2.rls_validation import (
    RlsSemanticValidator,
)

TABLE = "CREATE TABLE public.orders (id int);"

ENABLE = (
    "ALTER TABLE public.orders "
    "ENABLE ROW LEVEL SECURITY;"
)

PUBLIC_POLICY = (
    "CREATE POLICY public_access "
    "ON public.orders USING (true);"
)


class SemanticContractTests(unittest.TestCase):

    def analyze(self, source):
        adapter = PolicyAstAdapter()

        ingestion = adapter.ingest(
            source,
            "001.sql",
        )

        report = RlsSemanticValidator(
            adapter
        ).validate("public", "orders")

        return adapter, ingestion, report

    def test_disabled_rls_is_not_effective_access_claim(self):
        _, ingestion, report = self.analyze(TABLE)

        self.assertTrue(ingestion.coverage_complete)

        finding = next(
            finding for finding in report.findings
            if finding.rule_id == "SEC-RLS-001"
        )

        self.assertIn(
            "effective_permissions_not_verified",
            finding.limitations,
        )

        self.assertFalse(
            report.effective_permissions_verified
        )

    def test_public_true_policy_has_combination_limitation(self):
        _, ingestion, report = self.analyze(
            TABLE + ENABLE + PUBLIC_POLICY
        )

        self.assertTrue(ingestion.coverage_complete)

        finding = next(
            finding for finding in report.findings
            if finding.rule_id == "SEC-RLS-004"
        )

        self.assertIn(
            "combined_policy_predicates_not_verified",
            finding.limitations,
        )

        self.assertIn(
            "object_access_privileges_not_verified",
            finding.limitations,
        )

    def test_role_applicability_is_not_claimed(self):
        _, _, report = self.analyze(
            TABLE + ENABLE + PUBLIC_POLICY
        )

        self.assertTrue(report.findings)

        for finding in report.findings:
            self.assertIn(
                "role_applicability_not_verified",
                finding.limitations,
            )

    def test_owner_bypass_behavior_is_not_claimed(self):
        _, _, report = self.analyze(TABLE)

        self.assertTrue(report.findings)

        for finding in report.findings:
            self.assertIn(
                "owner_and_bypass_behavior_not_verified",
                finding.limitations,
            )

    def test_unknown_statement_stops_historical_replay(self):
        adapter, ingestion, report = self.analyze(
            TABLE + "SELECT 1;" + ENABLE
        )

        self.assertFalse(
            ingestion.coverage_complete
        )

        relation = adapter.registry.lookup(
            "public", "orders"
        )

        self.assertFalse(relation.rls_enabled)

        self.assertFalse(report.complete)

        self.assertIn(
            "historical_stream_incomplete",
            report.reasons,
        )

    def test_incomplete_history_not_reported_as_current_risk(self):
        _, _, report = self.analyze(
            TABLE + "SELECT 1;"
        )

        rule_ids = {
            finding.rule_id
            for finding in report.findings
        }

        self.assertIn("SEC-RLS-006", rule_ids)
        self.assertNotIn("SEC-RLS-001", rule_ids)

    def test_later_migration_cannot_restore_unknown_history(self):
        adapter, _, _ = self.analyze(
            TABLE + "SELECT 1;"
        )

        result = adapter.ingest(
            ENABLE,
            "002.sql",
        )

        self.assertFalse(
            result.coverage_complete
        )

        self.assertIn(
            "previous_stream_incomplete",
            result.reasons,
        )

    def test_no_runtime_verification_claims(self):
        for source in (
            TABLE,
            TABLE + ENABLE,
            TABLE + ENABLE + PUBLIC_POLICY,
            TABLE + "SELECT 1;",
        ):
            with self.subTest(source=source):
                _, _, report = self.analyze(source)

                self.assertFalse(
                    report.effective_permissions_verified
                )

                self.assertFalse(
                    report.tenant_isolation_verified
                )

                self.assertFalse(
                    report.live_database_verified
                )

                self.assertFalse(
                    report.sql_executed
                )

                self.assertFalse(
                    report.database_modified
                )


if __name__ == "__main__":
    unittest.main()
