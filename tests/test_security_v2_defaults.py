"""Default privilege declaration integration tests."""

import unittest

from sql_toolkit.security_v2.authorization import PrincipalKind
from sql_toolkit.security_v2.default_adapter import (
    DefaultPrivilegeAstAdapter,
)
from sql_toolkit.security_v2.limits import (
    ResourceBudget,
    SecurityLimits,
)
from sql_toolkit.security_v2.privileges import PrivilegeAction
from sql_toolkit.security_v2.state import SecurityStateRegistry

DEFAULT_SQL = (
    "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
    "REVOKE SELECT ON TABLES FROM PUBLIC;"
)


class DefaultPrivilegeTests(unittest.TestCase):

    def setUp(self):
        self.adapter = DefaultPrivilegeAstAdapter()

    def ingest(self, source):
        return self.adapter.ingest(source, "fixture.sql")

    def test_schema_default_privilege(self):
        report = self.ingest(DEFAULT_SQL)

        self.assertTrue(report.coverage_complete)
        self.assertEqual(self.adapter.defaults.count, 1)

        declaration = self.adapter.defaults.history()[0]

        self.assertEqual(declaration.schema, "public")
        self.assertEqual(declaration.scope, "schema")
        self.assertEqual(declaration.operation, "SELECT")

    def test_global_default_privilege(self):
        report = self.ingest(
            "ALTER DEFAULT PRIVILEGES "
            "REVOKE SELECT ON TABLES FROM PUBLIC;"
        )

        self.assertTrue(report.coverage_complete)

        declaration = self.adapter.defaults.history()[0]

        self.assertIsNone(declaration.schema)
        self.assertEqual(declaration.scope, "global")

    def test_default_function_privilege(self):
        report = self.ingest(
            "ALTER DEFAULT PRIVILEGES "
            "REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;"
        )

        self.assertTrue(report.coverage_complete)

        declaration = self.adapter.defaults.history()[0]

        self.assertEqual(
            declaration.object_kind, "function"
        )

        self.assertEqual(declaration.operation, "EXECUTE")

    def test_public_identity(self):
        self.ingest(DEFAULT_SQL)

        declaration = self.adapter.defaults.history()[0]

        self.assertEqual(
            declaration.principal.kind,
            PrincipalKind.PUBLIC,
        )

    def test_unknown_creator_context(self):
        self.ingest(DEFAULT_SQL)

        declaration = self.adapter.defaults.history()[0]

        self.assertIsNone(declaration.creator_role)
        self.assertFalse(declaration.creator_context_known)

    def test_explicit_creator_role(self):
        report = self.ingest(
            "ALTER DEFAULT PRIVILEGES FOR ROLE owner_role "
            "IN SCHEMA public "
            "REVOKE SELECT ON TABLES FROM PUBLIC;"
        )

        self.assertTrue(report.coverage_complete)

        declaration = self.adapter.defaults.history()[0]

        self.assertEqual(
            declaration.creator_role,
            "owner_role",
        )

    def test_default_does_not_create_current_grant(self):
        self.ingest(
            "CREATE TABLE public.example (id bigint);"
            + DEFAULT_SQL
        )

        self.assertEqual(self.adapter.defaults.count, 1)
        self.assertEqual(self.adapter.privileges.count, 0)

    def test_default_and_existing_grant_are_separate(self):
        report = self.ingest(
            DEFAULT_SQL
            + "CREATE ROLE example_reader;"
            "CREATE TABLE public.example (id bigint);"
            "GRANT SELECT ON TABLE public.example "
            "TO example_reader;"
        )

        self.assertTrue(report.coverage_complete)
        self.assertEqual(self.adapter.defaults.count, 1)
        self.assertEqual(self.adapter.privileges.count, 1)

    def test_historical_actions_preserved(self):
        self.ingest(
            "ALTER DEFAULT PRIVILEGES "
            "GRANT SELECT ON TABLES TO PUBLIC;"
            "ALTER DEFAULT PRIVILEGES "
            "REVOKE SELECT ON TABLES FROM PUBLIC;"
        )

        history = self.adapter.defaults.history()

        self.assertEqual(len(history), 2)

        self.assertEqual(
            history[0].action,
            PrivilegeAction.GRANT,
        )

        self.assertEqual(
            history[1].action,
            PrivilegeAction.REVOKE,
        )

    def test_multiple_schemas_are_not_partially_applied(self):
        report = self.ingest(
            "ALTER DEFAULT PRIVILEGES "
            "IN SCHEMA public, private "
            "REVOKE SELECT ON TABLES FROM PUBLIC;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.defaults.count, 0)

    def test_multiple_privileges_are_atomic(self):
        report = self.ingest(
            "ALTER DEFAULT PRIVILEGES "
            "REVOKE SELECT, INSERT ON TABLES FROM PUBLIC;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.defaults.count, 0)

    def test_privilege_budget(self):
        budget = ResourceBudget(
            SecurityLimits(max_privileges=0)
        )

        self.adapter = DefaultPrivilegeAstAdapter(
            SecurityStateRegistry(budget)
        )

        report = self.ingest(DEFAULT_SQL)

        self.assertFalse(report.coverage_complete)
        self.assertEqual(self.adapter.defaults.count, 0)
        self.assertEqual(budget.used["privileges"], 0)

    def test_evidence_budget_is_atomic(self):
        budget = ResourceBudget(
            SecurityLimits(max_evidence=0)
        )

        self.adapter = DefaultPrivilegeAstAdapter(
            SecurityStateRegistry(budget)
        )

        self.ingest(DEFAULT_SQL)

        self.assertEqual(self.adapter.defaults.count, 0)
        self.assertEqual(budget.used["privileges"], 0)
        self.assertEqual(budget.used["declarations"], 0)

    def test_source_evidence(self):
        self.ingest(
            "-- Default configuration\n" + DEFAULT_SQL
        )

        evidence = (
            self.adapter.defaults.history()[0].evidence
        )

        self.assertEqual(evidence.line, 2)

        self.assertEqual(
            evidence.statement_type,
            "AlterDefaultPrivilegesStmt",
        )

    def test_no_effective_permission_claim(self):
        self.ingest(DEFAULT_SQL)

        result = self.adapter.accounting()

        self.assertFalse(
            result["defaults_applied_to_objects"]
        )

        self.assertFalse(
            result["effective_permissions_verified"]
        )

        self.assertFalse(result["sql_executed"])
        self.assertFalse(result["database_modified"])


if __name__ == "__main__":
    unittest.main()
