"""Policy AST integration tests."""

import unittest

from sql_toolkit.security_v2.authorization import PrincipalKind
from sql_toolkit.security_v2.limits import (
    ResourceBudget,
    SecurityLimits,
)
from sql_toolkit.security_v2.policy_adapter import (
    PolicyAstAdapter,
)
from sql_toolkit.security_v2.rls import (
    ExpressionKind,
    PolicyCommand,
    PolicyMode,
)
from sql_toolkit.security_v2.state import SecurityStateRegistry

BASE = (
    "CREATE TABLE public.example "
    "(id bigint, organization_id bigint);"
)

POLICY = (
    "CREATE POLICY example_read "
    "ON public.example FOR SELECT USING (false);"
)


class PolicyAdapterTests(unittest.TestCase):

    def setUp(self):
        self.adapter = PolicyAstAdapter()

    def ingest(self, source):
        return self.adapter.ingest(
            source, "fixture.sql"
        )

    def policy(self):
        return self.adapter.current_policy(
            "public", "example", "example_read"
        )

    def test_create_policy(self):
        report = self.ingest(BASE + POLICY)

        self.assertTrue(report.coverage_complete)
        self.assertIsNotNone(self.policy())

    def test_select_command(self):
        self.ingest(BASE + POLICY)

        self.assertEqual(
            self.policy().command,
            PolicyCommand.SELECT,
        )

    def test_default_permissive_mode(self):
        self.ingest(BASE + POLICY)

        self.assertEqual(
            self.policy().mode,
            PolicyMode.PERMISSIVE,
        )

    def test_restrictive_mode(self):
        report = self.ingest(
            BASE
            + "CREATE POLICY example_read "
            "ON public.example AS RESTRICTIVE "
            "FOR SELECT USING (false);"
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.policy().mode,
            PolicyMode.RESTRICTIVE,
        )

    def test_default_public(self):
        self.ingest(BASE + POLICY)

        self.assertEqual(
            self.policy().principals[0].kind,
            PrincipalKind.PUBLIC,
        )

    def test_named_role(self):
        report = self.ingest(
            BASE
            + "CREATE POLICY example_read "
            "ON public.example FOR SELECT "
            "TO authenticated USING (false);"
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.policy().principals[0].name,
            "authenticated",
        )

    def test_multiple_roles(self):
        report = self.ingest(
            BASE
            + "CREATE POLICY example_read "
            "ON public.example FOR SELECT "
            "TO reader, member USING (false);"
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            tuple(
                item.name
                for item in self.policy().principals
            ),
            ("reader", "member"),
        )

    def test_true_using(self):
        self.ingest(
            BASE
            + "CREATE POLICY example_read "
            "ON public.example USING (true);"
        )

        self.assertEqual(
            self.policy().using,
            ExpressionKind.CONSTANT_TRUE,
        )

    def test_false_using(self):
        self.ingest(BASE + POLICY)

        self.assertEqual(
            self.policy().using,
            ExpressionKind.CONSTANT_FALSE,
        )

    def test_null_using(self):
        self.ingest(
            BASE
            + "CREATE POLICY example_read "
            "ON public.example USING (NULL);"
        )

        self.assertEqual(
            self.policy().using,
            ExpressionKind.CONSTANT_NULL,
        )

    def test_complex_expression_stays_unknown(self):
        self.ingest(
            BASE
            + "CREATE POLICY example_read "
            "ON public.example "
            "USING (organization_id = 10);"
        )

        self.assertEqual(
            self.policy().using,
            ExpressionKind.UNCLASSIFIED,
        )

    def test_with_check_expression(self):
        report = self.ingest(
            BASE
            + "CREATE POLICY example_read "
            "ON public.example FOR INSERT "
            "WITH CHECK (false);"
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.policy().with_check,
            ExpressionKind.CONSTANT_FALSE,
        )

        self.assertEqual(
            self.policy().using,
            ExpressionKind.ABSENT,
        )

    def test_alter_using(self):
        report = self.ingest(
            BASE + POLICY
            + "ALTER POLICY example_read "
            "ON public.example USING (true);"
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.policy().using,
            ExpressionKind.CONSTANT_TRUE,
        )

        self.assertEqual(
            self.policy().command,
            PolicyCommand.SELECT,
        )

    def test_alter_principals(self):
        report = self.ingest(
            BASE + POLICY
            + "ALTER POLICY example_read "
            "ON public.example TO reader;"
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.policy().principals[0].name,
            "reader",
        )

        self.assertEqual(
            self.policy().using,
            ExpressionKind.CONSTANT_FALSE,
        )

    def test_drop_policy(self):
        report = self.ingest(
            BASE + POLICY
            + "DROP POLICY example_read "
            "ON public.example;"
        )

        self.assertTrue(report.coverage_complete)
        self.assertIsNone(self.policy())

    def test_policy_recreation_generation(self):
        report = self.ingest(
            BASE + POLICY
            + "DROP POLICY example_read "
            "ON public.example;"
            + POLICY
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.policy().identity.generation,
            2,
        )

    def test_table_drop_hides_old_policy(self):
        self.ingest(
            BASE + POLICY
            + "DROP TABLE public.example;"
        )

        self.assertIsNone(self.policy())

    def test_recreated_table_does_not_inherit_policy(self):
        report = self.ingest(
            BASE + POLICY
            + "DROP TABLE public.example;"
            + BASE
        )

        self.assertTrue(report.coverage_complete)
        self.assertIsNone(self.policy())

    def test_new_table_generation_has_new_policy(self):
        report = self.ingest(
            BASE + POLICY
            + "DROP TABLE public.example;"
            + BASE + POLICY
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.policy().identity.relation.generation,
            2,
        )

    def test_unknown_table(self):
        report = self.ingest(POLICY)

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.policies.active_count, 0)

    def test_unqualified_table(self):
        report = self.ingest(
            BASE
            + "CREATE POLICY example_read "
            "ON example USING (false);"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.policies.active_count, 0)

    def test_unknown_policy_alter(self):
        report = self.ingest(
            BASE
            + "ALTER POLICY missing "
            "ON public.example USING (true);"
        )

        self.assertFalse(report.coverage_complete)

    def test_duplicate_policy_conflict(self):
        report = self.ingest(
            BASE + POLICY + POLICY
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.policies.history_count, 1)

    def test_transaction_blocks_policy_mutation(self):
        report = self.ingest(
            "BEGIN;" + BASE + POLICY + "ROLLBACK;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.policies.active_count, 0)

    def test_policy_budget(self):
        budget = ResourceBudget(
            SecurityLimits(max_policies=0)
        )

        self.adapter = PolicyAstAdapter(
            SecurityStateRegistry(budget)
        )

        report = self.ingest(BASE + POLICY)

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.policies.active_count, 0)

    def test_expression_budget(self):
        budget = ResourceBudget(
            SecurityLimits(max_expression_nodes=0)
        )

        self.adapter = PolicyAstAdapter(
            SecurityStateRegistry(budget)
        )

        report = self.ingest(BASE + POLICY)

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.policies.active_count, 0)

    def test_preserves_source_evidence(self):
        self.ingest(BASE + "\n" + POLICY)

        self.assertEqual(
            self.policy().evidence.line,
            2,
        )

        self.assertEqual(
            self.policy().evidence.statement_type,
            "CreatePolicyStmt",
        )

    def test_previous_authorization_features(self):
        report = self.ingest(
            "CREATE ROLE reader;"
            + BASE
            + "GRANT SELECT ON public.example TO reader;"
            + POLICY
        )

        self.assertTrue(report.coverage_complete)
        self.assertEqual(self.adapter.privileges.count, 1)
        self.assertIsNotNone(self.policy())

    def test_rls_and_policy_state_are_independent(self):
        report = self.ingest(BASE + POLICY)

        self.assertTrue(report.coverage_complete)

        relation = self.adapter.registry.lookup(
            "public", "example"
        )

        self.assertFalse(relation.rls_enabled)
        self.assertIsNotNone(self.policy())

    def test_no_security_verification_claim(self):
        self.ingest(BASE + POLICY)

        result = self.adapter.accounting()

        for key in (
            "policy_effectiveness_verified",
            "policy_role_applicability_verified",
            "tenant_isolation_verified",
            "expression_execution",
            "sql_executed",
            "database_modified",
        ):
            self.assertFalse(result[key])


if __name__ == "__main__":
    unittest.main()
