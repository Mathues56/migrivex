"""Integrated security validation and report integrity tests."""

import json
import unittest

from sql_toolkit.security_v2.limits import SecurityLimits
from sql_toolkit.security_v2.model import EnvironmentProfile
from sql_toolkit.security_v2.supabase_context import SupabaseContext
from sql_toolkit.security_v2.validation_contract import validate_response
from sql_toolkit.security_v2.validation_engine import SecurityValidationEngine
from sql_toolkit.security_v2.validation_model import (
    MigrationSource,
    ValidationOptions,
    ValidationStatus,
)

TABLE = "CREATE TABLE public.example (id bigint);"

ENABLE = (
    "ALTER TABLE public.example "
    "ENABLE ROW LEVEL SECURITY;"
)

POLICY = (
    "CREATE POLICY sample ON public.example "
    "USING (false);"
)

FUNCTION = (
    "CREATE FUNCTION public.example() "
    "RETURNS integer LANGUAGE sql "
    "SECURITY DEFINER AS 'SELECT 1';"
)


def migration(source, filename="001.sql"):
    return MigrationSource(filename, source)


class ValidationEngineTests(unittest.TestCase):

    def review(self, source, **options):
        return SecurityValidationEngine(
            **options
        ).review((migration(source),))

    def test_empty_input(self):
        result = SecurityValidationEngine().review(())

        self.assertEqual(
            result.status, ValidationStatus.EMPTY
        )

        self.assertIn(
            "no_migrations",
            result.coverage.reasons,
        )

    def test_empty_sql(self):
        result = self.review("")

        self.assertEqual(
            result.status, ValidationStatus.PARTIAL
        )

    def test_comments_only(self):
        result = self.review("-- comment")

        self.assertIn(
            "no_statements",
            result.coverage.reasons,
        )

    def test_complete_supported_history(self):
        result = self.review(TABLE + ENABLE + POLICY)

        self.assertEqual(
            result.status, ValidationStatus.ANALYZED
        )

        self.assertTrue(result.contract_valid)

    def test_complete_does_not_mean_safe(self):
        result = self.review(TABLE)

        self.assertEqual(
            result.status, ValidationStatus.ANALYZED
        )

        self.assertFalse(
            result.effective_permissions_verified
        )

        self.assertTrue(
            result.diagnostics.entries
        )

    def test_multiple_migrations(self):
        result = SecurityValidationEngine().review((
            migration(TABLE, "001.sql"),
            migration(ENABLE, "002.sql"),
            migration(POLICY, "003.sql"),
        ))

        self.assertEqual(
            result.coverage.files_analyzed, 3
        )

        self.assertEqual(
            result.coverage.statements_applied, 3
        )

    def test_duplicate_filenames(self):
        result = SecurityValidationEngine().review((
            migration(TABLE),
            migration(ENABLE),
        ))

        self.assertIn(
            "duplicate_migration_filename",
            result.coverage.reasons,
        )

        self.assertEqual(
            result.status, ValidationStatus.PARTIAL
        )

    def test_invalid_sql(self):
        result = self.review(
            "CREATE TABLE"
        )

        self.assertEqual(
            result.status, ValidationStatus.PARTIAL
        )

        self.assertFalse(
            result.diagnostics.complete
        )

    def test_unsupported_statement(self):
        result = self.review(
            TABLE
            + "ALTER TABLE public.example "
            "RENAME TO archive;"
        )

        self.assertEqual(
            result.status, ValidationStatus.PARTIAL
        )

        self.assertIn(
            "ingestion_incomplete",
            result.coverage.reasons,
        )

    def test_stop_after_incomplete_migration(self):
        result = SecurityValidationEngine().review((
            migration("CREATE TABLE", "001.sql"),
            migration(TABLE, "002.sql"),
        ))

        self.assertEqual(
            result.coverage.files_attempted, 1
        )

        self.assertEqual(
            result.coverage.files_analyzed, 0
        )

    def test_file_limit(self):
        result = SecurityValidationEngine(
            security_limits=SecurityLimits(
                max_files=1
            )
        ).review((
            migration(TABLE, "001.sql"),
            migration(ENABLE, "002.sql"),
        ))

        self.assertIn(
            "migration_file_limit",
            result.coverage.reasons,
        )

    def test_byte_limit(self):
        result = self.review(
            TABLE,
            security_limits=SecurityLimits(
                max_bytes=1
            ),
        )

        self.assertIn(
            "migration_byte_limit",
            result.coverage.reasons,
        )

    def test_work_limit(self):
        result = self.review(
            TABLE + POLICY,
            options=ValidationOptions(
                max_analysis_work=0
            ),
        )

        self.assertIn(
            "analysis_work_limit",
            result.coverage.reasons,
        )

        self.assertEqual(
            result.coverage.analysis_work_reserved,
            0,
        )

    def test_work_never_exceeds_limit(self):
        result = self.review(
            TABLE + ENABLE + POLICY + FUNCTION,
            options=ValidationOptions(
                max_analysis_work=5
            ),
        )

        self.assertLessEqual(
            result.coverage.analysis_work_reserved,
            5,
        )

    def test_zero_finding_limit(self):
        result = self.review(
            TABLE,
            options=ValidationOptions(
                max_findings=0
            ),
        )

        self.assertEqual(
            result.diagnostics.entries, ()
        )

        self.assertEqual(
            result.status, ValidationStatus.PARTIAL
        )

    def test_small_response_limit(self):
        result = self.review(
            TABLE,
            options=ValidationOptions(
                max_response_bytes=1
            ),
        )

        self.assertIsNone(result.response)
        self.assertFalse(result.contract_valid)

        self.assertIn(
            "response_metadata_limit",
            result.coverage.reasons,
        )

    def test_response_size(self):
        result = self.review(
            TABLE + FUNCTION,
            options=ValidationOptions(
                max_response_bytes=1200
            ),
        )

        self.assertIsNotNone(result.response)

        self.assertLessEqual(
            len(result.response.encode("utf-8")),
            1200,
        )

    def test_separate_execution_state(self):
        engine = SecurityValidationEngine()

        first = engine.review((
            migration(TABLE + FUNCTION),
        ))

        second = engine.review((
            migration(TABLE),
        ))

        first_rules = {
            item.finding.rule_id
            for item in first.diagnostics.entries
        }

        second_rules = {
            item.finding.rule_id
            for item in second.diagnostics.entries
        }

        self.assertIn(
            "SEC-FUNC-001", first_rules
        )

        self.assertNotIn(
            "SEC-FUNC-001", second_rules
        )

    def test_repeatability(self):
        engine = SecurityValidationEngine()

        inputs = (
            migration(TABLE + FUNCTION),
        )

        self.assertEqual(
            engine.review(inputs),
            engine.review(inputs),
        )

    def test_supabase_explicit_profile(self):
        result = self.review(
            TABLE,
            context=SupabaseContext(
                EnvironmentProfile.SUPABASE_MANAGED,
                True,
                ("public",),
            ),
        )

        rules = {
            item.finding.rule_id
            for item in result.diagnostics.entries
        }

        self.assertIn("SEC-API-001", rules)

        self.assertEqual(
            result.status, ValidationStatus.PARTIAL
        )

    def test_no_implicit_supabase_profile(self):
        result = self.review(TABLE)

        self.assertNotIn(
            "supabase",
            result.diagnostics.sources,
        )

    def test_historical_changes_are_separated(self):
        result = self.review(
            TABLE + ENABLE
            + "ALTER TABLE public.example "
            "DISABLE ROW LEVEL SECURITY;"
        )

        payload = json.loads(result.response)

        self.assertTrue(
            payload["historical_changes"]
        )

        self.assertTrue(
            payload["current_findings"]
        )

    def test_literal_values_not_serialized(self):
        result = self.review(
            TABLE + ENABLE
            + "CREATE POLICY sample ON public.example "
            "USING ('synthetic-private-value' = 'sample');"
        )

        self.assertNotIn(
            "synthetic-private-value",
            result.response,
        )

    def test_no_runtime_security_claim(self):
        result = self.review(TABLE)

        for field in (
            "effective_permissions_verified",
            "tenant_isolation_verified",
            "live_database_verified",
            "sql_executed",
            "database_modified",
        ):
            self.assertFalse(
                getattr(result, field)
            )

    def test_invalid_options(self):
        for value in (-1, True, "10", 1.5):
            with (
                self.subTest(value=value),
                self.assertRaises(ValueError),
            ):
                ValidationOptions(
                    max_analysis_work=value
                )

    def test_invalid_filename(self):
        for filename in (
            "",
            "../001.sql",
            "migration.txt",
            "folder/001.sql",
            "line" + chr(10) + ".sql",
        ):
            with (
                self.subTest(filename=filename),
                self.assertRaises(ValueError),
            ):
                migration(TABLE, filename)

    def test_invalid_source_type(self):
        with self.assertRaises(TypeError):
            migration(None)

    def test_mutable_input_rejected(self):
        with self.assertRaises(TypeError):
            SecurityValidationEngine().review(
                [migration(TABLE)]
            )


class ResponseContractTests(unittest.TestCase):

    def payload(self):
        result = SecurityValidationEngine().review((
            migration(TABLE),
        ))

        return json.loads(result.response)

    def validate(self, payload):
        return validate_response(
            json.dumps(payload),
            200000,
        )

    def test_valid_contract(self):
        self.assertEqual(
            self.validate(self.payload()),
            (),
        )

    def test_invalid_json(self):
        self.assertIn(
            "invalid_json",
            validate_response("{", 1000),
        )

    def test_invalid_root(self):
        self.assertIn(
            "invalid_report_structure",
            validate_response("[]", 1000),
        )

    def test_response_byte_limit(self):
        self.assertIn(
            "response_bytes_exceeded",
            validate_response("{}", 1),
        )

    def test_invalid_verification_claim(self):
        payload = self.payload()
        payload["live_database_verified"] = True

        self.assertIn(
            "invalid_verification_claim",
            self.validate(payload),
        )

    def test_invalid_counts(self):
        payload = self.payload()
        payload["returned_findings"] = -1

        self.assertIn(
            "invalid_finding_counts",
            self.validate(payload),
        )

    def test_inconsistent_counts(self):
        payload = self.payload()
        payload["returned_findings"] += 1

        self.assertIn(
            "inconsistent_finding_counts",
            self.validate(payload),
        )

    def test_hidden_truncation(self):
        payload = self.payload()
        payload["complete"] = True
        payload["omitted_findings"] = 1

        self.assertIn(
            "hidden_truncation",
            self.validate(payload),
        )

    def test_missing_evidence(self):
        payload = self.payload()

        payload["current_findings"][0]["evidence"] = []

        self.assertIn(
            "missing_evidence",
            self.validate(payload),
        )

    def test_invalid_evidence_location(self):
        payload = self.payload()

        payload["current_findings"][0]["evidence"][0][
            "line"
        ] = 0

        self.assertIn(
            "invalid_evidence",
            self.validate(payload),
        )

    def test_unknown_rule(self):
        payload = self.payload()

        payload["current_findings"][0][
            "rule_id"
        ] = "SEC-UNKNOWN-001"

        self.assertIn(
            "unknown_rule",
            self.validate(payload),
        )

    def test_historical_rule_mismatch(self):
        payload = self.payload()

        payload["current_findings"][0][
            "rule_id"
        ] = "SEC-CHANGE-001"

        self.assertIn(
            "historical_source_mismatch",
            self.validate(payload),
        )

    def test_missing_verification_flag(self):
        payload = self.payload()

        del payload["sql_executed"]

        self.assertIn(
            "invalid_verification_claim",
            self.validate(payload),
        )

    def test_conflicting_coverage(self):
        payload = self.payload()

        payload["complete"] = True
        payload["reasons"] = ["synthetic_reason"]

        self.assertIn(
            "conflicting_coverage_state",
            self.validate(payload),
        )


if __name__ == "__main__":
    unittest.main()
