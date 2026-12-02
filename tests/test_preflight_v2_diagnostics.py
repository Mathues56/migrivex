"""Tests for the Risk & Diagnostic Core (Engine 04, eighth core).

The classifier is fed real reports produced by the seven earlier cores over
fixtures whose expected facts can be checked against the SQL itself, not
against the code under test.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import sql_toolkit.dependency_graph_v2 as dependency_graph
from sql_toolkit.preflight_v2 import (
    CompatibilityEngine,
    ImpactEngine,
    IntegrityEngine,
    LockEngine,
    MigrationStateOrchestrator,
    OperationEngine,
    SecurityImpactEngine,
)
from sql_toolkit.preflight_v2.diagnostic_collector import (
    DiagnosticCollector,
    coverage_state,
    merge_findings,
    rank_findings,
)
from sql_toolkit.preflight_v2.risk_catalog import registered_rules
from sql_toolkit.preflight_v2.risk_classifier import RiskClassifier
from sql_toolkit.preflight_v2.risk_model import (
    CORE_NAMES,
    COVERAGE_DOMAINS,
    DiagnosticCoverage,
    DiagnosticState,
    PreflightResult,
    RiskConfidence,
    RiskDimension,
    RiskEvidence,
    RiskFinding,
    RiskRecommendation,
    RiskSeverity,
    RiskV2Error,
)

INIT = (
    "001_init.sql",
    (
        "CREATE TABLE public.users (\n"
        "    id bigint PRIMARY KEY,\n"
        "    email text NOT NULL\n"
        ");\n"
        "CREATE TABLE public.orders (\n"
        "    id bigint PRIMARY KEY,\n"
        "    user_id bigint REFERENCES public.users(id)\n"
        ");\n"
        "CREATE INDEX users_email ON public.users (email);\n"
        "GRANT SELECT ON public.users TO PUBLIC;\n"
    ),
)

CHANGE = (
    "002_change.sql",
    (
        "ALTER TABLE public.users ALTER COLUMN email TYPE varchar(50);\n"
        "ALTER TABLE public.users "
        "ADD CONSTRAINT users_email_uq UNIQUE (email);\n"
        "DROP INDEX users_email;\n"
        "DELETE FROM public.orders;\n"
        "DROP TABLE public.users;\n"
    ),
)

COMPLETE_DOMAINS = dict.fromkeys(
    COVERAGE_DOMAINS, (DiagnosticState.COMPLETE_WITHIN_MODEL, ())
)


def reports(history=(INIT,), candidate=CHANGE):
    """Run cores 01-07 and return every report they produced."""

    state_report = MigrationStateOrchestrator().reconstruct(list(history))

    operations = OperationEngine().analyze(
        [*history, candidate], state=state_report.historical_state,
    )

    candidate_operations = tuple(
        operation for operation in operations.operations
        if operation.evidence is not None
        and operation.evidence.file == candidate[0]
    )

    text = "\n".join(source for _, source in history)
    collector = dependency_graph.extract_structured(text, "history.sql")
    graph = dependency_graph.DependencyGraph(
        collector.freeze(), declared=collector.registry.known(),
    )

    impact = ImpactEngine().analyze(graph, candidate_operations)
    compatibility = CompatibilityEngine().analyze(
        candidate_operations,
        state=state_report.historical_state,
        impact=impact,
    )
    integrity = IntegrityEngine().analyze(
        [*history, candidate], candidate_operations, impact=impact,
    )
    lock = LockEngine().analyze(
        candidate_operations, integrity=integrity,
    )
    security = SecurityImpactEngine().analyze(
        history,
        candidate,
        impact=impact,
        integrity=integrity,
        lock=lock,
    )

    return {
        "state_report": state_report,
        "operations": operations,
        "candidate_operations": candidate_operations,
        "impact": impact,
        "compatibility": compatibility,
        "integrity": integrity,
        "lock": lock,
        "security": security,
    }


def classify(bundle, candidate=CHANGE):
    return RiskClassifier().classify(
        candidate_filename=candidate[0],
        operations=bundle["operations"],
        candidate_operations=bundle["candidate_operations"],
        state=bundle["state_report"].historical_state,
        impact=bundle["impact"],
        compatibility=bundle["compatibility"],
        integrity=bundle["integrity"],
        lock=bundle["lock"],
        security=bundle["security"],
        state_coverage=bundle["state_report"].coverage,
    )


def by_rule(findings, rule_id):
    return tuple(item for item in findings if item.rule_id == rule_id)


class CatalogTest(unittest.TestCase):
    def test_catalog_has_the_documented_families(self):
        families = {rule.family for rule in registered_rules()}

        for family in (
            "STRUCTURAL", "DATA", "COMPATIBILITY", "DEPENDENCY",
            "INTEGRITY", "SECURITY", "LOCK", "TRANSACTION",
            "OPERATIONAL", "COVERAGE",
        ):
            self.assertIn(family, families)

    def test_every_rule_is_namespaced_and_typed(self):
        for rule in registered_rules():
            self.assertTrue(rule.rule_id.startswith("PREFLIGHT-"))
            self.assertIsInstance(rule.dimension, RiskDimension)
            self.assertIsInstance(rule.severity, RiskSeverity)
            self.assertIsInstance(rule.confidence, RiskConfidence)

    def test_rule_ids_are_unique(self):
        ids = [rule.rule_id for rule in registered_rules()]
        self.assertEqual(len(ids), len(set(ids)))

    def test_critical_rules_are_only_data_destruction(self):
        critical = [
            rule.rule_id for rule in registered_rules()
            if rule.severity == RiskSeverity.CRITICAL
        ]

        self.assertEqual(critical, ["PREFLIGHT-DATA-001"])


class ModelContractTest(unittest.TestCase):
    def test_evidence_requires_a_positive_location(self):
        with self.assertRaises(RiskV2Error):
            RiskEvidence(
                file="a.sql", line=0, column=1,
                origin_rule="r", origin_core="impact",
            )

    def test_evidence_requires_a_known_core(self):
        with self.assertRaises(RiskV2Error):
            RiskEvidence(
                file="a.sql", line=1, column=1,
                origin_rule="r", origin_core="not_a_core",
            )

    def test_finding_requires_evidence(self):
        with self.assertRaises(RiskV2Error):
            RiskFinding(
                finding_id="f",
                rule_id="PREFLIGHT-DATA-004",
                dimension=RiskDimension.DATA_LOSS,
                severity=RiskSeverity.HIGH,
                confidence=RiskConfidence.STATIC_EVIDENCE,
                subject="public.orders",
                statement_index=1,
                message="m",
                consequence="c",
            )

    def test_result_flags_must_be_false(self):
        for name in (
            "sql_executed", "database_modified", "live_database_verified",
            "independent_audit_performed",
        ):
            kwargs = {
                "sql_executed": False,
                "database_modified": False,
                "live_database_verified": False,
                "independent_audit_performed": False,
            }
            kwargs[name] = True

            with self.assertRaises(RiskV2Error):
                PreflightResult(**kwargs)

    def test_coverage_requires_a_reason_when_incomplete(self):
        with self.assertRaises(RiskV2Error):
            DiagnosticCoverage(
                domain="ast", state=DiagnosticState.PARTIAL,
            )

    def test_complete_coverage_may_not_carry_a_reason(self):
        with self.assertRaises(RiskV2Error):
            DiagnosticCoverage(
                domain="ast",
                state=DiagnosticState.COMPLETE_WITHIN_MODEL,
                reasons=("x",),
            )


class ClassificationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = reports()
        cls.findings = classify(cls.bundle)

    def test_critical_requires_a_declared_relation(self):
        critical = [
            item for item in self.findings
            if item.severity == RiskSeverity.CRITICAL
        ]

        self.assertTrue(critical)

        for item in critical:
            self.assertEqual(item.rule_id, "PREFLIGHT-DATA-001")
            self.assertEqual(item.dimension, RiskDimension.DATA_LOSS)
            self.assertEqual(item.subject, "public.users")
            self.assertEqual(item.confidence, RiskConfidence.STATIC_EVIDENCE)

    def test_delete_without_where_is_reported(self):
        data = by_rule(self.findings, "PREFLIGHT-DATA-004")

        self.assertEqual(len(data), 1)
        self.assertEqual(data[0].subject, "public.orders")
        self.assertEqual(data[0].severity, RiskSeverity.HIGH)
        self.assertIn("delete_without_where", data[0].origin_rules)

    def test_type_change_reports_data_loss(self):
        data = by_rule(self.findings, "PREFLIGHT-DATA-003")

        self.assertTrue(data)
        self.assertEqual(data[0].subject, "public.users.email")
        self.assertIn("COMP-TYPE-NARROW", data[0].origin_rules)

    def test_new_restriction_reports_data_loss(self):
        data = by_rule(self.findings, "PREFLIGHT-DATA-005")

        self.assertTrue(data)
        self.assertEqual(data[0].subject, "public.users")

    def test_dropping_an_index_is_structural_not_data(self):
        structural = [
            item for item in by_rule(
                self.findings, "PREFLIGHT-STRUCTURAL-001"
            )
            if item.subject == "users_email"
        ]

        self.assertEqual(len(structural), 1)

        for item in self.findings:
            if item.rule_id == "PREFLIGHT-DATA-001":
                self.assertNotEqual(item.subject, "users_email")

    def test_a_relation_is_reported_once(self):
        data = [
            item for item in by_rule(self.findings, "PREFLIGHT-DATA-001")
            if item.subject == "public.users"
        ]

        self.assertEqual(len(data), 1)

    def test_lock_findings_carry_the_operation_statement(self):
        locks = by_rule(self.findings, "PREFLIGHT-LOCK-001")

        self.assertTrue(locks)

        for item in locks:
            self.assertGreaterEqual(item.statement_index, 0)
            self.assertIn(item.statement_index, {
                operation.evidence.statement_index
                for operation in self.bundle["candidate_operations"]
            })

    def test_security_posture_findings_use_core_seven(self):
        for item in self.findings:
            if item.rule_id in (
                "PREFLIGHT-SECURITY-001",
                "PREFLIGHT-SECURITY-002",
                "PREFLIGHT-SECURITY-003",
                "PREFLIGHT-SECURITY-004",
            ):
                self.assertIn("security_impact", item.origin_cores)

    def test_every_finding_is_well_formed(self):
        for item in self.findings:
            self.assertTrue(item.finding_id.startswith("PF-"))
            self.assertTrue(item.rule_id.startswith("PREFLIGHT-"))
            self.assertTrue(item.evidence)
            self.assertTrue(item.message)
            self.assertTrue(item.consequence)

            for evidence in item.evidence:
                self.assertIn(evidence.origin_core, CORE_NAMES)
                self.assertIn(evidence.origin, ("historical", "candidate"))
                self.assertTrue(evidence.origin_rule)
                self.assertGreaterEqual(evidence.line, 1)
                self.assertGreaterEqual(evidence.column, 1)

    def test_confidence_is_not_derived_from_severity(self):
        pairs = {
            (item.severity, item.confidence) for item in self.findings
        }

        self.assertGreater(
            len({severity for severity, _ in pairs}), 1
        )
        self.assertGreater(
            len({confidence for _, confidence in pairs}), 1
        )

    def test_recommendations_never_claim_safety(self):
        for item in self.findings:
            for recommendation in item.recommendations:
                text = (
                    f"{recommendation.action} "
                    f"{recommendation.rationale} "
                    f"{recommendation.verification}"
                ).lower()

                self.assertNotIn("is safe", text)
                self.assertNotIn("no risk", text)
                self.assertNotIn("disable ", text)

    def test_finding_ids_are_deterministic(self):
        again = classify(reports())

        self.assertEqual(
            [item.finding_id for item in again],
            [item.finding_id for item in self.findings],
        )


class DeduplicationTest(unittest.TestCase):
    def test_identical_findings_merge_keeping_the_stronger(self):
        evidence = (
            RiskEvidence(
                file="a.sql", line=1, column=1,
                origin_rule="r", origin_core="impact",
            ),
        )

        def finding(severity, confidence):
            return RiskFinding(
                finding_id="f",
                rule_id="PREFLIGHT-DEPENDENCY-001",
                dimension=RiskDimension.DEPENDENCY,
                severity=severity,
                confidence=confidence,
                subject="public.users",
                statement_index=1,
                message="m",
                consequence="c",
                evidence=evidence,
            )

        merged = merge_findings((
            finding(RiskSeverity.MEDIUM, RiskConfidence.INFERRED),
            finding(RiskSeverity.HIGH, RiskConfidence.STATIC_EVIDENCE),
        ))

        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].severity, RiskSeverity.HIGH)
        self.assertEqual(
            merged[0].confidence, RiskConfidence.STATIC_EVIDENCE
        )

    def test_different_objects_are_never_merged(self):
        evidence = (
            RiskEvidence(
                file="a.sql", line=1, column=1,
                origin_rule="r", origin_core="impact",
            ),
        )

        def finding(subject):
            return RiskFinding(
                finding_id=subject,
                rule_id="PREFLIGHT-DEPENDENCY-001",
                dimension=RiskDimension.DEPENDENCY,
                severity=RiskSeverity.MEDIUM,
                confidence=RiskConfidence.INFERRED,
                subject=subject,
                statement_index=1,
                message="m",
                consequence="c",
                evidence=evidence,
            )

        merged = merge_findings((finding("public.a"), finding("public.b")))

        self.assertEqual(len(merged), 2)

    def test_ranking_is_severity_then_stable_fields(self):
        ranked = rank_findings(classify(reports()))
        order = {value: index for index, value in enumerate(RiskSeverity)}

        keys = [
            (
                order[item.severity], item.rule_id,
                item.statement_index, item.subject,
            )
            for item in ranked
        ]

        self.assertEqual(keys, sorted(keys))


class CollectorTest(unittest.TestCase):
    def test_missing_domains_are_reported_not_omitted(self):
        result = DiagnosticCollector().collect(
            findings=(),
            sources=(),
            domains={},
        )

        self.assertEqual(
            {item.domain for item in result.coverage},
            set(COVERAGE_DOMAINS),
        )

        for item in result.coverage:
            self.assertIsInstance(item.state, DiagnosticState)

    def test_coverage_state_helpers(self):
        self.assertEqual(
            coverage_state(True, ()),
            (DiagnosticState.COMPLETE_WITHIN_MODEL, ()),
        )
        self.assertEqual(
            coverage_state(True, (), ran=False)[0],
            DiagnosticState.NOT_RUN,
        )

        state, reasons = coverage_state(False, ("x",))

        self.assertEqual(state, DiagnosticState.PARTIAL)
        self.assertEqual(reasons, ("x",))

        self.assertEqual(
            coverage_state(False, (), applicable=False),
            (DiagnosticState.NOT_APPLICABLE, ()),
        )

    def test_criticals_matches_findings(self):
        findings = classify(reports())
        result = DiagnosticCollector().collect(
            findings=findings,
            sources=(),
            domains=COMPLETE_DOMAINS,
        )

        self.assertEqual(
            result.criticals,
            sum(
                1 for item in result.findings
                if item.severity == RiskSeverity.CRITICAL
            ),
        )

    def test_summary_counts_match_findings(self):
        result = DiagnosticCollector().collect(
            findings=classify(reports()),
            sources=(),
            domains=COMPLETE_DOMAINS,
        )

        summary = result.summary()

        self.assertEqual(summary["findings"], len(result.findings))

        for name, severity in (
            ("critical", RiskSeverity.CRITICAL),
            ("high", RiskSeverity.HIGH),
            ("medium", RiskSeverity.MEDIUM),
            ("low", RiskSeverity.LOW),
            ("info", RiskSeverity.INFO),
        ):
            self.assertEqual(
                summary[name],
                sum(1 for item in result.findings
                    if item.severity == severity),
            )

    def test_highest_severity_is_a_maximum_not_a_sum(self):
        result = DiagnosticCollector().collect(
            findings=classify(reports()),
            sources=(),
            domains=COMPLETE_DOMAINS,
        )

        observed = [
            value for value in RiskSeverity
            if any(item.severity == value for item in result.findings)
        ]

        self.assertEqual(
            result.highest_observed_severity(),
            observed[0] if observed else None,
        )

    def test_payload_states_that_the_classification_is_not_an_upper_bound(self):
        result = DiagnosticCollector().collect(
            findings=classify(reports()),
            sources=(),
            domains={},
        )

        payload = result.to_payload()

        self.assertIs(
            payload["highest_observed_severity_is_upper_bound"], False
        )

        for name in (
            "sql_executed", "database_modified", "live_database_verified",
            "independent_audit_performed",
        ):
            self.assertIs(payload[name], False)


class EmptyInputTest(unittest.TestCase):
    def test_empty_candidate_produces_no_operation_findings(self):
        bundle = reports(candidate=("002_change.sql", ""))

        findings = classify(bundle, ("002_change.sql", ""))

        for item in findings:
            self.assertNotIn(
                item.rule_id,
                (
                    "PREFLIGHT-DATA-001", "PREFLIGHT-DATA-004",
                    "PREFLIGHT-STRUCTURAL-001", "PREFLIGHT-LOCK-001",
                ),
            )

    def test_parse_failure_is_reported(self):
        bundle = reports(
            candidate=("002_change.sql", "THIS IS NOT SQL;\nDROP TABLE x;")
        )

        findings = classify(bundle, ("002_change.sql", "THIS IS NOT SQL;"))

        self.assertTrue(by_rule(findings, "PREFLIGHT-OPERATIONAL-003"))

    def test_unqualified_drop_of_unknown_relation_is_not_critical(self):
        bundle = reports(candidate=("002_change.sql", "DROP TABLE ghost;"))

        findings = classify(bundle, ("002_change.sql", "DROP TABLE ghost;"))

        for item in findings:
            self.assertNotEqual(item.severity, RiskSeverity.CRITICAL)

        self.assertTrue(by_rule(findings, "PREFLIGHT-STRUCTURAL-001"))

    def test_recommendation_requires_all_three_parts(self):
        with self.assertRaises(RiskV2Error):
            RiskRecommendation(action="a", rationale="", verification="v")


if __name__ == "__main__":
    unittest.main()
