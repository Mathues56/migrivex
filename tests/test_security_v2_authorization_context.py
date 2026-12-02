"""Bounded authorization context integration tests."""

import unittest

from sql_toolkit.security_v2.authorization_context import (
    AuthorizationContext,
    QueryLimits,
    QueryStatus,
)
from sql_toolkit.security_v2.default_adapter import (
    DefaultPrivilegeAstAdapter,
)
from sql_toolkit.security_v2.privileges import PrivilegeAction

BASE = (
    "CREATE ROLE reader;"
    "CREATE ROLE member;"
    "CREATE TABLE public.example (id bigint, name text);"
)


class AuthorizationContextTests(unittest.TestCase):

    def setUp(self):
        self.adapter = DefaultPrivilegeAstAdapter()
        self.context = AuthorizationContext(self.adapter)

    def ingest(self, source):
        return self.adapter.ingest(
            source, "fixture.sql"
        )

    def test_role_lookup(self):
        self.ingest(BASE)

        role = self.context.role("reader")

        self.assertEqual(role.identity.name, "reader")

    def test_unknown_role(self):
        self.assertIsNone(
            self.context.role("missing")
        )

    def test_relation_lookup(self):
        self.ingest(BASE)

        relation = self.context.relation(
            "public", "example"
        )

        self.assertEqual(
            relation.identity.generation,
            1,
        )

    def test_case_sensitive_lookup(self):
        self.ingest('CREATE ROLE "Reader";')

        self.assertIsNotNone(
            self.context.role("Reader")
        )

        self.assertIsNone(
            self.context.role("reader")
        )

    def test_unknown_relation_query(self):
        result = self.context.relation_privileges(
            "public", "missing"
        )

        self.assertEqual(
            result.status,
            QueryStatus.UNKNOWN,
        )

        self.assertFalse(result.complete)
        self.assertEqual(result.declarations, ())

    def test_resolved_empty_history(self):
        self.ingest(BASE)

        result = self.context.relation_privileges(
            "public", "example"
        )

        self.assertEqual(
            result.status,
            QueryStatus.RESOLVED,
        )

        self.assertEqual(result.declarations, ())
        self.assertTrue(result.complete)

    def test_relation_privileges(self):
        self.ingest(
            BASE
            + "GRANT SELECT ON public.example "
            "TO reader;"
        )

        result = self.context.relation_privileges(
            "public", "example"
        )

        self.assertEqual(
            len(result.declarations),
            1,
        )

        self.assertEqual(
            result.declarations[0].operation,
            "SELECT",
        )

        self.assertTrue(result.complete)

    def test_role_privileges(self):
        self.ingest(
            BASE
            + "GRANT SELECT ON public.example "
            "TO reader;"
            "GRANT SELECT ON public.example "
            "TO member;"
        )

        result = self.context.role_privileges(
            "reader"
        )

        self.assertEqual(
            len(result.declarations),
            1,
        )

        self.assertEqual(
            result.declarations[0].principal.name,
            "reader",
        )

    def test_column_and_table_declarations_preserved(self):
        self.ingest(
            BASE
            + "GRANT SELECT ON public.example "
            "TO reader;"
            "REVOKE SELECT (name) ON public.example "
            "FROM reader;"
        )

        result = self.context.relation_privileges(
            "public", "example"
        )

        first, second = result.declarations

        self.assertIsNone(first.columns)
        self.assertEqual(second.columns, ("name",))

        self.assertEqual(
            second.action,
            PrivilegeAction.REVOKE,
        )

    def test_membership_history(self):
        self.ingest(
            BASE
            + "GRANT reader TO member;"
            "REVOKE reader FROM member;"
        )

        result = self.context.role_memberships(
            "member"
        )

        self.assertEqual(
            len(result.declarations),
            2,
        )

        self.assertTrue(
            result.declarations[0].is_grant
        )

        self.assertFalse(
            result.declarations[1].is_grant
        )

    def test_memberships_are_queryable_from_both_roles(self):
        self.ingest(
            BASE
            + "GRANT reader TO member;"
        )

        first = self.context.role_memberships(
            "reader"
        )

        second = self.context.role_memberships(
            "member"
        )

        self.assertEqual(
            first.declarations,
            second.declarations,
        )

    def test_recreated_table_has_separate_history(self):
        self.ingest(
            BASE
            + "GRANT SELECT ON public.example "
            "TO reader;"
            "DROP TABLE public.example;"
            "CREATE TABLE public.example (id bigint);"
        )

        result = self.context.relation_privileges(
            "public", "example"
        )

        self.assertEqual(
            result.identity.generation,
            2,
        )

        self.assertEqual(result.declarations, ())

    def test_recreated_role_has_separate_history(self):
        self.ingest(
            BASE
            + "GRANT reader TO member;"
            "DROP ROLE member;"
            "CREATE ROLE member;"
        )

        result = self.context.role_memberships(
            "member"
        )

        self.assertEqual(
            result.identity.generation,
            2,
        )

        self.assertEqual(result.declarations, ())

    def test_default_privileges_remain_separate(self):
        self.ingest(
            BASE
            + "ALTER DEFAULT PRIVILEGES "
            "IN SCHEMA public "
            "REVOKE SELECT ON TABLES FROM PUBLIC;"
        )

        defaults = self.context.default_declarations(
            "public"
        )

        current = self.context.relation_privileges(
            "public", "example"
        )

        self.assertEqual(
            len(defaults.declarations),
            1,
        )

        self.assertEqual(current.declarations, ())

    def test_default_schema_filter(self):
        self.ingest(
            "ALTER DEFAULT PRIVILEGES "
            "IN SCHEMA public "
            "REVOKE SELECT ON TABLES FROM PUBLIC;"
            "ALTER DEFAULT PRIVILEGES "
            "IN SCHEMA private "
            "REVOKE SELECT ON TABLES FROM PUBLIC;"
        )

        result = self.context.default_declarations(
            "private"
        )

        self.assertEqual(
            len(result.declarations),
            1,
        )

        self.assertEqual(
            result.declarations[0].schema,
            "private",
        )

    def test_result_budget(self):
        self.ingest(
            BASE
            + "GRANT SELECT ON public.example TO reader;"
            "GRANT SELECT ON public.example TO member;"
        )

        result = self.context.relation_privileges(
            "public",
            "example",
            QueryLimits(max_results=1),
        )

        self.assertEqual(
            len(result.declarations),
            1,
        )

        self.assertFalse(result.complete)
        self.assertIn("result_limit", result.reasons)

    def test_examination_budget(self):
        self.ingest(
            BASE
            + "GRANT SELECT ON public.example TO reader;"
            "GRANT SELECT ON public.example TO member;"
        )

        result = self.context.role_privileges(
            "member",
            QueryLimits(max_examined=1),
        )

        self.assertEqual(result.examined, 1)
        self.assertEqual(result.declarations, ())
        self.assertFalse(result.complete)

        self.assertIn(
            "examination_limit",
            result.reasons,
        )

    def test_zero_examination_budget(self):
        self.ingest(
            BASE
            + "GRANT SELECT ON public.example TO reader;"
        )

        result = self.context.relation_privileges(
            "public",
            "example",
            QueryLimits(max_examined=0),
        )

        self.assertEqual(result.examined, 0)
        self.assertEqual(result.declarations, ())
        self.assertFalse(result.complete)

    def test_zero_result_budget(self):
        self.ingest(
            BASE
            + "GRANT SELECT ON public.example TO reader;"
        )

        result = self.context.relation_privileges(
            "public",
            "example",
            QueryLimits(max_results=0),
        )

        self.assertEqual(result.declarations, ())
        self.assertFalse(result.complete)

    def test_invalid_query_limits(self):
        for value in (-1, True, 1.5, "10"):
            with (
                self.subTest(value=value),
                self.assertRaises(ValueError),
            ):
                QueryLimits(max_examined=value)

    def test_incomplete_stream_propagates_to_query(self):
        self.ingest(
            BASE
            + "CREATE POLICY example_read "
            "ON public.example USING (false);"
        )

        result = self.context.relation_privileges(
            "public", "example"
        )

        self.assertEqual(
            result.status,
            QueryStatus.PARTIAL,
        )

        self.assertIn(
            "historical_stream_incomplete",
            result.reasons,
        )

    def test_queries_do_not_mutate_resources(self):
        self.ingest(BASE)

        before = self.adapter.budget.snapshot()

        self.context.role_privileges("reader")
        self.context.role_memberships("member")

        self.assertEqual(
            before,
            self.adapter.budget.snapshot(),
        )

    def test_evidence_preserved(self):
        self.ingest(
            BASE
            + "\nGRANT SELECT ON public.example "
            "TO reader;"
        )

        result = self.context.role_privileges(
            "reader"
        )

        evidence = result.declarations[0].evidence

        self.assertEqual(evidence.file, "fixture.sql")
        self.assertEqual(evidence.line, 2)

    def test_summary_declares_limitations(self):
        self.ingest(BASE)

        result = self.context.summary()

        self.assertEqual(
            result["authorization_model"],
            "declarations_only",
        )

        for key in (
            "effective_permissions_verified",
            "membership_effective_verified",
            "tenant_isolation_verified",
            "defaults_applied_to_objects",
            "live_database_verified",
            "sql_executed",
            "database_modified",
        ):
            self.assertFalse(result[key])


if __name__ == "__main__":
    unittest.main()
