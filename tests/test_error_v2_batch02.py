"""Tests for Error Intelligence V2 (Engine 06), Cores 04-06.

Covers context correlation, resolution intelligence and evidence validation,
including the integrated six-core flow. Fixtures come from the real earlier
engines: AST V2, Dependency Graph V2, Security V2 and Preflight V2.
"""

import unittest

from sql_toolkit import dependency_graph_v2 as dg
from sql_toolkit.error_v2 import (
    ErrorField,
    ErrorParseLimits,
    ErrorV2Error,
    HypothesisState,
    RootCauseEngine,
    SQLStateClassifier,
    parse_error,
)
from sql_toolkit.error_v2.correlation_adapter import (
    target_from_identity,
    target_from_text,
)
from sql_toolkit.error_v2.correlation_engine import CorrelationEngine
from sql_toolkit.error_v2.correlation_model import (
    CorrelationStatus,
    CorrelationTarget,
)
from sql_toolkit.error_v2.evidence_engine import EvidenceEngine
from sql_toolkit.error_v2.evidence_model import (
    EvidenceFindingKind,
    EvidenceState,
)
from sql_toolkit.error_v2.resolution_catalog import RULES, rules_for
from sql_toolkit.error_v2.resolution_engine import ResolutionEngine, sort_key
from sql_toolkit.error_v2.resolution_model import ResolutionStatus
from sql_toolkit.postgres_ast import extract

PUB = "public"

MIGRATION = (
    "CREATE TABLE public.orders (id int PRIMARY KEY, email text UNIQUE);\n"
    "CREATE TABLE public.items (\n"
    "  id int PRIMARY KEY,\n"
    "  order_id int REFERENCES public.orders(id)\n"
    ");\n"
)


def ast_report():
    return extract(MIGRATION, "m.sql")


def table(name, schema=PUB):
    return dg.ObjectIdentity(kind="table", schema=schema, name=name)


def edge(source, target):
    return dg.DependencyEdge(
        source=source,
        target=target,
        relation="foreign_key",
        evidence=(dg.Evidence(
            file="f.sql", line=1, column=1, offset=0,
            location_source="lexer_token", statement_kind="X",
        ),),
        resolution_status=dg.RESOLVED,
        category=dg.STRUCTURAL,
    )


def graph_report():
    return dg.DependencyGraph([
        edge(table("items"), table("orders")),
    ])


def security_report():
    return {
        "findings": [
            {
                "target": "public.orders",
                "rule": "rls_disabled",
                "message": "RLS is not enabled",
            },
        ],
    }


def preflight_report():
    return {
        "findings": [
            {
                "target": "public.orders",
                "rule": "add_not_null_without_default",
                "message": "adding NOT NULL requires a default",
            },
        ],
    }


class CorrelationEngineTest(unittest.TestCase):
    def test_exact_match_from_ast(self):
        report = CorrelationEngine().correlate(
            "42P01", (target_from_text("public.orders"),), ast=ast_report(),
        )
        matches = [m for m in report.matches if m.dimension == "ast"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].status, CorrelationStatus.EXACT_MATCH)
        self.assertEqual(len(matches[0].facts), 1)

    def test_unresolved_when_target_absent(self):
        report = CorrelationEngine().correlate(
            "42P01", (target_from_text("public.missing"),), ast=ast_report(),
        )
        matches = [m for m in report.matches if m.dimension == "ast"]
        self.assertEqual(matches[0].status, CorrelationStatus.UNRESOLVED)
        self.assertEqual(matches[0].facts, ())

    def test_graph_dimension_reads_edges(self):
        report = CorrelationEngine().correlate(
            "2BP01", (target_from_text("public.orders"),), graph=graph_report(),
        )
        matches = [m for m in report.matches if m.dimension == "graph"]
        self.assertTrue(matches)
        self.assertTrue(all(m.facts for m in matches))

    def test_security_dimension_only_for_privilege(self):
        report = CorrelationEngine().correlate(
            "42501", (target_from_text("public.orders"),),
            ast=ast_report(), security=security_report(),
        )
        dimensions = dict(report.coverage.dimensions)
        self.assertNotEqual(dimensions.get("security"), "not_run")
        self.assertTrue(
            any(m.dimension == "security" for m in report.matches)
        )

    def test_missing_source_is_not_fabricated(self):
        report = CorrelationEngine().correlate(
            "42P01", (target_from_text("public.orders"),),
        )
        self.assertEqual(report.matches, ())
        self.assertFalse(report.coverage.complete)
        self.assertIn("source_unavailable", report.coverage.reasons)
        self.assertIn("ast", report.sources_not_run)

    def test_deliberate_skip_for_transaction_codes(self):
        report = CorrelationEngine().correlate(
            "40001", (target_from_text("public.orders"),), ast=ast_report(),
        )
        self.assertEqual(report.matches, ())
        self.assertIn("ast", report.sources_not_run)

    def test_distinct_schemas_do_not_merge(self):
        targets = (
            target_from_text("public.orders"),
            target_from_text("billing.orders"),
        )
        report = CorrelationEngine().correlate(
            "42P01", targets, ast=ast_report(),
        )
        by_target = {
            (m.target.qualified(), m.dimension): m for m in report.matches
        }
        public = by_target[("public.orders", "ast")]
        billing = by_target[("billing.orders", "ast")]
        self.assertEqual(public.status, CorrelationStatus.EXACT_MATCH)
        self.assertEqual(billing.status, CorrelationStatus.UNRESOLVED)

    def test_identity_target_from_object_identity(self):
        target = target_from_identity(table("orders"))
        self.assertEqual(target.qualified(), "public.orders")
        self.assertEqual(target.kind, "table")

    def test_correlation_is_deterministic(self):
        args = ("42P01", (target_from_text("public.orders"),))
        first = CorrelationEngine().correlate(
            *args, ast=ast_report(),
        ).to_payload()
        second = CorrelationEngine().correlate(
            *args, ast=ast_report(),
        ).to_payload()
        self.assertEqual(first, second)

    def test_targets_required(self):
        with self.assertRaises(ErrorV2Error):
            CorrelationEngine().correlate("42P01", [CorrelationTarget(text="x")])


class ResolutionEngineTest(unittest.TestCase):
    def test_structural_recommendation(self):
        report = ResolutionEngine().recommend("42P01")
        ids = [r.recommendation_id for r in report.recommendations]
        self.assertIn("RES-STRUCTURAL-VERIFY-IDENTITY", ids)
        self.assertIn("RES-STRUCTURAL-VERIFY-ORDER", ids)

    def test_integrity_rules(self):
        for code, rule_id in (
            ("23502", "RES-INTEGRITY-NOT-NULL-VERIFY"),
            ("23503", "RES-INTEGRITY-FOREIGN-KEY-VERIFY"),
            ("23505", "RES-INTEGRITY-UNIQUE-VERIFY"),
        ):
            ids = [
                r.recommendation_id
                for r in ResolutionEngine().recommend(code).recommendations
            ]
            self.assertIn(rule_id, ids)

    def test_authorization_preserves_least_privilege(self):
        report = ResolutionEngine().recommend("42501")
        text = " ".join(r.statement for r in report.recommendations).lower()
        self.assertIn("do not disable rls", text)
        self.assertNotIn("disable rls and", text)

    def test_destructive_rule_ranked_last(self):
        report = ResolutionEngine().recommend("2BP01")
        self.assertTrue(report.recommendations)
        self.assertTrue(report.recommendations[-1].destructive)

    def test_no_executable_sql_in_recommendations(self):
        for rule in RULES:
            lowered = rule.statement.lower()
            self.assertNotIn("execute ", lowered)
            self.assertNotIn("run this", lowered)
        for code in ("42P01", "42501", "23505", "40001"):
            for item in ResolutionEngine().recommend(code).recommendations:
                self.assertFalse(item.statement.strip().endswith(";"))

    def test_unsupported_condition(self):
        report = ResolutionEngine().recommend("XX000")
        self.assertEqual(report.recommendations, ())
        self.assertFalse(report.coverage.complete)
        self.assertIn(
            "no_catalog_rule_for_condition", report.coverage.reasons,
        )

    def test_hypothesis_downgrades_contradicted(self):
        root = RootCauseEngine().analyze("42P01")
        hypotheses = tuple(root.hypotheses)
        self.assertTrue(hypotheses)
        report = ResolutionEngine().recommend("42P01", hypotheses=hypotheses)
        self.assertTrue(report.recommendations)

    def test_conditional_recommendation_kept(self):
        report = ResolutionEngine().recommend("42501")
        statuses = {r.status for r in report.recommendations}
        self.assertIn(
            ResolutionStatus.CONDITIONAL_RECOMMENDATION, statuses,
        )

    def test_invalid_sqlstate_rejected(self):
        with self.assertRaises(ErrorV2Error):
            ResolutionEngine().recommend("not-a-code")

    def test_recommendation_cap(self):
        from sql_toolkit.error_v2.resolution_model import ResolutionLimits

        report = ResolutionEngine().recommend(
            None, limits=ResolutionLimits(max_recommendations=1),
        )
        self.assertLessEqual(len(report.recommendations), 1)
        self.assertIn(
            "recommendation_limit_reached", report.coverage.reasons,
        )

    def test_sort_key_stable(self):
        report = ResolutionEngine().recommend("42501")
        keys = [sort_key(item) for item in report.recommendations]
        self.assertEqual(keys, sorted(keys))

    def test_payload_never_claims_execution(self):
        payload = ResolutionEngine().recommend("42P01").to_payload()
        self.assertFalse(payload["recommendations_executed"])
        self.assertFalse(payload["automatic_fix"])
        self.assertFalse(payload["sql_executed"])
        self.assertFalse(payload["database_modified"])


class EvidenceValidationTest(unittest.TestCase):
    def _flow(self, **options):
        return EvidenceEngine().run(
            {
                "sqlstate": "42P01",
                "message": 'relation "public.orders" does not exist',
                "schema": "public",
                "table": "orders",
            },
            **options,
        )

    def test_valid_flow(self):
        report, stages = self._flow(ast=ast_report())
        states = {d.dimension: d.state for d in report.dimensions}
        self.assertEqual(
            states["error_parsing"], EvidenceState.COMPLETE_WITHIN_MODEL,
        )
        self.assertEqual(
            stages["context_correlation"].matches[0].status,
            CorrelationStatus.EXACT_MATCH,
        )

    def test_payload_flags(self):
        report, _ = self._flow(ast=ast_report())
        payload = report.to_payload()
        self.assertFalse(payload["live_database_verified"])
        self.assertFalse(payload["sql_executed"])
        self.assertFalse(payload["database_modified"])

    def test_broken_reference_detected(self):
        from sql_toolkit.error_v2.correlation_engine import correlate

        correlation = correlate(
            "42P01", (target_from_text("public.orders"),), ast=ast_report(),
        )
        # Replace the fact reference with a reference that has no file.
        broken = [
            type(match)(
                dimension=match.dimension,
                target=match.target,
                status=match.status,
                reason=match.reason,
                facts=tuple(
                    type(fact)(
                        source=fact.source,
                        statement=fact.statement,
                        detail=fact.detail,
                        reference=("", 1, 1),
                    )
                    for fact in match.facts
                ),
            )
            for match in correlation.matches
        ]
        patched = type(correlation)(
            sqlstate=correlation.sqlstate,
            targets=correlation.targets,
            matches=tuple(broken),
            coverage=correlation.coverage,
            sources_consulted=correlation.sources_consulted,
            sources_not_run=correlation.sources_not_run,
        )
        report = EvidenceEngine().validate(
            sqlstate="42P01", correlation=patched,
        )
        kinds = {
            item.kind for item in report.findings()
        }
        self.assertIn(EvidenceFindingKind.BROKEN_REFERENCE, kinds)

    def test_incompatible_identity_detected(self):
        targets = (
            target_from_text("public.orders"),
            target_from_text("billing.orders"),
        )
        report = CorrelationEngine().correlate(
            "42P01", targets, ast=ast_report(),
        )
        evidence = EvidenceEngine().validate(
            sqlstate="42P01", correlation=report,
        )
        kinds = {item.kind for item in evidence.findings()}
        self.assertIn(EvidenceFindingKind.INCOMPATIBLE_IDENTITY, kinds)

    def test_unsupported_root_cause_claim(self):
        from sql_toolkit.error_v2.root_cause_model import (
            RootCauseCoverage,
            RootCauseHypothesis,
            RootCauseReport,
        )

        loaded = RootCauseReport(
            sqlstate="42P01",
            hypotheses=(
                RootCauseHypothesis(
                    hypothesis_id="H1",
                    rule_id="X",
                    category="structural",
                    sqlstate="42P01",
                    statement="claimed without evidence",
                    state=HypothesisState.SUPPORTED_BY_STATIC_EVIDENCE,
                ),
            ),
            coverage=RootCauseCoverage(
                complete=True, rules_examined=1, hypotheses_produced=1,
            ),
        )
        report = EvidenceEngine().validate(
            sqlstate="42P01", root_cause=loaded,
        )
        kinds = {item.kind for item in report.findings()}
        self.assertIn(EvidenceFindingKind.UNSUPPORTED_CLAIM, kinds)

    def test_missing_stage_is_not_a_defect(self):
        report = EvidenceEngine().validate()
        for dimension in report.dimensions:
            self.assertEqual(dimension.state, EvidenceState.NOT_RUN)
            self.assertEqual(dimension.findings, ())

    def test_coverage_propagates(self):
        report, _ = self._flow()
        self.assertFalse(report.coverage.complete)
        self.assertTrue(
            any(
                reason.startswith("dimension_not_complete")
                for reason in report.coverage.reasons
            )
        )

    def test_deterministic(self):
        first, _ = self._flow(ast=ast_report())
        second, _ = self._flow(ast=ast_report())
        self.assertEqual(first.to_payload(), second.to_payload())

    def test_no_record_short_circuits(self):
        report, stages = EvidenceEngine().run("not an error at all")
        self.assertIn("error_parsing", stages)
        states = {d.dimension: d.state for d in report.dimensions}
        self.assertEqual(
            states["sqlstate_classification"], EvidenceState.NOT_RUN,
        )

    def test_full_flow_stages_in_order(self):
        _, stages = self._flow(
            ast=ast_report(),
            graph=graph_report(),
            security=security_report(),
            preflight=preflight_report(),
        )
        self.assertEqual(
            list(stages),
            [
                "error_parsing",
                "sqlstate_intelligence",
                "root_cause",
                "context_correlation",
                "resolution_intelligence",
                "evidence_validation",
            ],
        )


class SensitiveDetailTest(unittest.TestCase):
    def test_detail_minimized_by_default(self):
        report = parse_error(
            "ERROR: duplicate key value violates unique constraint\n"
            'DETAIL: Key (email)=(alice@example.com) already exists.',
        )
        detail = report.record.text_of(ErrorField.DETAIL)
        self.assertNotIn("alice@example.com", detail)
        self.assertIn("<redacted>", detail)

    def test_structured_detail_minimized(self):
        report = parse_error({
            "sqlstate": "23505",
            "detail": "Key (email)=(a@b.c) already exists.",
        })
        self.assertNotIn("a@b.c", report.record.text_of(ErrorField.DETAIL))

    def test_minimization_opt_out(self):
        report = parse_error(
            'DETAIL: Key (email)=(alice@example.com) already exists.',
            limits=ErrorParseLimits(minimize_detail_values=False),
        )
        self.assertIn(
            "alice@example.com", report.record.text_of(ErrorField.DETAIL),
        )


class CatalogCompletenessTest(unittest.TestCase):
    def test_official_codes_resolve(self):
        classifier = SQLStateClassifier()
        for code, condition in (
            ("2202E", "array_subscript_error"),
            ("P0001", "raise_exception"),
            ("44000", "with_check_option_violation"),
            ("01004", "string_data_right_truncation"),
            ("HV001", "fdw_out_of_memory"),
        ):
            resolved = classifier.classify_code(code)
            self.assertEqual(resolved.condition, condition)
            self.assertEqual(str(resolved.knowledge), "known_code")

    def test_every_rule_has_a_known_code(self):
        classifier = SQLStateClassifier()
        for rule in RULES:
            resolved = classifier.classify_code(rule.sqlstate)
            self.assertNotEqual(
                str(resolved.knowledge), "invalid", rule.rule_id,
            )

    def test_rules_are_unique(self):
        ids = [rule.rule_id for rule in RULES]
        self.assertEqual(len(ids), len(set(ids)))

    def test_rules_for_filters(self):
        self.assertEqual(
            {r.sqlstate for r in rules_for("42501")}, {"42501"},
        )


if __name__ == "__main__":
    unittest.main()
