"""Strict diagnostic contract regression tests."""

import json
import unittest

from sql_toolkit.security_v2.diagnostic_catalog import (
    expected_rule_source,
    get_rule,
)
from sql_toolkit.security_v2.validation_contract import (
    validate_response,
)
from sql_toolkit.security_v2.validation_engine import (
    SecurityValidationEngine,
)
from sql_toolkit.security_v2.validation_model import (
    MigrationSource,
)

TABLE = "CREATE TABLE public.orders (id int);"

ENABLE = (
    "ALTER TABLE public.orders "
    "ENABLE ROW LEVEL SECURITY;"
)


class ContractHardeningTests(unittest.TestCase):

    def payload(self, source=TABLE):
        result = SecurityValidationEngine().review((
            MigrationSource("001.sql", source),
        ))

        self.assertTrue(result.contract_valid)

        return json.loads(result.response)

    def validate(self, payload):
        return validate_response(
            json.dumps(payload),
            200000,
        )

    def test_valid_generated_report(self):
        self.assertEqual(
            self.validate(self.payload()),
            (),
        )

    def test_duplicate_root_key_rejected(self):
        payload = self.payload()
        raw = json.dumps(payload)

        raw = (
            raw[:-1]
            + ',"scope":"historical_migrations"}'
        )

        self.assertIn(
            "invalid_json",
            validate_response(raw, 200000),
        )

    def test_duplicate_nested_key_rejected(self):
        raw = (
            '{"identity":{"name":"a","name":"b"}}'
        )

        self.assertIn(
            "invalid_json",
            validate_response(raw, 200000),
        )

    def test_nonfinite_numbers_rejected(self):
        for constant in (
            "NaN",
            "Infinity",
            "-Infinity",
        ):
            with self.subTest(constant=constant):
                raw = '{"number":' + constant + '}'

                self.assertIn(
                    "invalid_json",
                    validate_response(raw, 200000),
                )

    def test_rule_category_mismatch(self):
        payload = self.payload()

        payload["current_findings"][0][
            "category"
        ] = "FUNC"

        self.assertIn(
            "rule_category_mismatch",
            self.validate(payload),
        )

    def test_rule_source_mismatch(self):
        payload = self.payload()

        payload["current_findings"][0][
            "source"
        ] = "object"

        self.assertIn(
            "rule_source_mismatch",
            self.validate(payload),
        )

    def test_invalid_severity(self):
        payload = self.payload()

        payload["current_findings"][0][
            "severity"
        ] = "undefined"

        self.assertIn(
            "invalid_finding_severity",
            self.validate(payload),
        )

    def test_invalid_confidence(self):
        payload = self.payload()

        payload["current_findings"][0][
            "confidence"
        ] = "verified_runtime"

        self.assertIn(
            "invalid_finding_confidence",
            self.validate(payload),
        )

    def test_invalid_finding_kind(self):
        payload = self.payload()

        payload["current_findings"][0][
            "kind"
        ] = "invalid"

        self.assertIn(
            "invalid_finding_kind",
            self.validate(payload),
        )

    def test_invalid_identity(self):
        payload = self.payload()

        payload["current_findings"][0][
            "identity"
        ] = []

        self.assertIn(
            "invalid_identity",
            self.validate(payload),
        )

    def test_invalid_generation(self):
        payload = self.payload()

        payload["current_findings"][0][
            "identity"
        ]["generation"] = True

        self.assertIn(
            "invalid_identity",
            self.validate(payload),
        )

    def test_invalid_limitations(self):
        payload = self.payload()

        payload["current_findings"][0][
            "limitations"
        ] = [None]

        self.assertIn(
            "invalid_limitations",
            self.validate(payload),
        )

    def test_empty_message_rejected(self):
        payload = self.payload()

        payload["current_findings"][0][
            "message"
        ] = ""

        self.assertIn(
            "invalid_finding_message",
            self.validate(payload),
        )

    def test_unexpected_current_direction(self):
        payload = self.payload()

        payload["current_findings"][0][
            "direction"
        ] = "review_required"

        self.assertIn(
            "unexpected_change_direction",
            self.validate(payload),
        )

    def test_invalid_historical_direction(self):
        payload = self.payload(
            TABLE + ENABLE
            + "ALTER TABLE public.orders "
            + "DISABLE ROW LEVEL SECURITY;"
        )

        self.assertTrue(
            payload["historical_changes"]
        )

        payload["historical_changes"][0][
            "direction"
        ] = None

        self.assertIn(
            "invalid_change_direction",
            self.validate(payload),
        )

    def test_rule_source_catalog(self):
        expected = {
            "SEC-RLS-001": "rls",
            "SEC-FUNC-001": "object",
            "SEC-VIEW-001": "object",
            "SEC-API-001": "supabase",
            "SEC-ROLE-001": "supabase",
            "SEC-STORAGE-001": "supabase",
            "SEC-RT-001": "supabase",
            "SEC-MANAGED-001": "supabase",
            "SEC-TENANT-001": "supabase",
            "SEC-CHANGE-001": "change",
        }

        for rule_id, source in expected.items():
            with self.subTest(rule_id=rule_id):
                self.assertEqual(
                    expected_rule_source(
                        get_rule(rule_id)
                    ),
                    source,
                )

    def test_serialization_repeatability(self):
        engine = SecurityValidationEngine()

        sources = (
            MigrationSource("001.sql", TABLE),
        )

        first = engine.review(sources)
        second = engine.review(sources)

        self.assertEqual(
            first.response,
            second.response,
        )

        self.assertTrue(first.contract_valid)

    def test_serialization_preserves_both_categories(self):
        payload = self.payload(
            TABLE + ENABLE
            + "ALTER TABLE public.orders "
            + "DISABLE ROW LEVEL SECURITY;"
        )

        self.assertTrue(payload["current_findings"])
        self.assertTrue(payload["historical_changes"])

        self.assertEqual(
            self.validate(payload),
            (),
        )


if __name__ == "__main__":
    unittest.main()
