"""Evidence-based RLS diagnostic tests."""

import unittest

from sql_toolkit.security_v2.limits import (
    ResourceBudget,
    SecurityLimits,
)
from sql_toolkit.security_v2.model import (
    FindingKind,
    Severity,
)
from sql_toolkit.security_v2.policy_adapter import PolicyAstAdapter
from sql_toolkit.security_v2.rls_validation import (
    RlsSemanticValidator,
    ValidationLimits,
)
from sql_toolkit.security_v2.state import SecurityStateRegistry

TABLE = "CREATE TABLE public.example (id bigint);"

ENABLED = (
    TABLE
    + "ALTER TABLE public.example "
    "ENABLE ROW LEVEL SECURITY;"
)

TRUE_POLICY = (
    "CREATE POLICY example_read "
    "ON public.example USING (true);"
)

FALSE_POLICY = (
    "CREATE POLICY example_read "
    "ON public.example USING (false);"
)


class RlsValidationTests(unittest.TestCase):

    def setUp(self):
        self.adapter = PolicyAstAdapter()
        self.validator = RlsSemanticValidator(
            self.adapter
        )

    def ingest(self, source):
        return self.adapter.ingest(
            source, "validation.sql"
        )

    def validate(self, limits=None):
        return self.validator.validate(
            "public",
            "example",
            limits,
        )

    @staticmethod
    def rules(report):
        return {
            finding.rule_id
            for finding in report.findings
        }

    def test_disabled_rls(self):
        self.ingest(TABLE)

        report = self.validate()

        self.assertIn(
            "SEC-RLS-001",
            self.rules(report),
        )

    def test_disabled_rls_is_not_proven_exposure(self):
        self.ingest(TABLE)

        finding = self.validate().findings[0]

        self.assertEqual(
            finding.kind,
            FindingKind.POTENTIAL_RISK,
        )

        self.assertEqual(
            finding.severity,
            Severity.MEDIUM,
        )

    def test_enabled_without_policies(self):
        self.ingest(ENABLED)

        self.assertIn(
            "SEC-RLS-002",
            self.rules(self.validate()),
        )

    def test_no_policy_is_observation(self):
        self.ingest(ENABLED)

        finding = self.validate().findings[0]

        self.assertEqual(
            finding.kind,
            FindingKind.OBSERVATION,
        )

    def test_policies_without_enabled_rls(self):
        self.ingest(TABLE + TRUE_POLICY)

        report = self.validate()

        self.assertIn(
            "SEC-RLS-003",
            self.rules(report),
        )

    def test_public_true_policy(self):
        self.ingest(ENABLED + TRUE_POLICY)

        self.assertIn(
            "SEC-RLS-004",
            self.rules(self.validate()),
        )

    def test_public_false_policy(self):
        self.ingest(ENABLED + FALSE_POLICY)

        self.assertNotIn(
            "SEC-RLS-004",
            self.rules(self.validate()),
        )

    def test_named_role_not_public(self):
        self.ingest(
            ENABLED
            + "CREATE POLICY example_read "
            "ON public.example TO reader "
            "USING (true);"
        )

        self.assertNotIn(
            "SEC-RLS-004",
            self.rules(self.validate()),
        )

    def test_restrictive_true_not_permissive_risk(self):
        self.ingest(
            ENABLED
            + "CREATE POLICY example_read "
            "ON public.example AS RESTRICTIVE "
            "USING (true);"
        )

        rules = self.rules(self.validate())

        self.assertNotIn("SEC-RLS-004", rules)
        self.assertIn("SEC-RLS-007", rules)

    def test_mixed_modes(self):
        self.ingest(
            ENABLED + FALSE_POLICY
            + "CREATE POLICY restriction "
            "ON public.example AS RESTRICTIVE "
            "USING (false);"
        )

        self.assertNotIn(
            "SEC-RLS-007",
            self.rules(self.validate()),
        )

    def test_unclassified_expression(self):
        self.ingest(
            ENABLED
            + "CREATE POLICY example_read "
            "ON public.example USING (id = 10);"
        )

        report = self.validate()

        self.assertIn(
            "SEC-RLS-005",
            self.rules(report),
        )

        self.assertFalse(report.complete)

    def test_incomplete_stream(self):
        self.ingest(
            ENABLED
            + "ALTER TABLE public.example "
            "RENAME TO archive;"
        )

        report = self.validate()

        self.assertFalse(report.complete)

        self.assertEqual(
            self.rules(report),
            {"SEC-RLS-006"},
        )

    def test_unknown_relation(self):
        report = self.validate()

        self.assertFalse(report.complete)
        self.assertEqual(report.findings, ())

        self.assertIn(
            "relation_unknown",
            report.reasons,
        )

    def test_dropped_policy_excluded(self):
        self.ingest(
            ENABLED + TRUE_POLICY
            + "DROP POLICY example_read "
            "ON public.example;"
        )

        rules = self.rules(self.validate())

        self.assertNotIn("SEC-RLS-004", rules)
        self.assertIn("SEC-RLS-002", rules)

    def test_old_table_generation_excluded(self):
        self.ingest(
            ENABLED + TRUE_POLICY
            + "DROP TABLE public.example;"
            + ENABLED
        )

        self.assertEqual(
            self.rules(self.validate()),
            {"SEC-RLS-002"},
        )

    def test_evidence_location(self):
        self.ingest(
            ENABLED + "\n" + TRUE_POLICY
        )

        finding = self.validate().findings[0]

        self.assertEqual(
            finding.evidence[0].file,
            "validation.sql",
        )

        self.assertEqual(
            finding.evidence[0].line,
            2,
        )

    def test_examination_limit(self):
        self.ingest(
            ENABLED + TRUE_POLICY
        )

        report = self.validate(
            ValidationLimits(max_examined=0)
        )

        self.assertFalse(report.complete)
        self.assertEqual(report.examined, 0)

    def test_result_limit(self):
        self.ingest(
            TABLE + TRUE_POLICY
        )

        report = self.validate(
            ValidationLimits(max_findings=1)
        )

        self.assertEqual(len(report.findings), 1)
        self.assertFalse(report.complete)

        self.assertIn(
            "validation_finding_limit",
            report.reasons,
        )

    def test_shared_finding_budget(self):
        budget = ResourceBudget(
            SecurityLimits(max_findings=0)
        )

        self.adapter = PolicyAstAdapter(
            SecurityStateRegistry(budget)
        )

        self.validator = RlsSemanticValidator(
            self.adapter
        )

        self.ingest(TABLE)

        report = self.validate()

        self.assertFalse(report.complete)
        self.assertEqual(report.findings, ())

    def test_invalid_validation_limit(self):
        with self.assertRaises(ValueError):
            ValidationLimits(max_examined=-1)

    def test_no_live_verification_claim(self):
        self.ingest(ENABLED + FALSE_POLICY)

        report = self.validate()

        self.assertFalse(
            report.effective_permissions_verified
        )

        self.assertFalse(
            report.tenant_isolation_verified
        )

        self.assertFalse(report.live_database_verified)
        self.assertFalse(report.sql_executed)
        self.assertFalse(report.database_modified)

    def test_true_with_check(self):
        self.ingest(
            ENABLED
            + "CREATE POLICY example_insert "
            "ON public.example FOR INSERT "
            "WITH CHECK (true);"
        )

        self.assertIn(
            "SEC-RLS-004",
            self.rules(self.validate()),
        )

    def test_findings_include_limitations(self):
        self.ingest(TABLE)

        finding = self.validate().findings[0]

        self.assertIn(
            "effective_permissions_not_verified",
            finding.limitations,
        )

    def test_no_critical_claim_from_disabled_rls(self):
        self.ingest(TABLE)

        for finding in self.validate().findings:
            self.assertNotEqual(
                finding.severity,
                Severity.CRITICAL,
            )


if __name__ == "__main__":
    unittest.main()
