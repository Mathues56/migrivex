"""Security V2 foundation and resource invariants."""

import unittest
from dataclasses import FrozenInstanceError

from sql_toolkit.security_v2.limits import (
    ResourceBudget,
    SecurityLimits,
)
from sql_toolkit.security_v2.model import (
    Confidence,
    Evidence,
    FindingKind,
    ObjectIdentity,
    SecurityFinding,
    Severity,
)


class ObjectIdentityTests(unittest.TestCase):

    def test_schema_isolation(self):
        self.assertNotEqual(
            ObjectIdentity("table", "public", "orders"),
            ObjectIdentity("table", "private", "orders"),
        )

    def test_case_sensitive_identity(self):
        self.assertNotEqual(
            ObjectIdentity("table", "public", "Orders"),
            ObjectIdentity("table", "public", "orders"),
        )

    def test_function_overloads(self):
        self.assertNotEqual(
            ObjectIdentity("function", "public", "f", ("int",)),
            ObjectIdentity("function", "public", "f", ("text",)),
        )

    def test_unknown_and_empty_signature(self):
        self.assertNotEqual(
            ObjectIdentity("function", "public", "f", None),
            ObjectIdentity("function", "public", "f", ()),
        )

    def test_historical_generation(self):
        self.assertNotEqual(
            ObjectIdentity(
                "table", "public", "orders", generation=1
            ),
            ObjectIdentity(
                "table", "public", "orders", generation=2
            ),
        )

    def test_immutable_identity(self):
        identity = ObjectIdentity("table", "public", "orders")

        with self.assertRaises(FrozenInstanceError):
            identity.name = "customers"

    def test_invalid_generation(self):
        with self.assertRaises(ValueError):
            ObjectIdentity(
                "table", "public", "orders", generation=0
            )


class EvidenceTests(unittest.TestCase):

    def test_invalid_location(self):
        with self.assertRaises(ValueError):
            Evidence("fixture.sql", 0, 1, 0, "CreateStmt")

    def test_invalid_offset(self):
        with self.assertRaises(ValueError):
            Evidence("fixture.sql", 1, 1, -1, "CreateStmt")

    def test_finding_requires_evidence(self):
        with self.assertRaises(ValueError):
            SecurityFinding(
                rule_id="SEC-TEST-001",
                identity=ObjectIdentity(
                    "table", "public", "orders"
                ),
                kind=FindingKind.OBSERVATION,
                severity=Severity.INFO,
                confidence=Confidence.STATIC_EVIDENCE,
                message="Synthetic finding",
                evidence=(),
            )


class ResourceBudgetTests(unittest.TestCase):

    def test_exact_limit(self):
        budget = ResourceBudget(
            SecurityLimits(max_objects=2)
        )

        self.assertTrue(budget.reserve("objects", 2))
        self.assertEqual(budget.remaining("objects"), 0)
        self.assertTrue(budget.complete)

    def test_limit_blocks_mutation(self):
        budget = ResourceBudget(
            SecurityLimits(max_objects=2)
        )

        for _ in range(10):
            budget.reserve("objects")

        self.assertEqual(budget.used["objects"], 2)
        self.assertFalse(budget.complete)
        self.assertIn(
            "objects_limit",
            budget.truncation_reasons,
        )

    def test_zero_budget(self):
        budget = ResourceBudget(
            SecurityLimits(max_evidence=0)
        )

        self.assertFalse(budget.reserve("evidence"))
        self.assertEqual(budget.used["evidence"], 0)

    def test_atomic_reservation(self):
        budget = ResourceBudget(
            SecurityLimits(
                max_objects=10,
                max_evidence=0,
            )
        )

        self.assertFalse(
            budget.reserve_many(objects=1, evidence=1)
        )

        self.assertEqual(budget.used["objects"], 0)
        self.assertEqual(budget.used["evidence"], 0)

    def test_successful_atomic_reservation(self):
        budget = ResourceBudget()

        self.assertTrue(
            budget.reserve_many(objects=2, evidence=3)
        )

        self.assertEqual(budget.used["objects"], 2)
        self.assertEqual(budget.used["evidence"], 3)

    def test_invalid_limits(self):
        for invalid in (-1, True, 1.5, "10"):
            with (
                self.subTest(invalid=invalid),
                self.assertRaises(ValueError),
            ):
                SecurityLimits(max_files=invalid)

    def test_invalid_reservation(self):
        budget = ResourceBudget()

        for invalid in (-1, True, 1.5, "10"):
            with (
                self.subTest(invalid=invalid),
                self.assertRaises(ValueError),
            ):
                budget.reserve("objects", invalid)

        self.assertEqual(budget.used["objects"], 0)

    def test_unknown_resource(self):
        budget = ResourceBudget()

        with self.assertRaises(ValueError):
            budget.reserve("unknown_resource")

    def test_invalid_transaction_is_atomic(self):
        budget = ResourceBudget()

        with self.assertRaises(ValueError):
            budget.reserve_many(objects=1, evidence=-1)

        self.assertEqual(budget.used["objects"], 0)

    def test_snapshot_does_not_mutate_budget(self):
        budget = ResourceBudget()
        snapshot = budget.snapshot()

        snapshot["used"]["objects"] = 999

        self.assertEqual(budget.used["objects"], 0)

    def test_used_is_read_only(self):
        budget = ResourceBudget()

        with self.assertRaises(TypeError):
            budget.used["objects"] = 999

    def test_deterministic_truncation_reasons(self):
        budget = ResourceBudget(
            SecurityLimits(
                max_objects=0,
                max_evidence=0,
            )
        )

        budget.reserve_many(objects=1, evidence=1)

        self.assertEqual(
            budget.truncation_reasons,
            ("evidence_limit", "objects_limit"),
        )

    def test_zero_reservation(self):
        budget = ResourceBudget(
            SecurityLimits(max_objects=0)
        )

        self.assertTrue(budget.reserve("objects", 0))
        self.assertTrue(budget.complete)

    def test_budget_instances_are_independent(self):
        first = ResourceBudget()
        second = ResourceBudget()

        first.reserve("objects")

        self.assertEqual(second.used["objects"], 0)


if __name__ == "__main__":
    unittest.main()
