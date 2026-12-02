"""Authorization declaration registry invariants."""

import unittest
from dataclasses import FrozenInstanceError

from sql_toolkit.security_v2.authorization import (
    AuthorizationRegistry,
    Principal,
    PrincipalKind,
    RoleAttributes,
)
from sql_toolkit.security_v2.limits import (
    ResourceBudget,
    SecurityLimits,
)
from sql_toolkit.security_v2.model import Evidence
from sql_toolkit.security_v2.state import StateStatus


def evidence(line=1):
    return Evidence(
        file="authorization_fixture.sql",
        line=line,
        column=1,
        offset=0,
        statement_type="SyntheticDeclaration",
    )


class PrincipalTests(unittest.TestCase):

    def test_public_is_distinct_from_named_role(self):
        public = Principal(PrincipalKind.PUBLIC)
        named = Principal(
            PrincipalKind.NAMED_ROLE, "PUBLIC"
        )

        self.assertNotEqual(public, named)

    def test_named_role_requires_name(self):
        with self.assertRaises(ValueError):
            Principal(PrincipalKind.NAMED_ROLE)

    def test_public_rejects_name(self):
        with self.assertRaises(ValueError):
            Principal(PrincipalKind.PUBLIC, "reader")

    def test_case_sensitive_principal(self):
        self.assertNotEqual(
            Principal(PrincipalKind.NAMED_ROLE, "Reader"),
            Principal(PrincipalKind.NAMED_ROLE, "reader"),
        )


class AuthorizationRegistryTests(unittest.TestCase):

    def setUp(self):
        self.registry = AuthorizationRegistry()

    def create(self, name, line=1, **attributes):
        return self.registry.create_role(
            name,
            RoleAttributes(**attributes),
            evidence(line),
        )

    def test_create_role(self):
        result = self.create("reader", can_login=False)

        self.assertEqual(result.status, StateStatus.APPLIED)
        self.assertEqual(result.identity.generation, 1)
        self.assertEqual(self.registry.active_role_count, 1)

    def test_unknown_attributes_are_preserved(self):
        self.create("reader")

        attributes = self.registry.lookup_role(
            "reader"
        ).attributes

        self.assertIsNone(attributes.can_login)
        self.assertIsNone(attributes.inherit)
        self.assertIsNone(attributes.bypass_rls)

    def test_invalid_attribute(self):
        with self.assertRaises(ValueError):
            RoleAttributes(can_login="false")

    def test_immutable_attributes(self):
        attributes = RoleAttributes(can_login=False)

        with self.assertRaises(FrozenInstanceError):
            attributes.can_login = True

    def test_role_identity_preserves_dots(self):
        result = self.create("Example.Reader")

        self.assertEqual(
            result.identity.name,
            "Example.Reader",
        )

    def test_case_sensitive_roles(self):
        self.create("Reader")
        self.create("reader")

        self.assertEqual(self.registry.active_role_count, 2)

    def test_duplicate_role_is_conflict(self):
        self.create("reader")

        result = self.create("reader")

        self.assertEqual(result.status, StateStatus.CONFLICT)
        self.assertEqual(self.registry.active_role_count, 1)

    def test_alter_preserves_unspecified_attributes(self):
        self.create(
            "reader",
            can_login=False,
            inherit=True,
        )

        self.registry.alter_role(
            "reader",
            evidence(2),
            inherit=False,
        )

        state = self.registry.lookup_role("reader")

        self.assertIs(state.attributes.can_login, False)
        self.assertIs(state.attributes.inherit, False)

    def test_unknown_role_is_not_invented(self):
        result = self.registry.alter_role(
            "missing",
            evidence(),
            can_login=False,
        )

        self.assertEqual(result.status, StateStatus.UNKNOWN)
        self.assertEqual(self.registry.active_role_count, 0)

    def test_unsupported_role_attribute(self):
        self.create("reader")

        result = self.registry.alter_role(
            "reader",
            evidence(2),
            unknown_attribute=True,
        )

        self.assertEqual(
            result.status,
            StateStatus.UNSUPPORTED,
        )

        self.assertEqual(len(self.registry.role_history()), 1)

    def test_drop_role(self):
        self.create("reader")

        result = self.registry.drop_role(
            "reader",
            evidence(2),
        )

        self.assertEqual(result.status, StateStatus.APPLIED)
        self.assertIsNone(
            self.registry.lookup_role("reader")
        )

    def test_recreated_role_has_new_generation(self):
        first = self.create("reader")

        self.registry.drop_role(
            "reader",
            evidence(2),
        )

        second = self.create("reader", line=3)

        self.assertNotEqual(
            first.identity,
            second.identity,
        )

        self.assertEqual(second.identity.generation, 2)

    def test_membership_declaration(self):
        self.create("reader")
        self.create("member", line=2)

        result = self.registry.record_membership(
            "reader",
            "member",
            True,
            evidence(3),
        )

        self.assertEqual(result.status, StateStatus.APPLIED)
        self.assertEqual(self.registry.membership_count, 1)

    def test_noinherit_does_not_remove_membership(self):
        self.create("reader")

        self.create(
            "member",
            line=2,
            inherit=False,
        )

        self.registry.record_membership(
            "reader",
            "member",
            True,
            evidence(3),
        )

        declaration = self.registry.membership_history()[0]

        self.assertTrue(declaration.is_grant)
        self.assertFalse(
            self.registry.lookup_role(
                "member"
            ).attributes.inherit
        )

    def test_revocation_preserves_historical_declaration(self):
        self.create("reader")
        self.create("member", line=2)

        for index, action in enumerate(
            (True, False),
            start=3,
        ):
            self.registry.record_membership(
                "reader",
                "member",
                action,
                evidence(index),
            )

        history = self.registry.membership_history()

        self.assertEqual(len(history), 2)
        self.assertTrue(history[0].is_grant)
        self.assertFalse(history[1].is_grant)

    def test_unresolved_membership_is_not_invented(self):
        self.create("reader")

        result = self.registry.record_membership(
            "reader",
            "missing",
            True,
            evidence(2),
        )

        self.assertEqual(result.status, StateStatus.UNKNOWN)
        self.assertEqual(self.registry.membership_count, 0)

    def test_self_membership_is_conflict(self):
        self.create("reader")

        result = self.registry.record_membership(
            "reader",
            "reader",
            True,
            evidence(2),
        )

        self.assertEqual(result.status, StateStatus.CONFLICT)
        self.assertEqual(self.registry.membership_count, 0)

    def test_membership_identity_preserves_generation(self):
        self.create("reader")
        self.create("member", line=2)

        self.registry.record_membership(
            "reader",
            "member",
            True,
            evidence(3),
        )

        old = self.registry.membership_history()[0]

        self.registry.drop_role("reader", evidence(4))
        self.create("reader", line=5)

        current = self.registry.lookup_role("reader")

        self.assertNotEqual(
            old.granted_role,
            current.identity,
        )

    def test_role_budget_prevents_mutation(self):
        self.registry = AuthorizationRegistry(
            ResourceBudget(
                SecurityLimits(max_objects=0)
            )
        )

        result = self.create("reader")

        self.assertEqual(
            result.status,
            StateStatus.LIMIT_REACHED,
        )

        self.assertEqual(self.registry.active_role_count, 0)
        self.assertEqual(len(self.registry.role_history()), 0)

    def test_membership_budget_prevents_mutation(self):
        self.registry = AuthorizationRegistry(
            ResourceBudget(
                SecurityLimits(max_memberships=0)
            )
        )

        self.create("reader")
        self.create("member")

        result = self.registry.record_membership(
            "reader",
            "member",
            True,
            evidence(3),
        )

        self.assertEqual(
            result.status,
            StateStatus.LIMIT_REACHED,
        )

        self.assertEqual(self.registry.membership_count, 0)
        self.assertEqual(
            self.registry.budget.used["memberships"],
            0,
        )

    def test_shared_budget(self):
        budget = ResourceBudget(
            SecurityLimits(max_objects=1)
        )

        first = AuthorizationRegistry(budget)
        second = AuthorizationRegistry(budget)

        first.create_role(
            "reader",
            RoleAttributes(),
            evidence(),
        )

        result = second.create_role(
            "member",
            RoleAttributes(),
            evidence(2),
        )

        self.assertEqual(
            result.status,
            StateStatus.LIMIT_REACHED,
        )

    def test_deterministic_role_order(self):
        self.create("zebra")
        self.create("accounts")

        self.assertEqual(
            [
                role.identity.name
                for role in self.registry.active_roles()
            ],
            ["accounts", "zebra"],
        )

    def test_no_effective_authorization_claim(self):
        report = self.registry.accounting()

        self.assertFalse(
            report["membership_effective_verified"]
        )

        self.assertFalse(
            report["effective_permissions_verified"]
        )

        self.assertFalse(report["sql_executed"])
        self.assertFalse(report["database_modified"])


if __name__ == "__main__":
    unittest.main()
