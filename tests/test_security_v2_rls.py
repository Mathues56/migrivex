"""Historical policy registry tests."""

import unittest
from dataclasses import FrozenInstanceError

from sql_toolkit.security_v2.authorization import (
    Principal,
    PrincipalKind,
)
from sql_toolkit.security_v2.limits import (
    ResourceBudget,
    SecurityLimits,
)
from sql_toolkit.security_v2.model import (
    Evidence,
    ObjectIdentity,
)
from sql_toolkit.security_v2.rls import (
    ExpressionKind,
    PolicyCommand,
    PolicyMode,
    PolicyRegistry,
)
from sql_toolkit.security_v2.state import StateStatus


def evidence(line=1):
    return Evidence(
        "fixture.sql",
        line,
        1,
        0,
        "SyntheticPolicy",
    )


class PolicyRegistryTests(unittest.TestCase):

    def setUp(self):
        self.registry = PolicyRegistry()

        self.table = ObjectIdentity(
            "table",
            "public",
            "example",
            generation=1,
        )

    def create(self, **changes):
        values = {
            "relation": self.table,
            "name": "example_read",
            "command": PolicyCommand.SELECT,
            "mode": PolicyMode.PERMISSIVE,
            "principals": (
                Principal(PrincipalKind.PUBLIC),
            ),
            "using": ExpressionKind.CONSTANT_FALSE,
            "with_check": ExpressionKind.ABSENT,
            "evidence": evidence(),
        }

        values.update(changes)

        return self.registry.create(**values)

    def lookup(self):
        return self.registry.lookup(
            self.table,
            "example_read",
        )

    def test_create_policy(self):
        result = self.create()

        self.assertEqual(result.status, StateStatus.APPLIED)
        self.assertEqual(self.registry.active_count, 1)

    def test_policy_generation(self):
        result = self.create()

        self.assertEqual(result.identity.generation, 1)

    def test_duplicate_policy_conflict(self):
        self.create()
        result = self.create()

        self.assertEqual(result.status, StateStatus.CONFLICT)
        self.assertEqual(self.registry.active_count, 1)
        self.assertEqual(self.registry.history_count, 1)

    def test_permissive_mode(self):
        self.create()

        self.assertEqual(
            self.lookup().mode,
            PolicyMode.PERMISSIVE,
        )

    def test_restrictive_mode(self):
        self.create(mode=PolicyMode.RESTRICTIVE)

        self.assertEqual(
            self.lookup().mode,
            PolicyMode.RESTRICTIVE,
        )

    def test_using_and_check_are_distinct(self):
        self.create()

        self.assertEqual(
            self.lookup().using,
            ExpressionKind.CONSTANT_FALSE,
        )

        self.assertEqual(
            self.lookup().with_check,
            ExpressionKind.ABSENT,
        )

    def test_unknown_expression_preserved(self):
        self.create(using=ExpressionKind.UNCLASSIFIED)

        self.assertEqual(
            self.lookup().using,
            ExpressionKind.UNCLASSIFIED,
        )

    def test_null_is_distinct_from_absent(self):
        self.assertNotEqual(
            ExpressionKind.CONSTANT_NULL,
            ExpressionKind.ABSENT,
        )

    def test_public_principal(self):
        self.create()

        self.assertEqual(
            self.lookup().principals[0].kind,
            PrincipalKind.PUBLIC,
        )

    def test_named_principal(self):
        self.create(
            principals=(
                Principal(
                    PrincipalKind.NAMED_ROLE,
                    "reader",
                ),
            )
        )

        self.assertEqual(
            self.lookup().principals[0].name,
            "reader",
        )

    def test_alter_preserves_unspecified_fields(self):
        self.create()

        result = self.registry.alter(
            self.table,
            "example_read",
            evidence(2),
            using=ExpressionKind.UNCLASSIFIED,
        )

        self.assertEqual(result.status, StateStatus.APPLIED)

        state = self.lookup()

        self.assertEqual(state.command, PolicyCommand.SELECT)
        self.assertEqual(state.mode, PolicyMode.PERMISSIVE)
        self.assertEqual(
            state.using,
            ExpressionKind.UNCLASSIFIED,
        )

    def test_alter_command_is_unsupported(self):
        self.create()

        result = self.registry.alter(
            self.table,
            "example_read",
            evidence(2),
            command=PolicyCommand.UPDATE,
        )

        self.assertEqual(
            result.status,
            StateStatus.UNSUPPORTED,
        )

    def test_alter_unknown_policy(self):
        result = self.registry.alter(
            self.table,
            "missing",
            evidence(),
            using=ExpressionKind.CONSTANT_FALSE,
        )

        self.assertEqual(result.status, StateStatus.UNKNOWN)

    def test_drop_policy(self):
        self.create()

        result = self.registry.drop(
            self.table,
            "example_read",
            evidence(2),
        )

        self.assertEqual(result.status, StateStatus.APPLIED)
        self.assertIsNone(self.lookup())

    def test_drop_preserves_history(self):
        self.create()

        self.registry.drop(
            self.table,
            "example_read",
            evidence(2),
        )

        history = self.registry.history()

        self.assertEqual(len(history), 2)
        self.assertIsNotNone(history[-1].before)
        self.assertIsNone(history[-1].after)

    def test_recreated_policy_has_new_generation(self):
        first = self.create()

        self.registry.drop(
            self.table,
            "example_read",
            evidence(2),
        )

        second = self.create(evidence=evidence(3))

        self.assertEqual(second.identity.generation, 2)
        self.assertNotEqual(first.identity, second.identity)

    def test_table_generation_isolation(self):
        first = self.create()

        other = ObjectIdentity(
            "table",
            "public",
            "example",
            generation=2,
        )

        second = self.create(relation=other)

        self.assertNotEqual(first.identity, second.identity)

        self.assertEqual(
            self.registry.active_count,
            2,
        )

    def test_case_sensitive_policy_name(self):
        self.create(name="Example_Read")
        self.create(name="example_read")

        self.assertEqual(self.registry.active_count, 2)

    def test_policy_budget_blocks_mutation(self):
        self.registry = PolicyRegistry(
            ResourceBudget(SecurityLimits(max_policies=0))
        )

        result = self.create()

        self.assertEqual(
            result.status,
            StateStatus.LIMIT_REACHED,
        )

        self.assertEqual(self.registry.active_count, 0)
        self.assertEqual(self.registry.history_count, 0)

    def test_evidence_budget_is_atomic(self):
        self.registry = PolicyRegistry(
            ResourceBudget(SecurityLimits(max_evidence=0))
        )

        self.create()

        self.assertEqual(
            self.registry.budget.used["policies"],
            0,
        )

        self.assertEqual(self.registry.active_count, 0)

    def test_expression_budget_blocks_mutation(self):
        self.registry = PolicyRegistry(
            ResourceBudget(
                SecurityLimits(max_expression_nodes=0)
            )
        )

        result = self.create()

        self.assertEqual(
            result.status,
            StateStatus.LIMIT_REACHED,
        )

        self.assertEqual(self.registry.active_count, 0)

    def test_alter_budget_preserves_previous_state(self):
        self.registry = PolicyRegistry(
            ResourceBudget(
                SecurityLimits(max_declarations=1)
            )
        )

        self.create()

        result = self.registry.alter(
            self.table,
            "example_read",
            evidence(2),
            using=ExpressionKind.UNCLASSIFIED,
        )

        self.assertEqual(
            result.status,
            StateStatus.LIMIT_REACHED,
        )

        self.assertEqual(
            self.lookup().using,
            ExpressionKind.CONSTANT_FALSE,
        )

    def test_history_preserves_evidence(self):
        self.create()

        self.registry.alter(
            self.table,
            "example_read",
            evidence(10),
            using=ExpressionKind.UNCLASSIFIED,
        )

        history = self.registry.history()

        self.assertEqual(history[0].evidence.line, 1)
        self.assertEqual(history[1].evidence.line, 10)

    def test_state_is_immutable(self):
        self.create()

        with self.assertRaises(FrozenInstanceError):
            self.lookup().mode = PolicyMode.RESTRICTIVE

    def test_no_effectiveness_claim(self):
        self.create()

        report = self.registry.accounting()

        for key in (
            "policy_effectiveness_verified",
            "tenant_isolation_verified",
            "live_database_verified",
            "sql_executed",
            "database_modified",
        ):
            self.assertFalse(report[key])


if __name__ == "__main__":
    unittest.main()
