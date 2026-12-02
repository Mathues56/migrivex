"""Security state and historical identity invariants."""

import unittest

from sql_toolkit.security_v2.limits import (
    ResourceBudget,
    SecurityLimits,
)
from sql_toolkit.security_v2.model import Evidence
from sql_toolkit.security_v2.state import (
    SecurityStateRegistry,
    StateStatus,
)


def evidence(line=1):
    return Evidence(
        file="fixture.sql",
        line=line,
        column=1,
        offset=0,
        statement_type="SyntheticDeclaration",
    )


class SecurityStateTests(unittest.TestCase):

    def setUp(self):
        self.registry = SecurityStateRegistry()

    def test_create_table(self):
        result = self.registry.create_table(
            "public", "orders", evidence()
        )

        self.assertEqual(result.status, StateStatus.APPLIED)
        self.assertEqual(result.identity.generation, 1)
        self.assertEqual(self.registry.active_count, 1)

    def test_initial_state_is_unknown(self):
        self.registry.create_table(
            "public", "orders", evidence()
        )

        state = self.registry.lookup("public", "orders")

        self.assertIsNone(state.rls_enabled)
        self.assertIsNone(state.rls_forced)

    def test_explicit_initial_state(self):
        self.registry.create_table(
            "public",
            "orders",
            evidence(),
            initial_rls=False,
            initial_force=False,
        )

        state = self.registry.lookup("public", "orders")

        self.assertIs(state.rls_enabled, False)
        self.assertIs(state.rls_forced, False)

    def test_schema_isolation(self):
        self.registry.create_table(
            "public", "orders", evidence()
        )
        self.registry.create_table(
            "private", "orders", evidence(2)
        )

        self.assertEqual(self.registry.active_count, 2)
        self.assertNotEqual(
            self.registry.lookup("public", "orders").identity,
            self.registry.lookup("private", "orders").identity,
        )

    def test_case_sensitive_identity(self):
        self.registry.create_table(
            "public", "Orders", evidence()
        )
        self.registry.create_table(
            "public", "orders", evidence(2)
        )

        self.assertEqual(self.registry.active_count, 2)

    def test_duplicate_creation_is_conflict(self):
        self.registry.create_table(
            "public", "orders", evidence()
        )

        result = self.registry.create_table(
            "public", "orders", evidence(2)
        )

        self.assertEqual(result.status, StateStatus.CONFLICT)
        self.assertEqual(self.registry.active_count, 1)
        self.assertEqual(self.registry.history_count, 1)
        self.assertEqual(self.registry.budget.used["objects"], 1)

    def test_enable_rls(self):
        self.registry.create_table(
            "public", "orders", evidence()
        )

        self.registry.set_rls(
            "public", "orders", True, evidence(2)
        )

        self.assertIs(
            self.registry.lookup(
                "public", "orders"
            ).rls_enabled,
            True,
        )

    def test_force_rls_is_independent(self):
        self.registry.create_table(
            "public", "orders", evidence()
        )

        self.registry.set_force_rls(
            "public", "orders", True, evidence(2)
        )

        state = self.registry.lookup("public", "orders")

        self.assertTrue(state.rls_forced)
        self.assertIsNone(state.rls_enabled)

    def test_latest_declared_state(self):
        self.registry.create_table(
            "public", "orders", evidence()
        )

        self.registry.set_rls(
            "public", "orders", False, evidence(2)
        )

        self.registry.set_rls(
            "public", "orders", True, evidence(3)
        )

        self.assertTrue(
            self.registry.lookup("public", "orders").rls_enabled
        )

        self.assertEqual(self.registry.history_count, 3)

    def test_unknown_relation_is_not_invented(self):
        result = self.registry.set_rls(
            "public", "missing", True, evidence()
        )

        self.assertEqual(result.status, StateStatus.UNKNOWN)
        self.assertEqual(self.registry.active_count, 0)
        self.assertEqual(self.registry.history_count, 0)

    def test_drop_relation(self):
        self.registry.create_table(
            "public", "orders", evidence()
        )

        result = self.registry.drop_table(
            "public", "orders", evidence(2)
        )

        self.assertEqual(result.status, StateStatus.APPLIED)
        self.assertIsNone(
            self.registry.lookup("public", "orders")
        )
        self.assertFalse(self.registry.history()[-1].after.active)

    def test_recreated_relation_has_new_generation(self):
        first = self.registry.create_table(
            "public", "orders", evidence()
        )

        self.registry.drop_table(
            "public", "orders", evidence(2)
        )

        second = self.registry.create_table(
            "public", "orders", evidence(3)
        )

        self.assertEqual(first.identity.generation, 1)
        self.assertEqual(second.identity.generation, 2)
        self.assertNotEqual(first.identity, second.identity)

    def test_recreated_relation_does_not_inherit_old_state(self):
        self.registry.create_table(
            "public", "orders", evidence()
        )

        self.registry.set_rls(
            "public", "orders", True, evidence(2)
        )

        self.registry.drop_table(
            "public", "orders", evidence(3)
        )

        self.registry.create_table(
            "public", "orders", evidence(4)
        )

        self.assertIsNone(
            self.registry.lookup("public", "orders").rls_enabled
        )

    def test_historical_evidence_preserved(self):
        self.registry.create_table(
            "public", "orders", evidence(1)
        )

        self.registry.set_rls(
            "public", "orders", True, evidence(10)
        )

        history = self.registry.history()

        self.assertEqual(history[0].evidence.line, 1)
        self.assertEqual(history[1].evidence.line, 10)
        self.assertEqual(history[1].before.evidence.line, 1)

    def test_missing_schema_is_rejected(self):
        with self.assertRaises(ValueError):
            self.registry.create_table(
                "", "orders", evidence()
            )

    def test_invalid_rls_value_is_rejected(self):
        with self.assertRaises(ValueError):
            self.registry.set_rls(
                "public", "orders", "true", evidence()
            )

    def test_object_budget_prevents_registry_mutation(self):
        registry = SecurityStateRegistry(
            ResourceBudget(SecurityLimits(max_objects=1))
        )

        registry.create_table(
            "public", "orders", evidence()
        )

        result = registry.create_table(
            "public", "customers", evidence(2)
        )

        self.assertEqual(result.status, StateStatus.LIMIT_REACHED)
        self.assertEqual(registry.active_count, 1)
        self.assertEqual(registry.history_count, 1)
        self.assertIsNone(registry.lookup("public", "customers"))

    def test_evidence_budget_prevents_creation(self):
        registry = SecurityStateRegistry(
            ResourceBudget(SecurityLimits(max_evidence=0))
        )

        result = registry.create_table(
            "public", "orders", evidence()
        )

        self.assertEqual(result.status, StateStatus.LIMIT_REACHED)
        self.assertEqual(registry.active_count, 0)
        self.assertEqual(registry.history_count, 0)
        self.assertEqual(registry.budget.used["objects"], 0)

    def test_transition_budget_preserves_previous_state(self):
        registry = SecurityStateRegistry(
            ResourceBudget(
                SecurityLimits(max_declarations=1)
            )
        )

        registry.create_table(
            "public", "orders", evidence()
        )

        result = registry.set_rls(
            "public", "orders", True, evidence(2)
        )

        self.assertEqual(result.status, StateStatus.LIMIT_REACHED)
        self.assertIsNone(
            registry.lookup("public", "orders").rls_enabled
        )
        self.assertEqual(registry.history_count, 1)

    def test_drop_rejected_when_budget_exhausted(self):
        registry = SecurityStateRegistry(
            ResourceBudget(
                SecurityLimits(max_evidence=1)
            )
        )

        registry.create_table(
            "public", "orders", evidence()
        )

        result = registry.drop_table(
            "public", "orders", evidence(2)
        )

        self.assertEqual(result.status, StateStatus.LIMIT_REACHED)
        self.assertEqual(registry.active_count, 1)

    def test_dropped_objects_do_not_refund_history_budget(self):
        registry = SecurityStateRegistry(
            ResourceBudget(SecurityLimits(max_objects=1))
        )

        registry.create_table(
            "public", "orders", evidence()
        )

        registry.drop_table(
            "public", "orders", evidence(2)
        )

        result = registry.create_table(
            "public", "orders", evidence(3)
        )

        self.assertEqual(result.status, StateStatus.LIMIT_REACHED)
        self.assertEqual(registry.active_count, 0)
        self.assertEqual(registry.budget.used["objects"], 1)

    def test_deterministic_relation_order(self):
        self.registry.create_table(
            "public", "zebra", evidence()
        )

        self.registry.create_table(
            "public", "accounts", evidence(2)
        )

        names = [
            state.identity.name
            for state in self.registry.active_relations()
        ]

        self.assertEqual(names, ["accounts", "zebra"])

    def test_accounting_does_not_claim_live_verification(self):
        result = self.registry.accounting()

        self.assertFalse(result["sql_executed"])
        self.assertFalse(result["database_modified"])
        self.assertFalse(result["live_database_verified"])
        self.assertFalse(result["effective_permissions_verified"])

    def test_partial_accounting_after_resource_limit(self):
        registry = SecurityStateRegistry(
            ResourceBudget(SecurityLimits(max_objects=0))
        )

        registry.create_table(
            "public", "orders", evidence()
        )

        result = registry.accounting()

        self.assertFalse(
            result["resources"]["coverage_complete"]
        )

        self.assertIn(
            "objects_limit",
            result["resources"]["truncation_reasons"],
        )


if __name__ == "__main__":
    unittest.main()
