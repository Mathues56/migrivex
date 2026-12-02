"""Policy lifecycle and table generation regression tests."""

import unittest

from sql_toolkit.security_v2.policy_adapter import (
    PolicyAstAdapter,
)
from sql_toolkit.security_v2.policy_composition import (
    PolicyCompositionEngine,
    PolicyPhase,
    PredicateResult,
)
from sql_toolkit.security_v2.rls import PolicyCommand

TABLE = "CREATE TABLE public.orders (id int);"

POLICY = (
    "CREATE POLICY access_orders "
    "ON public.orders USING (true);"
)


class PolicyLifecycleTests(unittest.TestCase):

    def setUp(self):
        self.adapter = PolicyAstAdapter()

    def ingest(self, source, filename="001.sql"):
        report = self.adapter.ingest(
            source, filename
        )

        self.assertTrue(
            report.coverage_complete,
            report.reasons,
        )

        return report

    def create_table_with_policy(self):
        self.ingest(TABLE + POLICY)

    def test_drop_retires_active_policy(self):
        self.create_table_with_policy()

        self.assertEqual(
            self.adapter.policies.active_count,
            1,
        )

        self.ingest(
            "DROP TABLE public.orders;",
            "002.sql",
        )

        self.assertEqual(
            self.adapter.policies.active_count,
            0,
        )

    def test_historical_declarations_preserved(self):
        self.create_table_with_policy()

        before = self.adapter.policies.history()

        self.ingest(
            "DROP TABLE public.orders;",
            "002.sql",
        )

        self.assertEqual(
            self.adapter.policies.history(),
            before,
        )

    def test_accounting_excludes_retired_policies(self):
        self.create_table_with_policy()

        self.ingest(
            "DROP TABLE public.orders;",
            "002.sql",
        )

        self.assertEqual(
            self.adapter.accounting()[
                "registered_active_policies"
            ],
            0,
        )

    def test_multiple_policies_retired(self):
        self.ingest(
            TABLE
            + POLICY
            + "CREATE POLICY second_policy "
            + "ON public.orders USING (false);"
        )

        self.assertEqual(
            self.adapter.policies.active_count,
            2,
        )

        self.ingest(
            "DROP TABLE public.orders;",
            "002.sql",
        )

        self.assertEqual(
            self.adapter.policies.active_count,
            0,
        )

    def test_unrelated_table_policies_preserved(self):
        self.ingest(
            TABLE
            + POLICY
            + "CREATE TABLE public.customers (id int);"
            + "CREATE POLICY customer_access "
            + "ON public.customers USING (true);"
        )

        self.ingest(
            "DROP TABLE public.orders;",
            "002.sql",
        )

        self.assertEqual(
            self.adapter.policies.active_count,
            1,
        )

        self.assertIsNotNone(
            self.adapter.current_policy(
                "public",
                "customers",
                "customer_access",
            )
        )

    def test_recreated_table_has_no_old_policy(self):
        self.create_table_with_policy()

        old = self.adapter.current_policy(
            "public",
            "orders",
            "access_orders",
        )

        self.ingest(
            "DROP TABLE public.orders;" + TABLE,
            "002.sql",
        )

        self.assertIsNone(
            self.adapter.current_policy(
                "public",
                "orders",
                "access_orders",
            )
        )

        relation = self.adapter.registry.lookup(
            "public", "orders"
        )

        self.assertNotEqual(
            relation.identity,
            old.identity.relation,
        )

    def test_policy_name_reusable_after_table_recreation(self):
        self.create_table_with_policy()

        old = self.adapter.current_policy(
            "public",
            "orders",
            "access_orders",
        )

        self.ingest(
            "DROP TABLE public.orders;"
            + TABLE
            + POLICY,
            "002.sql",
        )

        new = self.adapter.current_policy(
            "public",
            "orders",
            "access_orders",
        )

        self.assertNotEqual(
            old.identity,
            new.identity,
        )

        self.assertEqual(
            self.adapter.policies.active_count,
            1,
        )

    def test_unsupported_drop_preserves_policies(self):
        self.create_table_with_policy()

        report = self.adapter.ingest(
            "DROP TABLE public.orders CASCADE;",
            "002.sql",
        )

        self.assertFalse(report.coverage_complete)

        self.assertEqual(
            self.adapter.policies.active_count,
            1,
        )

    def test_explicit_policy_drop_updates_index(self):
        self.create_table_with_policy()

        self.ingest(
            "DROP POLICY access_orders "
            "ON public.orders;",
            "002.sql",
        )

        self.assertEqual(
            self.adapter.policies.active_count,
            0,
        )

        self.ingest(
            "DROP TABLE public.orders;",
            "003.sql",
        )

        self.assertEqual(
            self.adapter.policies.active_count,
            0,
        )

    def test_retired_policies_do_not_consume_scan_limit(self):
        self.create_table_with_policy()

        self.ingest(
            "DROP TABLE public.orders;"
            + TABLE
            + "ALTER TABLE public.orders "
            + "ENABLE ROW LEVEL SECURITY;",
            "002.sql",
        )

        report = PolicyCompositionEngine(
            self.adapter
        ).compose(
            "public",
            "orders",
            PolicyCommand.SELECT,
            PolicyPhase.USING,
            max_examined=0,
        )

        self.assertEqual(
            report.result,
            PredicateResult.FAIL,
        )

        self.assertEqual(report.examined, 0)

        self.assertTrue(report.complete)

        self.assertFalse(
            report.effective_permissions_verified
        )

    def test_retirement_does_not_refund_history_budget(self):
        self.create_table_with_policy()

        before = self.adapter.budget.used["policies"]

        self.ingest(
            "DROP TABLE public.orders;",
            "002.sql",
        )

        self.assertEqual(
            self.adapter.budget.used["policies"],
            before,
        )

    def test_drop_without_policies(self):
        self.ingest(TABLE)

        self.ingest(
            "DROP TABLE public.orders;",
            "002.sql",
        )

        self.assertEqual(
            self.adapter.policies.active_count,
            0,
        )


if __name__ == "__main__":
    unittest.main()
