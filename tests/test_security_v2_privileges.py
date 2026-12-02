"""Privilege registry and resource invariants."""

import unittest
from dataclasses import FrozenInstanceError, replace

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
from sql_toolkit.security_v2.privileges import (
    PrivilegeAction,
    PrivilegeDeclaration,
    PrivilegeRegistry,
    PrivilegeScope,
)
from sql_toolkit.security_v2.state import StateStatus


def fixture(**changes):
    values = {
        "target": ObjectIdentity(
            "table", "public", "example", generation=1
        ),
        "principal": Principal(
            PrincipalKind.NAMED_ROLE, "reader"
        ),
        "action": PrivilegeAction.GRANT,
        "operation": "SELECT",
        "evidence": Evidence(
            "fixture.sql", 1, 1, 0, "GrantStmt"
        ),
    }

    values.update(changes)

    return PrivilegeDeclaration(**values)


class PrivilegeRegistryTests(unittest.TestCase):

    def setUp(self):
        self.registry = PrivilegeRegistry()

    def test_record_table_privilege(self):
        declaration = fixture()

        result = self.registry.record(declaration)

        self.assertEqual(result, StateStatus.APPLIED)
        self.assertEqual(self.registry.count, 1)

    def test_object_scope(self):
        self.assertEqual(
            fixture().scope,
            PrivilegeScope.OBJECT,
        )

    def test_column_scope(self):
        self.assertEqual(
            fixture(columns=("id",)).scope,
            PrivilegeScope.COLUMN,
        )

    def test_column_and_table_are_distinct(self):
        table = fixture()
        column = fixture(columns=("id",))

        self.assertNotEqual(table, column)

    def test_column_identity_preserved(self):
        declaration = fixture(
            columns=("Example.Name", "example.name")
        )

        self.registry.record(declaration)

        self.assertEqual(
            self.registry.history()[0].columns,
            ("Example.Name", "example.name"),
        )

    def test_public_principal(self):
        declaration = fixture(
            principal=Principal(PrincipalKind.PUBLIC)
        )

        self.assertEqual(
            self.registry.record(declaration),
            StateStatus.APPLIED,
        )

    def test_public_and_named_role_are_distinct(self):
        public = fixture(
            principal=Principal(PrincipalKind.PUBLIC)
        )

        named = fixture(
            principal=Principal(
                PrincipalKind.NAMED_ROLE, "PUBLIC"
            )
        )

        self.assertNotEqual(public, named)

    def test_revoke_preserves_previous_declaration(self):
        grant = fixture()

        revoke = replace(
            grant,
            action=PrivilegeAction.REVOKE,
        )

        self.registry.record(grant)
        self.registry.record(revoke)

        self.assertEqual(
            self.registry.history(),
            (grant, revoke),
        )

    def test_column_revoke_preserves_table_grant_history(self):
        grant = fixture()

        revoke = replace(
            grant,
            action=PrivilegeAction.REVOKE,
            columns=("name",),
        )

        self.registry.record(grant)
        self.registry.record(revoke)

        self.assertEqual(self.registry.count, 2)
        self.assertIsNone(
            self.registry.history()[0].columns
        )

    def test_schema_privilege(self):
        declaration = fixture(
            target=ObjectIdentity(
                "schema", None, "example"
            ),
            operation="USAGE",
        )

        self.assertEqual(
            self.registry.record(declaration),
            StateStatus.APPLIED,
        )

    def test_function_signature_is_preserved(self):
        declaration = fixture(
            target=ObjectIdentity(
                "function",
                "public",
                "example",
                ("integer",),
            ),
            operation="EXECUTE",
        )

        self.registry.record(declaration)

        self.assertEqual(
            self.registry.history()[0].target.signature,
            ("integer",),
        )

    def test_function_overloads_are_indexed_separately(self):
        first = fixture(
            target=ObjectIdentity(
                "function", "public", "f", ("integer",)
            ),
            operation="EXECUTE",
        )

        second = replace(
            first,
            target=ObjectIdentity(
                "function", "public", "f", ("text",)
            ),
        )

        self.registry.record(first)
        self.registry.record(second)

        self.assertEqual(
            self.registry.for_target(first.target),
            (first,),
        )

        self.assertEqual(
            self.registry.for_target(second.target),
            (second,),
        )

    def test_object_generation_is_preserved(self):
        first = fixture()

        second = replace(
            first,
            target=replace(
                first.target,
                generation=2,
            ),
        )

        self.registry.record(first)
        self.registry.record(second)

        self.assertEqual(
            self.registry.for_target(first.target),
            (first,),
        )

        self.assertEqual(
            self.registry.for_target(second.target),
            (second,),
        )

    def test_role_generation_is_preserved(self):
        first = fixture(
            principal_identity=ObjectIdentity(
                "role", None, "reader", generation=1
            )
        )

        second = replace(
            first,
            principal_identity=ObjectIdentity(
                "role", None, "reader", generation=2
            ),
        )

        self.registry.record(first)
        self.registry.record(second)

        self.assertEqual(
            self.registry.for_principal(
                first.principal,
                first.principal_identity,
            ),
            (first,),
        )

    def test_unknown_role_identity_stays_unknown(self):
        declaration = fixture()

        self.registry.record(declaration)

        self.assertIsNone(
            self.registry.history()[0].principal_identity
        )

    def test_unsupported_operation(self):
        declaration = fixture(operation="UNKNOWN")

        self.assertEqual(
            self.registry.record(declaration),
            StateStatus.UNSUPPORTED,
        )

        self.assertEqual(self.registry.count, 0)

    def test_invalid_column_operation(self):
        declaration = fixture(
            operation="TRUNCATE",
            columns=("id",),
        )

        self.assertEqual(
            self.registry.record(declaration),
            StateStatus.UNSUPPORTED,
        )

    def test_invalid_schema_column_scope(self):
        declaration = fixture(
            target=ObjectIdentity(
                "schema", None, "public"
            ),
            operation="USAGE",
            columns=("id",),
        )

        self.assertEqual(
            self.registry.record(declaration),
            StateStatus.UNSUPPORTED,
        )

    def test_all_is_not_expanded_implicitly(self):
        declaration = fixture(operation="ALL")

        self.registry.record(declaration)

        self.assertEqual(self.registry.count, 1)
        self.assertEqual(
            self.registry.history()[0].operation,
            "ALL",
        )

    def test_empty_columns_rejected(self):
        with self.assertRaises(ValueError):
            fixture(columns=())

    def test_duplicate_columns_rejected(self):
        with self.assertRaises(ValueError):
            fixture(columns=("id", "id"))

    def test_principal_identity_mismatch(self):
        with self.assertRaises(ValueError):
            fixture(
                principal_identity=ObjectIdentity(
                    "role", None, "other"
                )
            )

    def test_declaration_is_immutable(self):
        declaration = fixture()

        with self.assertRaises(FrozenInstanceError):
            declaration.operation = "UPDATE"

    def test_privilege_budget_prevents_mutation(self):
        registry = PrivilegeRegistry(
            ResourceBudget(
                SecurityLimits(max_privileges=0)
            )
        )

        declaration = fixture()

        self.assertEqual(
            registry.record(declaration),
            StateStatus.LIMIT_REACHED,
        )

        self.assertEqual(registry.count, 0)
        self.assertEqual(
            registry.for_target(declaration.target),
            (),
        )

    def test_column_budget_counts_columns(self):
        registry = PrivilegeRegistry(
            ResourceBudget(
                SecurityLimits(max_privileges=2)
            )
        )

        declaration = fixture(
            columns=("id", "name", "status")
        )

        self.assertEqual(
            registry.record(declaration),
            StateStatus.LIMIT_REACHED,
        )

        self.assertEqual(registry.count, 0)
        self.assertEqual(
            registry.budget.used["privileges"],
            0,
        )

    def test_evidence_limit_is_atomic(self):
        registry = PrivilegeRegistry(
            ResourceBudget(
                SecurityLimits(max_evidence=0)
            )
        )

        result = registry.record(fixture())

        self.assertEqual(
            result,
            StateStatus.LIMIT_REACHED,
        )

        self.assertEqual(registry.count, 0)
        self.assertEqual(
            registry.budget.used["privileges"],
            0,
        )

    def test_no_effective_permission_claim(self):
        report = self.registry.accounting()

        self.assertFalse(
            report["effective_permissions_verified"]
        )

        self.assertFalse(report["sql_executed"])
        self.assertFalse(report["database_modified"])
        self.assertFalse(
            report["live_database_verified"]
        )


if __name__ == "__main__":
    unittest.main()
