"""Integration tests for authorization AST declarations."""

import unittest

from sql_toolkit.security_v2.authorization import PrincipalKind
from sql_toolkit.security_v2.authorization_adapter import (
    AuthorizationAstAdapter,
)
from sql_toolkit.security_v2.limits import (
    ResourceBudget,
    SecurityLimits,
)
from sql_toolkit.security_v2.privileges import PrivilegeAction
from sql_toolkit.security_v2.state import SecurityStateRegistry

BASE = (
    "CREATE ROLE example_reader NOLOGIN;"
    "CREATE TABLE public.example (id bigint, name text);"
)


class AuthorizationAdapterTests(unittest.TestCase):

    def setUp(self):
        self.adapter = AuthorizationAstAdapter()

    def ingest(self, source):
        return self.adapter.ingest(source, "fixture.sql")

    def test_create_role(self):
        report = self.ingest(
            "CREATE ROLE example_reader NOLOGIN;"
        )

        self.assertTrue(report.coverage_complete)

        role = self.adapter.authorization.lookup_role(
            "example_reader"
        )

        self.assertIs(role.attributes.can_login, False)

    def test_create_user(self):
        report = self.ingest("CREATE USER example_reader;")

        self.assertTrue(report.coverage_complete)
        self.assertEqual(
            self.adapter.authorization.active_role_count,
            1,
        )

    def test_role_attribute_unknown(self):
        self.ingest("CREATE ROLE example_reader;")

        role = self.adapter.authorization.lookup_role(
            "example_reader"
        )

        self.assertIsNone(role.attributes.inherit)

    def test_alter_role(self):
        report = self.ingest(
            "CREATE ROLE example_reader INHERIT;"
            "ALTER ROLE example_reader NOINHERIT;"
        )

        self.assertTrue(report.coverage_complete)

        role = self.adapter.authorization.lookup_role(
            "example_reader"
        )

        self.assertIs(role.attributes.inherit, False)

    def test_drop_role(self):
        report = self.ingest(
            "CREATE ROLE example_reader;"
            "DROP ROLE example_reader;"
        )

        self.assertTrue(report.coverage_complete)

        self.assertIsNone(
            self.adapter.authorization.lookup_role(
                "example_reader"
            )
        )

    def test_role_recreation(self):
        self.ingest(
            "CREATE ROLE example_reader;"
            "DROP ROLE example_reader;"
            "CREATE ROLE example_reader;"
        )

        role = self.adapter.authorization.lookup_role(
            "example_reader"
        )

        self.assertEqual(role.identity.generation, 2)

    def test_quoted_role(self):
        self.ingest('CREATE ROLE "Example.Reader";')

        role = self.adapter.authorization.lookup_role(
            "Example.Reader"
        )

        self.assertEqual(
            role.identity.name,
            "Example.Reader",
        )

    def test_membership(self):
        report = self.ingest(
            "CREATE ROLE example_reader;"
            "CREATE ROLE example_member;"
            "GRANT example_reader TO example_member;"
        )

        self.assertTrue(report.coverage_complete)

        history = (
            self.adapter.authorization.membership_history()
        )

        self.assertEqual(len(history), 1)
        self.assertTrue(history[0].is_grant)

    def test_membership_revocation(self):
        report = self.ingest(
            "CREATE ROLE example_reader;"
            "CREATE ROLE example_member;"
            "GRANT example_reader TO example_member;"
            "REVOKE example_reader FROM example_member;"
        )

        self.assertTrue(report.coverage_complete)

        history = (
            self.adapter.authorization.membership_history()
        )

        self.assertEqual(len(history), 2)
        self.assertFalse(history[-1].is_grant)

    def test_unresolved_membership(self):
        report = self.ingest(
            "CREATE ROLE example_reader;"
            "GRANT example_reader TO missing_role;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(
            self.adapter.authorization.membership_count,
            0,
        )

    def test_table_grant(self):
        report = self.ingest(
            BASE
            + "GRANT SELECT ON TABLE public.example "
            "TO example_reader;"
        )

        self.assertTrue(report.coverage_complete)

        declaration = self.adapter.privileges.history()[0]

        self.assertEqual(declaration.operation, "SELECT")
        self.assertEqual(
            declaration.action,
            PrivilegeAction.GRANT,
        )

        self.assertEqual(
            declaration.target.generation,
            1,
        )

    def test_column_privilege(self):
        report = self.ingest(
            BASE
            + "GRANT SELECT (id, name) "
            "ON TABLE public.example TO example_reader;"
        )

        self.assertTrue(report.coverage_complete)

        declaration = self.adapter.privileges.history()[0]

        self.assertEqual(
            declaration.columns,
            ("id", "name"),
        )

    def test_table_and_column_history_distinct(self):
        report = self.ingest(
            BASE
            + "GRANT SELECT ON TABLE public.example "
            "TO example_reader;"
            "REVOKE SELECT (name) ON TABLE public.example "
            "FROM example_reader;"
        )

        self.assertTrue(report.coverage_complete)

        history = self.adapter.privileges.history()

        self.assertIsNone(history[0].columns)
        self.assertEqual(history[1].columns, ("name",))

        self.assertEqual(
            history[1].action,
            PrivilegeAction.REVOKE,
        )

    def test_public_reference(self):
        report = self.ingest(
            "CREATE TABLE public.example (id bigint);"
            "REVOKE ALL PRIVILEGES "
            "ON TABLE public.example FROM PUBLIC;"
        )

        self.assertTrue(report.coverage_complete)

        declaration = self.adapter.privileges.history()[0]

        self.assertEqual(
            declaration.principal.kind,
            PrincipalKind.PUBLIC,
        )

        self.assertIsNone(
            declaration.principal_identity
        )

    def test_unknown_grantee(self):
        report = self.ingest(
            "CREATE TABLE public.example (id bigint);"
            "GRANT SELECT ON TABLE public.example "
            "TO missing_role;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.privileges.count, 0)

    def test_unknown_table(self):
        report = self.ingest(
            "CREATE ROLE example_reader;"
            "GRANT SELECT ON TABLE public.missing "
            "TO example_reader;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.privileges.count, 0)

    def test_multiple_privileges_not_partially_applied(self):
        report = self.ingest(
            BASE
            + "GRANT SELECT, INSERT "
            "ON TABLE public.example TO example_reader;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.privileges.count, 0)

    def test_multiple_grantees_not_partially_applied(self):
        report = self.ingest(
            BASE
            + "CREATE ROLE another_reader;"
            "GRANT SELECT ON TABLE public.example "
            "TO example_reader, another_reader;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.privileges.count, 0)

    def test_grant_option_is_not_silently_ignored(self):
        report = self.ingest(
            BASE
            + "GRANT SELECT ON TABLE public.example "
            "TO example_reader WITH GRANT OPTION;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.privileges.count, 0)

    def test_default_privileges_are_not_current_grants(self):
        report = self.ingest(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            "REVOKE SELECT ON TABLES FROM PUBLIC;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.privileges.count, 0)

    def test_shared_object_budget(self):
        budget = ResourceBudget(
            SecurityLimits(max_objects=1)
        )

        self.adapter = AuthorizationAstAdapter(
            SecurityStateRegistry(budget)
        )

        report = self.ingest(BASE)

        self.assertFalse(report.coverage_complete)
        self.assertEqual(
            self.adapter.authorization.active_role_count,
            1,
        )

        self.assertEqual(
            self.adapter.registry.active_count,
            0,
        )

        self.assertEqual(budget.used["objects"], 1)

    def test_privilege_budget(self):
        budget = ResourceBudget(
            SecurityLimits(max_privileges=1)
        )

        self.adapter = AuthorizationAstAdapter(
            SecurityStateRegistry(budget)
        )

        report = self.ingest(
            BASE
            + "GRANT SELECT (id, name) "
            "ON TABLE public.example TO example_reader;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.privileges.count, 0)
        self.assertEqual(budget.used["privileges"], 0)

    def test_evidence_location(self):
        self.ingest(
            "CREATE ROLE example_reader;\n"
            "CREATE TABLE public.example (id bigint);\n"
            "GRANT SELECT ON TABLE public.example "
            "TO example_reader;"
        )

        declaration = self.adapter.privileges.history()[0]

        self.assertEqual(declaration.evidence.line, 3)
        self.assertEqual(
            declaration.evidence.statement_type,
            "GrantStmt",
        )

    def test_integration_preserves_rls(self):
        report = self.ingest(
            BASE
            + "ALTER TABLE public.example "
            "ENABLE ROW LEVEL SECURITY;"
        )

        self.assertTrue(report.coverage_complete)

        self.assertTrue(
            self.adapter.registry.lookup(
                "public", "example"
            ).rls_enabled
        )

    def test_transaction_does_not_mutate_authorization(self):
        report = self.ingest(
            "BEGIN;"
            "CREATE ROLE example_reader;"
            "ROLLBACK;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(
            self.adapter.authorization.active_role_count,
            0,
        )

    def test_no_live_authorization_claim(self):
        self.ingest(BASE)

        report = self.adapter.accounting()

        self.assertFalse(
            report["effective_permissions_verified"]
        )

        self.assertFalse(report["live_database_verified"])
        self.assertFalse(report["sql_executed"])
        self.assertFalse(report["database_modified"])


if __name__ == "__main__":
    unittest.main()
