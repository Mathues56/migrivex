"""Tests for the unified Migration Preflight V2 orchestrator.

The orchestrator must run the eight cores in order, share one historical
graph, reuse the reports instead of re-deriving them, pass the impact,
integrity and lock reports into Security Impact, and propagate isolation and
limitations honestly.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.preflight_v2.diagnostic_serialization import (
    determinism_signature,
)
from sql_toolkit.preflight_v2.preflight_engine import (
    MigrationPreflightEngine,
)
from sql_toolkit.preflight_v2.risk_model import (
    CORE_NAMES,
    COVERAGE_DOMAINS,
    DiagnosticLimits,
    DiagnosticState,
    PreflightResult,
    RiskSeverity,
    RiskV2Error,
)

HISTORY = (
    (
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
        ),
    ),
    (
        "002_more.sql",
        (
            "CREATE INDEX users_email ON public.users (email);\n"
            "GRANT SELECT ON public.users TO PUBLIC;\n"
        ),
    ),
)

CANDIDATE = (
    "003_change.sql",
    (
        "ALTER TABLE public.users ALTER COLUMN email TYPE varchar(50);\n"
        "DROP INDEX users_email;\n"
        "DROP TABLE public.users;\n"
    ),
)


def analyze(history=HISTORY, candidate=CANDIDATE, limits=None, context=None):
    return MigrationPreflightEngine(limits).analyze(
        history, candidate, context=context,
    )


class ResultShapeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = analyze()

    def test_returns_a_preflight_result(self):
        self.assertIsInstance(self.result, PreflightResult)

    def test_every_core_reported(self):
        self.assertEqual(
            tuple(item.core for item in self.result.sources), CORE_NAMES,
        )
        self.assertTrue(all(item.ran for item in self.result.sources))

    def test_every_coverage_domain_reported(self):
        self.assertEqual(
            tuple(item.domain for item in self.result.coverage),
            COVERAGE_DOMAINS,
        )

    def test_criticals_matches_findings(self):
        self.assertEqual(
            self.result.criticals,
            sum(
                1 for item in self.result.findings
                if item.severity == RiskSeverity.CRITICAL
            ),
        )

    def test_finding_ids_are_unique(self):
        ids = [item.finding_id for item in self.result.findings]
        self.assertEqual(len(ids), len(set(ids)))

    def test_contract_flags_are_false(self):
        self.assertFalse(self.result.sql_executed)
        self.assertFalse(self.result.database_modified)
        self.assertFalse(self.result.live_database_verified)
        self.assertFalse(self.result.independent_audit_performed)

    def test_candidate_is_not_counted_twice(self):
        with self.assertRaises(RiskV2Error):
            analyze(history=(*HISTORY, CANDIDATE))

    def test_graph_finding_uses_the_history_only(self):
        # The candidate drops a table; if it were folded into the graph the
        # impact analysis would see its own removal as history.
        self.assertNotIn(
            "candidate,historical",
            " ".join(
                item.consequence for item in self.result.findings
            ),
        )


class IsolationTest(unittest.TestCase):
    def test_candidate_does_not_mutate_history_state(self):
        first = analyze()
        second = analyze()

        self.assertEqual(
            [item.finding_id for item in first.findings],
            [item.finding_id for item in second.findings],
        )

    def test_determinism_signature_ignores_durations(self):
        self.assertEqual(
            determinism_signature(analyze()),
            determinism_signature(analyze()),
        )

    def test_sources_report_measured_durations(self):
        for source in analyze().sources:
            self.assertGreaterEqual(source.duration_ms, 0)

    def test_security_receives_the_other_reports(self):
        result = analyze()

        security_source = next(
            item for item in result.sources
            if item.core == "security_impact"
        )

        self.assertTrue(security_source.ran)

        # The Security Impact core only reports lock-based correlation when
        # it actually received Core 06's report.
        self.assertTrue(any(
            "SECIMPACT-TRANSACTION-002" in item.origin_rules
            or "SECIMPACT-STRUCTURAL-006" in item.origin_rules
            for item in result.findings
        ))


class SharedBudgetTest(unittest.TestCase):
    def test_one_ledger_accounts_every_core(self):
        result = analyze(limits=DiagnosticLimits(max_cores=8))
        ledger = result.resources["ledger"]

        self.assertEqual(ledger["used"]["cores"], len(CORE_NAMES))
        self.assertEqual(ledger["refused"], [])

    def test_ledger_records_repeated_work(self):
        ledger = analyze().resources["ledger"]

        # Integrity re-reconstructs the state and Security Impact rebuilds
        # two snapshots plus its own operation parse; both are charged.
        self.assertGreater(ledger["used"]["work"], 0)
        self.assertGreater(ledger["used"]["declarations"], 0)

    def test_analysis_stops_when_cores_are_exhausted(self):
        result = analyze(limits=DiagnosticLimits(max_cores=1))

        ran = [item.core for item in result.sources if item.ran]
        not_ran = [item.core for item in result.sources if not item.ran]

        self.assertEqual(ran, [CORE_NAMES[0]])
        self.assertEqual(len(not_ran), len(CORE_NAMES) - 1)
        self.assertIn("cores_limit", result.resources["ledger"]["refused"])

    def test_core_refusal_is_propagated_to_the_ledger(self):
        result = analyze(limits=DiagnosticLimits(max_comparisons=0))
        ledger = result.resources["ledger"]

        self.assertTrue(ledger["refused"])

    def test_exhausted_budget_is_reported_in_coverage(self):
        result = analyze(limits=DiagnosticLimits(max_cores=1))
        state = result.coverage_state("diagnostics")

        self.assertNotEqual(state, DiagnosticState.COMPLETE_WITHIN_MODEL)

    def test_unexecuted_core_is_not_reported_as_complete(self):
        result = analyze(limits=DiagnosticLimits(max_cores=1))

        for source in result.sources:
            if not source.ran:
                self.assertFalse(source.complete)

    def test_critical_is_preserved_under_budget_pressure(self):
        result = analyze(limits=DiagnosticLimits(max_work=1000000))

        self.assertTrue(any(
            item.severity == RiskSeverity.CRITICAL
            for item in result.findings
        ))


class LimitationPropagationTest(unittest.TestCase):
    def test_incomplete_coverage_is_not_an_upper_bound(self):
        result = analyze()

        self.assertIs(
            result.to_payload()[
                "highest_observed_severity_is_upper_bound"
            ],
            False,
        )

    def test_limitations_always_deny_execution(self):
        text = " ".join(analyze().limitations)

        self.assertIn("static_analysis_of_declared_text_only", text)
        self.assertIn("no_sql_executed_and_no_database_contacted", text)

    def test_partial_core_coverage_makes_the_result_partial(self):
        result = analyze()

        security = next(
            item for item in result.coverage
            if item.domain == "security"
        )

        if security.state != DiagnosticState.COMPLETE_WITHIN_MODEL:
            self.assertFalse(result.coverage_complete())
            self.assertTrue(security.reasons)


class GraphLimitationTest(unittest.TestCase):
    def test_empty_history_leaves_the_graph_without_dependencies(self):
        result = MigrationPreflightEngine().analyze(
            (),
            ("001_only.sql", "CREATE TABLE public.t (id bigint);"),
        )

        dependency = next(
            item for item in result.coverage
            if item.domain == "dependencies"
        )

        self.assertNotEqual(
            dependency.state, DiagnosticState.COMPLETE_WITHIN_MODEL,
        )

    def test_unreadable_history_does_not_invent_dependencies(self):
        result = MigrationPreflightEngine().analyze(
            (("001.sql", "NOT SQL AT ALL"),),
            ("002.sql", "DROP TABLE public.t;"),
        )

        dependency = next(
            item for item in result.coverage
            if item.domain == "dependencies"
        )

        self.assertIn(
            dependency.state,
            (DiagnosticState.UNKNOWN, DiagnosticState.PARTIAL),
        )


class ContextTest(unittest.TestCase):
    def test_declared_version_is_accepted(self):
        result = analyze(context={"postgres_version": 150000})

        self.assertIsInstance(result, PreflightResult)

    def test_unknown_context_names_are_ignored(self):
        result = analyze(context={"unrelated": True})

        self.assertIsInstance(result, PreflightResult)

    def test_invalid_limits_type_is_rejected(self):
        with self.assertRaises(TypeError):
            analyze(limits=object())

    def test_invalid_history_shape_is_rejected(self):
        with self.assertRaises(RiskV2Error):
            MigrationPreflightEngine().analyze(
                (("only-one-field",),), CANDIDATE,
            )


if __name__ == "__main__":
    unittest.main()
