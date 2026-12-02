"""Supabase declaration review and coverage tests."""

import unittest

from sql_toolkit.security_v2.limits import (
    ResourceBudget,
    SecurityLimits,
)
from sql_toolkit.security_v2.model import (
    EnvironmentProfile,
    Severity,
)
from sql_toolkit.security_v2.object_adapter import (
    ObjectSecurityAstAdapter,
)
from sql_toolkit.security_v2.state import SecurityStateRegistry
from sql_toolkit.security_v2.supabase_context import (
    SupabaseContext,
)
from sql_toolkit.security_v2.supabase_security import (
    SupabaseReviewLimits,
    SupabaseSecurityEngine,
)

MANAGED = EnvironmentProfile.SUPABASE_MANAGED
SELF_HOSTED = EnvironmentProfile.SUPABASE_SELF_HOSTED

TABLE = (
    "CREATE TABLE public.example (id bigint);"
)

STORAGE = (
    "CREATE TABLE storage.objects (id bigint);"
)

REALTIME = (
    "CREATE TABLE realtime.messages (id bigint);"
)


class SupabaseContextTests(unittest.TestCase):

    def test_default_environment_unknown(self):
        context = SupabaseContext()

        self.assertFalse(context.is_supabase)

    def test_managed_profile(self):
        self.assertTrue(
            SupabaseContext(MANAGED).is_supabase
        )

    def test_self_hosted_profile(self):
        self.assertTrue(
            SupabaseContext(SELF_HOSTED).is_supabase
        )

    def test_postgresql_profile(self):
        context = SupabaseContext(
            EnvironmentProfile.POSTGRESQL
        )

        self.assertFalse(context.is_supabase)

    def test_no_implicit_public_exposure(self):
        context = SupabaseContext(MANAGED)

        self.assertIsNone(
            context.schema_exposed("public")
        )

    def test_explicit_schema_configuration(self):
        context = SupabaseContext(
            MANAGED, True, ("public",)
        )

        self.assertTrue(
            context.schema_exposed("public")
        )

        self.assertFalse(
            context.schema_exposed("private")
        )

    def test_disabled_api(self):
        context = SupabaseContext(
            MANAGED, False, ("public",)
        )

        self.assertFalse(
            context.schema_exposed("public")
        )

    def test_unknown_api_state(self):
        context = SupabaseContext(
            MANAGED, None, ("public",)
        )

        self.assertIsNone(
            context.schema_exposed("public")
        )

    def test_empty_exposed_schema_list(self):
        context = SupabaseContext(
            MANAGED, True, ()
        )

        self.assertFalse(
            context.schema_exposed("public")
        )

    def test_schema_case_preserved(self):
        context = SupabaseContext(
            MANAGED, True, ("Public",)
        )

        self.assertTrue(
            context.schema_exposed("Public")
        )

        self.assertFalse(
            context.schema_exposed("public")
        )

    def test_invalid_api_type(self):
        with self.assertRaises(ValueError):
            SupabaseContext(MANAGED, "true")

    def test_duplicate_schema_rejected(self):
        with self.assertRaises(ValueError):
            SupabaseContext(
                MANAGED, True, ("public", "public")
            )

    def test_empty_schema_rejected(self):
        with self.assertRaises(ValueError):
            SupabaseContext(MANAGED, True, ("",))

    def test_mutable_schema_list_rejected(self):
        with self.assertRaises(ValueError):
            SupabaseContext(MANAGED, True, ["public"])

    def test_configuration_not_verified(self):
        context = SupabaseContext(MANAGED)

        self.assertFalse(
            context.accounting()["environment_verified"]
        )


class SupabaseSecurityTests(unittest.TestCase):

    def setUp(self):
        self.adapter = ObjectSecurityAstAdapter()

        self.context = SupabaseContext(
            MANAGED, True, ("public",)
        )

    def ingest(self, source):
        return self.adapter.ingest(
            source, "supabase_fixture.sql"
        )

    def review(self, context=None, limits=None):
        engine = SupabaseSecurityEngine(
            self.adapter,
            self.context if context is None else context,
        )

        return engine.review(limits)

    @staticmethod
    def rules(report):
        return {
            finding.rule_id
            for finding in report.findings
        }

    def test_unknown_environment_is_inconclusive(self):
        self.ingest(TABLE)

        report = self.review(
            SupabaseContext()
        )

        self.assertFalse(report.complete)
        self.assertEqual(report.findings, ())

    def test_explicit_api_schema_review(self):
        self.ingest(TABLE)

        self.assertIn(
            "SEC-API-001",
            self.rules(self.review()),
        )

    def test_unknown_api_state_preserved(self):
        self.ingest(TABLE)

        report = self.review(
            SupabaseContext(MANAGED)
        )

        self.assertNotIn(
            "SEC-API-001",
            self.rules(report),
        )

        self.assertIn(
            "api_state_unknown",
            report.reasons,
        )

    def test_disabled_api_no_api_diagnostic(self):
        self.ingest(TABLE)

        report = self.review(
            SupabaseContext(MANAGED, False)
        )

        self.assertNotIn(
            "SEC-API-001",
            self.rules(report),
        )

    def test_nonexposed_schema(self):
        self.ingest(TABLE)

        report = self.review(
            SupabaseContext(
                MANAGED, True, ("other",)
            )
        )

        self.assertNotIn(
            "SEC-API-001",
            self.rules(report),
        )

    def test_rls_enabled(self):
        self.ingest(
            TABLE
            + "ALTER TABLE public.example "
            "ENABLE ROW LEVEL SECURITY;"
        )

        self.assertNotIn(
            "SEC-API-001",
            self.rules(self.review()),
        )

    def test_storage_review(self):
        self.ingest(STORAGE)

        self.assertIn(
            "SEC-STORAGE-001",
            self.rules(self.review()),
        )

    def test_storage_policy_review(self):
        self.ingest(
            STORAGE
            + "CREATE POLICY sample "
            "ON storage.objects USING (false);"
        )

        self.assertIn(
            "SEC-STORAGE-002",
            self.rules(self.review()),
        )

    def test_realtime_review(self):
        self.ingest(REALTIME)

        self.assertIn(
            "SEC-RT-001",
            self.rules(self.review()),
        )

    def test_realtime_policy_review(self):
        self.ingest(
            REALTIME
            + "CREATE POLICY sample "
            "ON realtime.messages USING (false);"
        )

        self.assertIn(
            "SEC-RT-002",
            self.rules(self.review()),
        )

    def test_storage_independent_from_api(self):
        self.ingest(STORAGE)

        report = self.review(
            SupabaseContext(MANAGED, False)
        )

        self.assertIn(
            "SEC-STORAGE-001",
            self.rules(report),
        )

    def test_realtime_independent_from_api(self):
        self.ingest(REALTIME)

        report = self.review(
            SupabaseContext(MANAGED, False)
        )

        self.assertIn(
            "SEC-RT-001",
            self.rules(report),
        )

    def test_managed_schema_review(self):
        self.ingest(STORAGE)

        self.assertIn(
            "SEC-MANAGED-001",
            self.rules(self.review()),
        )

    def test_managed_function_review(self):
        self.ingest(
            "CREATE FUNCTION auth.example() "
            "RETURNS integer LANGUAGE sql "
            "AS 'SELECT 1';"
        )

        self.assertIn(
            "SEC-MANAGED-002",
            self.rules(self.review()),
        )

    def test_managed_privilege_review(self):
        self.ingest(
            STORAGE
            + "REVOKE SELECT ON storage.objects "
            "FROM PUBLIC;"
        )

        self.assertIn(
            "SEC-MANAGED-003",
            self.rules(self.review()),
        )

    def test_platform_role_review(self):
        self.ingest(
            "CREATE ROLE authenticated NOLOGIN;"
        )

        self.assertIn(
            "SEC-ROLE-001",
            self.rules(self.review()),
        )

    def test_unrelated_role(self):
        self.ingest(
            "CREATE ROLE example_reader;"
        )

        self.assertNotIn(
            "SEC-ROLE-001",
            self.rules(self.review()),
        )

    def test_tenant_isolation_inconclusive(self):
        self.ingest(
            TABLE
            + "CREATE POLICY sample "
            "ON public.example USING (false);"
        )

        report = self.review()

        self.assertIn(
            "SEC-TENANT-001",
            self.rules(report),
        )

        self.assertFalse(
            report.tenant_isolation_verified
        )

    def test_dropped_policy_excluded(self):
        self.ingest(
            STORAGE
            + "CREATE POLICY sample "
            "ON storage.objects USING (false);"
            "DROP POLICY sample ON storage.objects;"
        )

        self.assertNotIn(
            "SEC-STORAGE-002",
            self.rules(self.review()),
        )

    def test_old_table_generation_excluded(self):
        self.ingest(
            STORAGE
            + "CREATE POLICY sample "
            "ON storage.objects USING (false);"
            "DROP TABLE storage.objects;"
            + STORAGE
        )

        self.assertNotIn(
            "SEC-STORAGE-002",
            self.rules(self.review()),
        )

    def test_unknown_runtime_configuration(self):
        self.ingest(TABLE)

        report = self.review()

        self.assertFalse(report.complete)

        self.assertIn(
            "tenant_model_not_verified",
            report.reasons,
        )

    def test_incomplete_history(self):
        self.ingest(
            TABLE
            + "ALTER TABLE public.example "
            "RENAME TO other;"
        )

        report = self.review()

        self.assertEqual(report.findings, ())

        self.assertIn(
            "historical_stream_incomplete",
            report.reasons,
        )

    def test_zero_examination_budget(self):
        self.ingest(TABLE)

        report = self.review(
            limits=SupabaseReviewLimits(
                max_examined=0
            )
        )

        self.assertEqual(report.examined, 0)
        self.assertEqual(report.findings, ())

        self.assertIn(
            "supabase_examination_limit",
            report.reasons,
        )

    def test_zero_finding_budget(self):
        self.ingest(TABLE)

        report = self.review(
            limits=SupabaseReviewLimits(
                max_findings=0
            )
        )

        self.assertEqual(report.findings, ())

        self.assertIn(
            "supabase_finding_limit",
            report.reasons,
        )

    def test_shared_resource_budget(self):
        budget = ResourceBudget(
            SecurityLimits(max_findings=0)
        )

        self.adapter = ObjectSecurityAstAdapter(
            SecurityStateRegistry(budget)
        )

        self.ingest(TABLE)

        report = self.review()

        self.assertEqual(report.findings, ())
        self.assertIn("findings_limit", report.reasons)

    def test_evidence_preserved(self):
        self.ingest(
            "-- Example declaration\n" + TABLE
        )

        finding = self.review().findings[0]

        self.assertEqual(
            finding.evidence[0].line, 2
        )

        self.assertEqual(
            finding.evidence[0].file,
            "supabase_fixture.sql",
        )

    def test_no_critical_security_claim(self):
        self.ingest(TABLE + STORAGE + REALTIME)

        for finding in self.review().findings:
            self.assertNotEqual(
                finding.severity,
                Severity.CRITICAL,
            )

    def test_no_live_verification_claim(self):
        self.ingest(TABLE)

        report = self.review()

        for key in (
            "environment_verified",
            "api_configuration_verified",
            "effective_permissions_verified",
            "tenant_isolation_verified",
            "storage_authorization_verified",
            "realtime_authorization_verified",
            "live_database_verified",
            "sql_executed",
            "database_modified",
        ):
            self.assertFalse(getattr(report, key))

    def test_invalid_review_limit(self):
        with self.assertRaises(ValueError):
            SupabaseReviewLimits(max_examined=-1)

    def test_self_hosted_review(self):
        self.ingest(TABLE)

        report = self.review(
            SupabaseContext(
                SELF_HOSTED, True, ("public",)
            )
        )

        self.assertIn(
            "SEC-API-001",
            self.rules(report),
        )


if __name__ == "__main__":
    unittest.main()
