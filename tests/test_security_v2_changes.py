"""Security change engine integration tests."""

import unittest

from sql_toolkit.security_v2.change_engine import (
    SecurityChangeEngine,
)
from sql_toolkit.security_v2.change_model import (
    ChangeDirection,
    ChangeLimits,
)
from sql_toolkit.security_v2.limits import (
    ResourceBudget,
    SecurityLimits,
)
from sql_toolkit.security_v2.object_adapter import (
    ObjectSecurityAstAdapter,
)
from sql_toolkit.security_v2.state import SecurityStateRegistry

TABLE = "CREATE TABLE public.example (id bigint);"

ENABLE = (
    "ALTER TABLE public.example "
    "ENABLE ROW LEVEL SECURITY;"
)

DISABLE = (
    "ALTER TABLE public.example "
    "DISABLE ROW LEVEL SECURITY;"
)

FUNCTION = (
    "CREATE FUNCTION public.example() "
    "RETURNS integer LANGUAGE sql "
    "AS 'SELECT 1';"
)


class SecurityChangeTests(unittest.TestCase):

    def setUp(self):
        self.adapter = ObjectSecurityAstAdapter()
        self.engine = SecurityChangeEngine(self.adapter)

    def ingest(self, source):
        report = self.adapter.ingest(
            source, "changes.sql"
        )

        self.assertTrue(
            report.coverage_complete,
            report.reasons,
        )

    def review(self, limits=None):
        return self.engine.review(limits)

    @staticmethod
    def rules(report):
        return {
            item.finding.rule_id
            for item in report.changes
        }

    def test_empty_history(self):
        report = self.review()

        self.assertTrue(report.complete)
        self.assertEqual(report.changes, ())
        self.assertEqual(report.examined, 0)

    def test_creation_is_not_regression(self):
        self.ingest(TABLE)

        self.assertEqual(
            self.review().changes, ()
        )

    def test_rls_disable(self):
        self.ingest(TABLE + ENABLE + DISABLE)

        self.assertIn(
            "SEC-CHANGE-001",
            self.rules(self.review()),
        )

    def test_rls_enable(self):
        self.ingest(TABLE + ENABLE)

        report = self.review()

        self.assertEqual(
            self.rules(report),
            {"SEC-CHANGE-002"},
        )

        self.assertEqual(
            report.changes[0].direction,
            ChangeDirection.POTENTIAL_STRENGTHENING,
        )

    def test_repeated_disable_is_not_transition(self):
        self.ingest(TABLE + DISABLE + DISABLE)

        self.assertNotIn(
            "SEC-CHANGE-001",
            self.rules(self.review()),
        )

    def test_forced_rls_removed(self):
        self.ingest(
            TABLE
            + "ALTER TABLE public.example "
            "FORCE ROW LEVEL SECURITY;"
            "ALTER TABLE public.example "
            "NO FORCE ROW LEVEL SECURITY;"
        )

        self.assertIn(
            "SEC-CHANGE-003",
            self.rules(self.review()),
        )

    def test_table_drop_is_not_rls_disable(self):
        self.ingest(
            TABLE + ENABLE
            + "DROP TABLE public.example;"
        )

        self.assertNotIn(
            "SEC-CHANGE-001",
            self.rules(self.review()),
        )

    def test_history_retained_after_recreation(self):
        self.ingest(
            TABLE + ENABLE + DISABLE
            + "DROP TABLE public.example;"
            + TABLE
        )

        report = self.review()

        item = next(
            event for event in report.changes
            if event.finding.rule_id
            == "SEC-CHANGE-001"
        )

        self.assertEqual(
            item.finding.identity.generation, 1
        )

    def test_restrictive_policy_removed(self):
        self.ingest(
            TABLE
            + "CREATE POLICY sample ON public.example "
            "AS RESTRICTIVE USING (false);"
            "DROP POLICY sample ON public.example;"
        )

        self.assertIn(
            "SEC-CHANGE-004",
            self.rules(self.review()),
        )

    def test_permissive_policy_removed(self):
        self.ingest(
            TABLE
            + "CREATE POLICY sample ON public.example "
            "USING (false);"
            "DROP POLICY sample ON public.example;"
        )

        self.assertIn(
            "SEC-CHANGE-005",
            self.rules(self.review()),
        )

    def test_public_policy_transition(self):
        self.ingest(
            TABLE
            + "CREATE POLICY sample ON public.example "
            "TO reader USING (false);"
            "ALTER POLICY sample ON public.example "
            "TO PUBLIC;"
        )

        self.assertIn(
            "SEC-CHANGE-006",
            self.rules(self.review()),
        )

    def test_restrictive_public_not_permissive_change(self):
        self.ingest(
            TABLE
            + "CREATE POLICY sample ON public.example "
            "AS RESTRICTIVE TO reader USING (false);"
            "ALTER POLICY sample ON public.example "
            "TO PUBLIC;"
        )

        self.assertNotIn(
            "SEC-CHANGE-006",
            self.rules(self.review()),
        )

    def test_false_to_true_predicate(self):
        self.ingest(
            TABLE
            + "CREATE POLICY sample ON public.example "
            "USING (false);"
            "ALTER POLICY sample ON public.example "
            "USING (true);"
        )

        self.assertIn(
            "SEC-CHANGE-007",
            self.rules(self.review()),
        )

    def test_null_to_true_predicate(self):
        self.ingest(
            TABLE
            + "CREATE POLICY sample ON public.example "
            "USING (NULL);"
            "ALTER POLICY sample ON public.example "
            "USING (true);"
        )

        self.assertIn(
            "SEC-CHANGE-007",
            self.rules(self.review()),
        )

    def test_true_to_false_not_weakening_rule(self):
        self.ingest(
            TABLE
            + "CREATE POLICY sample ON public.example "
            "USING (true);"
            "ALTER POLICY sample ON public.example "
            "USING (false);"
        )

        self.assertNotIn(
            "SEC-CHANGE-007",
            self.rules(self.review()),
        )

    def test_complex_policy_alteration(self):
        self.ingest(
            TABLE
            + "CREATE POLICY sample ON public.example "
            "USING (id = 1);"
            "ALTER POLICY sample ON public.example "
            "USING (id = 2);"
        )

        self.assertIn(
            "SEC-CHANGE-009",
            self.rules(self.review()),
        )

    def test_role_bypassrls_transition(self):
        self.ingest(
            "CREATE ROLE reader NOBYPASSRLS;"
            "ALTER ROLE reader BYPASSRLS;"
        )

        self.assertIn(
            "SEC-CHANGE-010",
            self.rules(self.review()),
        )

    def test_role_superuser_transition(self):
        self.ingest(
            "CREATE ROLE reader NOSUPERUSER;"
            "ALTER ROLE reader SUPERUSER;"
        )

        self.assertIn(
            "SEC-CHANGE-011",
            self.rules(self.review()),
        )

    def test_role_login_transition(self):
        self.ingest(
            "CREATE ROLE reader NOLOGIN;"
            "ALTER ROLE reader LOGIN;"
        )

        self.assertIn(
            "SEC-CHANGE-012",
            self.rules(self.review()),
        )

    def test_membership_review(self):
        self.ingest(
            "CREATE ROLE reader;"
            "CREATE ROLE member;"
            "GRANT reader TO member;"
            "REVOKE reader FROM member;"
        )

        report = self.review()

        self.assertEqual(
            len(report.changes), 2
        )

        self.assertEqual(
            self.rules(report),
            {"SEC-CHANGE-013"},
        )

    def test_privilege_revoke_review(self):
        self.ingest(
            TABLE
            + "REVOKE SELECT ON public.example "
            "FROM PUBLIC;"
        )

        self.assertIn(
            "SEC-CHANGE-014",
            self.rules(self.review()),
        )

    def test_public_grant_review(self):
        self.ingest(
            TABLE
            + "GRANT SELECT ON public.example "
            "TO PUBLIC;"
        )

        self.assertIn(
            "SEC-CHANGE-015",
            self.rules(self.review()),
        )

    def test_named_grant_review(self):
        self.ingest(
            "CREATE ROLE reader;"
            + TABLE
            + "GRANT SELECT ON public.example "
            "TO reader;"
        )

        self.assertIn(
            "SEC-CHANGE-016",
            self.rules(self.review()),
        )

    def test_function_definer_transition(self):
        self.ingest(
            FUNCTION
            + "ALTER FUNCTION public.example() "
            "SECURITY DEFINER;"
        )

        self.assertIn(
            "SEC-CHANGE-017",
            self.rules(self.review()),
        )

    def test_function_search_path_removed(self):
        self.ingest(
            FUNCTION
            + "ALTER FUNCTION public.example() "
            "SECURITY DEFINER;"
            "ALTER FUNCTION public.example() "
            "SET search_path TO pg_catalog;"
            "ALTER FUNCTION public.example() "
            "RESET search_path;"
        )

        self.assertIn(
            "SEC-CHANGE-018",
            self.rules(self.review()),
        )

    def test_owner_changed(self):
        self.ingest(
            FUNCTION
            + "ALTER FUNCTION public.example() "
            "OWNER TO example_owner;"
        )

        self.assertIn(
            "SEC-CHANGE-020",
            self.rules(self.review()),
        )

    def test_explicit_search_path_changed(self):
        self.ingest(
            FUNCTION
            + "ALTER FUNCTION public.example() "
            "SET search_path TO pg_catalog;"
        )

        self.assertIn(
            "SEC-CHANGE-021",
            self.rules(self.review()),
        )

    def test_transition_evidence(self):
        self.ingest(
            TABLE + "\n"
            + ENABLE + "\n"
            + DISABLE
        )

        report = self.review()

        event = next(
            item for item in report.changes
            if item.finding.rule_id
            == "SEC-CHANGE-001"
        )

        self.assertEqual(
            tuple(
                item.line
                for item in event.finding.evidence
            ),
            (2, 3),
        )

    def test_examination_limit(self):
        self.ingest(TABLE + ENABLE)

        report = self.review(
            ChangeLimits(max_examined=0)
        )

        self.assertFalse(report.complete)
        self.assertEqual(report.examined, 0)
        self.assertEqual(report.changes, ())

    def test_exact_examination_limit(self):
        self.ingest(TABLE + ENABLE)

        report = self.review(
            ChangeLimits(max_examined=2)
        )

        self.assertTrue(report.complete)
        self.assertEqual(report.examined, 2)

    def test_finding_limit(self):
        self.ingest(TABLE + ENABLE + DISABLE)

        report = self.review(
            ChangeLimits(max_findings=1)
        )

        self.assertFalse(report.complete)
        self.assertEqual(len(report.changes), 1)

    def test_shared_budget(self):
        budget = ResourceBudget(
            SecurityLimits(max_findings=0)
        )

        self.adapter = ObjectSecurityAstAdapter(
            SecurityStateRegistry(budget)
        )

        self.engine = SecurityChangeEngine(
            self.adapter
        )

        self.ingest(TABLE + ENABLE)

        report = self.review()

        self.assertFalse(report.complete)
        self.assertEqual(report.changes, ())
        self.assertIn(
            "findings_limit", report.reasons
        )

    def test_incomplete_history(self):
        self.adapter.ingest(
            TABLE + ENABLE + DISABLE
            + "ALTER TABLE public.example "
            "RENAME TO archive;",
            "changes.sql",
        )

        report = self.review()

        self.assertFalse(report.complete)
        self.assertEqual(report.changes, ())

    def test_invalid_limits(self):
        for value in (-1, True, "10", 1.5):
            with (
                self.subTest(value=value),
                self.assertRaises(ValueError),
            ):
                ChangeLimits(max_examined=value)

    def test_no_live_verification_claim(self):
        self.ingest(TABLE + ENABLE + DISABLE)

        report = self.review()

        for key in (
            "effective_permissions_verified",
            "tenant_isolation_verified",
            "live_database_verified",
            "sql_executed",
            "database_modified",
        ):
            self.assertFalse(getattr(report, key))

    def test_no_global_order_claim(self):
        self.assertFalse(
            self.engine.accounting()[
                "global_order_verified"
            ]
        )

    def test_deterministic_results(self):
        self.ingest(TABLE + ENABLE + DISABLE)

        first = self.review()
        second = self.review()

        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
