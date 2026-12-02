"""Unified diagnostics contract and integration tests."""

import json
import unittest
from dataclasses import replace

from sql_toolkit.security_v2.change_engine import (
    SecurityChangeEngine,
)
from sql_toolkit.security_v2.change_model import (
    ChangeDirection,
)
from sql_toolkit.security_v2.diagnostic_catalog import (
    RULE_CATALOG,
    get_rule,
    registered_rules,
)
from sql_toolkit.security_v2.diagnostic_model import (
    DiagnosticBatch,
    DiagnosticEntry,
    DiagnosticLimits,
    DiagnosticSource,
)
from sql_toolkit.security_v2.diagnostic_serialization import (
    DiagnosticResponseLimitError,
    serialize_report,
)
from sql_toolkit.security_v2.diagnostics import (
    DiagnosticCollector,
    batch_from_report,
)
from sql_toolkit.security_v2.model import (
    Confidence,
    EnvironmentProfile,
    Evidence,
    FindingKind,
    ObjectIdentity,
    SecurityFinding,
    Severity,
)
from sql_toolkit.security_v2.object_adapter import (
    ObjectSecurityAstAdapter,
)
from sql_toolkit.security_v2.object_rules import (
    ObjectSecurityValidator,
)
from sql_toolkit.security_v2.rls_validation import (
    RlsSemanticValidator,
)
from sql_toolkit.security_v2.supabase_context import (
    SupabaseContext,
)
from sql_toolkit.security_v2.supabase_security import (
    SupabaseSecurityEngine,
)


def sample_finding(**changes):
    finding = SecurityFinding(
        rule_id="SEC-RLS-001",
        identity=ObjectIdentity(
            "table",
            "public",
            "example",
            generation=1,
        ),
        kind=FindingKind.POTENTIAL_RISK,
        severity=Severity.MEDIUM,
        confidence=Confidence.STATIC_EVIDENCE,
        message="Synthetic diagnostic.",
        evidence=(
            Evidence(
                "fixture.sql", 1, 1, 0, "CreateStmt"
            ),
        ),
        limitations=("historical_only",),
    )

    return replace(finding, **changes)


def entry(**changes):
    return DiagnosticEntry(
        DiagnosticSource.RLS,
        sample_finding(**changes),
    )


def batch(*entries, complete=True, reasons=()):
    return DiagnosticBatch(
        DiagnosticSource.RLS,
        tuple(entries),
        complete,
        reasons,
    )


class CatalogTests(unittest.TestCase):

    def test_rule_count(self):
        self.assertEqual(len(RULE_CATALOG), 44)

    def test_rule_lookup(self):
        self.assertEqual(
            get_rule("SEC-RLS-001").category,
            "rls",
        )

    def test_unknown_rule(self):
        self.assertIsNone(
            get_rule("SEC-UNKNOWN-001")
        )

    def test_historical_category(self):
        self.assertTrue(
            get_rule("SEC-CHANGE-001").historical
        )

        self.assertFalse(
            get_rule("SEC-RLS-001").historical
        )

    def test_catalog_immutable(self):
        with self.assertRaises(TypeError):
            RULE_CATALOG["invalid"] = None

    def test_catalog_order(self):
        ids = [
            item.rule_id
            for item in registered_rules()
        ]

        self.assertEqual(ids, sorted(ids))


class DiagnosticCollectorTests(unittest.TestCase):

    def collect(self, *batches, limits=None):
        return DiagnosticCollector(limits).collect(
            tuple(batches)
        )

    def test_empty_collection(self):
        report = self.collect()

        self.assertTrue(report.complete)
        self.assertEqual(report.entries, ())

    def test_single_entry(self):
        report = self.collect(
            batch(entry())
        )

        self.assertEqual(len(report.entries), 1)
        self.assertEqual(report.examined, 1)

    def test_duplicate_elimination(self):
        item = entry()

        report = self.collect(
            batch(item, item),
            batch(item),
        )

        self.assertEqual(len(report.entries), 1)
        self.assertEqual(report.duplicates, 2)

    def test_distinct_evidence_preserved(self):
        first = entry()

        second = entry(
            evidence=(
                Evidence(
                    "other.sql", 2, 1, 0, "AlterTableStmt"
                ),
            )
        )

        report = self.collect(
            batch(first, second)
        )

        self.assertEqual(len(report.entries), 2)

    def test_generation_isolation(self):
        first = entry()

        second = entry(
            identity=replace(
                first.finding.identity,
                generation=2,
            )
        )

        report = self.collect(
            batch(first, second)
        )

        self.assertEqual(len(report.entries), 2)

    def test_severity_order(self):
        report = self.collect(
            batch(
                entry(severity=Severity.LOW),
                entry(severity=Severity.HIGH),
                entry(severity=Severity.MEDIUM),
            )
        )

        self.assertEqual(
            tuple(
                item.finding.severity
                for item in report.entries
            ),
            (
                Severity.HIGH,
                Severity.MEDIUM,
                Severity.LOW,
            ),
        )

    def test_order_independent_without_limits(self):
        first = entry(message="A")
        second = entry(message="B")

        self.assertEqual(
            self.collect(batch(first, second)),
            self.collect(batch(second, first)),
        )

    def test_unknown_rule_not_silently_accepted(self):
        report = self.collect(
            batch(entry(rule_id="UNKNOWN"))
        )

        self.assertFalse(report.complete)
        self.assertEqual(report.entries, ())

        self.assertIn(
            "unregistered_rule",
            report.reasons,
        )

    def test_incomplete_source(self):
        report = self.collect(
            batch(
                entry(),
                complete=False,
                reasons=("source_limit",),
            )
        )

        self.assertFalse(report.complete)

        self.assertIn(
            "rls:source_limit",
            report.reasons,
        )

    def test_missing_required_source(self):
        report = DiagnosticCollector().collect(
            (),
            required_sources=(
                DiagnosticSource.OBJECT,
            ),
        )

        self.assertFalse(report.complete)

        self.assertIn(
            "object:source_missing",
            report.reasons,
        )

    def test_examination_limit(self):
        report = self.collect(
            batch(entry(), entry(message="Other")),
            limits=DiagnosticLimits(
                max_examined=1
            ),
        )

        self.assertEqual(report.examined, 1)
        self.assertFalse(report.complete)

    def test_exact_examination_limit(self):
        report = self.collect(
            batch(entry()),
            limits=DiagnosticLimits(
                max_examined=1
            ),
        )

        self.assertTrue(report.complete)

    def test_finding_limit_prioritizes_severity(self):
        report = self.collect(
            batch(
                entry(severity=Severity.LOW),
                entry(severity=Severity.HIGH),
            ),
            limits=DiagnosticLimits(
                max_findings=1
            ),
        )

        self.assertEqual(len(report.entries), 1)

        self.assertEqual(
            report.entries[0].finding.severity,
            Severity.HIGH,
        )

        self.assertFalse(report.complete)

    def test_zero_finding_limit(self):
        report = self.collect(
            batch(entry()),
            limits=DiagnosticLimits(
                max_findings=0
            ),
        )

        self.assertEqual(report.entries, ())
        self.assertFalse(report.complete)

    def test_historical_rule_source_mismatch(self):
        report = self.collect(
            batch(
                entry(rule_id="SEC-CHANGE-001")
            )
        )

        self.assertFalse(report.complete)
        self.assertEqual(report.entries, ())

    def test_invalid_limits(self):
        for value in (-1, True, "10", 1.5):
            with (
                self.subTest(value=value),
                self.assertRaises(ValueError),
            ):
                DiagnosticLimits(max_examined=value)

    def test_change_direction_required(self):
        with self.assertRaises(ValueError):
            DiagnosticEntry(
                DiagnosticSource.CHANGE,
                sample_finding(),
            )

    def test_direction_rejected_for_current_findings(self):
        with self.assertRaises(ValueError):
            DiagnosticEntry(
                DiagnosticSource.RLS,
                sample_finding(),
                ChangeDirection.REVIEW_REQUIRED,
            )

    def test_conflicting_batch_coverage(self):
        with self.assertRaises(ValueError):
            batch(
                entry(),
                complete=True,
                reasons=("unknown",),
            )


class SerializationTests(unittest.TestCase):

    def report(self, *entries):
        return DiagnosticCollector().collect(
            (batch(*entries),)
        )

    def test_json_valid(self):
        raw = serialize_report(
            self.report(entry())
        )

        result = json.loads(raw)

        self.assertEqual(
            result["schema_version"],
            "1.0",
        )

        self.assertEqual(
            result["returned_findings"],
            1,
        )

    def test_evidence_preserved(self):
        result = json.loads(
            serialize_report(
                self.report(entry())
            )
        )

        finding = result["current_findings"][0]

        self.assertEqual(
            finding["evidence"][0]["file"],
            "fixture.sql",
        )

    def test_deterministic_serialization(self):
        report = self.report(entry())

        self.assertEqual(
            serialize_report(report),
            serialize_report(report),
        )

    def test_utf8_byte_budget(self):
        report = self.report(
            entry(message="Synthetic unicode: " + "x" * 4000)
        )

        raw = serialize_report(
            report,
            DiagnosticLimits(
                max_response_bytes=1200
            ),
        )

        self.assertLessEqual(
            len(raw.encode("utf-8")),
            1200,
        )

        result = json.loads(raw)

        self.assertFalse(result["complete"])

        self.assertIn(
            "response_bytes_limit",
            result["reasons"],
        )

    def test_unicode_roundtrip(self):
        message = "Revisao: " + chr(233)

        result = json.loads(
            serialize_report(
                self.report(
                    entry(message=message)
                )
            )
        )

        self.assertEqual(
            result["current_findings"][0]["message"],
            message,
        )

    def test_metadata_budget_failure(self):
        with self.assertRaises(
            DiagnosticResponseLimitError
        ):
            serialize_report(
                self.report(entry()),
                DiagnosticLimits(
                    max_response_bytes=1
                ),
            )

    def test_zero_serialization_findings(self):
        result = json.loads(
            serialize_report(
                self.report(entry()),
                DiagnosticLimits(max_findings=0),
            )
        )

        self.assertEqual(
            result["returned_findings"], 0
        )

        self.assertEqual(
            result["omitted_findings"], 1
        )

        self.assertFalse(result["complete"])

    def test_severity_counts(self):
        result = json.loads(
            serialize_report(
                self.report(
                    entry(severity=Severity.HIGH),
                    entry(severity=Severity.LOW),
                )
            )
        )

        self.assertEqual(
            result[
                "severity_counts_before_serialization"
            ],
            {"high": 1, "low": 1},
        )

    def test_no_effective_security_claim(self):
        result = json.loads(
            serialize_report(
                self.report(entry())
            )
        )

        for key in (
            "effective_permissions_verified",
            "tenant_isolation_verified",
            "live_database_verified",
            "sql_executed",
            "database_modified",
        ):
            self.assertFalse(result[key])

    def test_historical_changes_separated(self):
        current = entry()

        historical = DiagnosticEntry(
            DiagnosticSource.CHANGE,
            sample_finding(
                rule_id="SEC-CHANGE-001"
            ),
            ChangeDirection.POTENTIAL_WEAKENING,
        )

        historical_batch = DiagnosticBatch(
            DiagnosticSource.CHANGE,
            (historical,),
            True,
        )

        report = DiagnosticCollector().collect(
            (
                batch(current),
                historical_batch,
            )
        )

        result = json.loads(
            serialize_report(report)
        )

        self.assertEqual(
            len(result["current_findings"]), 1
        )

        self.assertEqual(
            len(result["historical_changes"]), 1
        )

        self.assertEqual(
            result["historical_changes"][0]["direction"],
            "potential_weakening",
        )


class DiagnosticsIntegrationTests(unittest.TestCase):

    def test_all_four_sources(self):
        adapter = ObjectSecurityAstAdapter()

        source = (
            "CREATE TABLE public.example (id bigint);"
            "ALTER TABLE public.example "
            "ENABLE ROW LEVEL SECURITY;"
            "ALTER TABLE public.example "
            "DISABLE ROW LEVEL SECURITY;"
            "CREATE FUNCTION public.example() "
            "RETURNS integer LANGUAGE sql "
            "SECURITY DEFINER AS 'SELECT 1';"
        )

        ingestion = adapter.ingest(
            source, "integration.sql"
        )

        self.assertTrue(ingestion.coverage_complete)

        rls = RlsSemanticValidator(adapter).validate(
            "public", "example"
        )

        objects = ObjectSecurityValidator(
            adapter
        ).validate()

        context = SupabaseContext(
            EnvironmentProfile.SUPABASE_MANAGED,
            True,
            ("public",),
        )

        supabase = SupabaseSecurityEngine(
            adapter, context
        ).review()

        changes = SecurityChangeEngine(
            adapter
        ).review()

        batches = (
            batch_from_report(
                DiagnosticSource.RLS, rls
            ),
            batch_from_report(
                DiagnosticSource.OBJECT, objects
            ),
            batch_from_report(
                DiagnosticSource.SUPABASE, supabase
            ),
            batch_from_report(
                DiagnosticSource.CHANGE, changes
            ),
        )

        before = adapter.budget.snapshot()

        report = DiagnosticCollector().collect(
            batches,
            required_sources=tuple(
                DiagnosticSource
            ),
        )

        raw = serialize_report(report)
        result = json.loads(raw)

        rules = {
            item.finding.rule_id
            for item in report.entries
        }

        self.assertIn("SEC-RLS-001", rules)
        self.assertIn("SEC-FUNC-001", rules)
        self.assertIn("SEC-API-001", rules)
        self.assertIn("SEC-CHANGE-001", rules)

        self.assertEqual(len(report.sources), 4)

        self.assertFalse(report.complete)

        self.assertTrue(
            result["historical_changes"]
        )

        self.assertEqual(
            before,
            adapter.budget.snapshot(),
        )

    def test_collection_does_not_execute_sql(self):
        report = DiagnosticCollector().collect(
            (batch(entry()),)
        )

        self.assertFalse(report.sql_executed)
        self.assertFalse(report.database_modified)


if __name__ == "__main__":
    unittest.main()
