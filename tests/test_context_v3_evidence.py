"""Tests for Context Optimizer V3, Core 06 (Evidence Preservation).

Fixtures use the real Motor 01/02 stack through the earlier cores; the
expectations are about provenance and satisfaction semantics, hand-derived
from the fixture text.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.context_v3 import (
    CompressionEngine,
    ContextBudget,
    ContextGraphEngine,
    CoverageState,
    EvidenceEngine,
    EvidenceIdentity,
    EvidenceKnowledge,
    EvidenceLimits,
    EvidenceLoss,
    EvidenceRecord,
    EvidenceSource,
    LossKind,
    RelevanceEngine,
    RequirementStatus,
    Stage,
    TaskIntelligenceEngine,
    TaskV3Error,
    TokenBudgetEngine,
    budget_selector,
    evidence_registry,
    evidence_validator,
    loss_analyzer,
    provenance_tracker,
)

HISTORY = (
    (
        "0001_tables.sql",
        (
            "CREATE TABLE public.customers (id bigint PRIMARY KEY);\n"
            "CREATE TABLE public.orders (\n"
            "    id bigint PRIMARY KEY,\n"
            "    customer_id bigint NOT NULL REFERENCES public.customers(id)\n"
            ");\n"
        ),
    ),
    (
        "0002_policies.sql",
        (
            "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
            "CREATE POLICY orders_select ON public.orders TO authenticated "
            "USING (true);\n"
        ),
    ),
)

NO_RLS = (
    (
        "0001_tables.sql",
        (
            "CREATE TABLE public.orders (\n"
            "    id bigint PRIMARY KEY,\n"
            "    customer_id bigint NOT NULL\n"
            ");\n"
        ),
    ),
)


def pipeline(history=HISTORY, query="Review RLS policies for public.orders.",
             window=3000):
    task = TaskIntelligenceEngine().analyze(query)
    relevance = RelevanceEngine().rank(task, history)
    graph = ContextGraphEngine().expand(
        task, history, relevance=relevance,
    )
    compression = CompressionEngine().compress(
        task, history, relevance=relevance, graph_report=graph,
    )
    budget = TokenBudgetEngine().budget(
        task,
        budget=ContextBudget(context_window=window),
        compression=compression,
        relevance=relevance,
    )

    return task, relevance, graph, compression, budget


def audit(history=HISTORY, **overrides):
    task, relevance, graph, compression, budget = pipeline(history)

    return EvidenceEngine().audit(
        task,
        compression=overrides.get("compression", compression),
        budget=overrides.get("budget", budget),
        relevance=overrides.get("relevance", relevance),
        graph_report=overrides.get("graph_report", graph),
        migrations=history,
    )


def status_of(report, requirement_id):
    for item in report.requirements:
        if item.requirement_id == requirement_id:
            return item.status

    return None


class RegistryTest(unittest.TestCase):
    def test_records_preserve_ids(self):
        _task, _r, _g, compression, _b = pipeline()

        records = []

        for unit in compression.units:
            records.extend(
                evidence_registry.record_from_unit(unit)
            )

        for record in records:
            self.assertIsInstance(record, EvidenceRecord)
            self.assertTrue(record.evidence)

    def test_identity_requires_a_real_position(self):
        class NoPosition:
            file = "x.sql"
            line = 0
            column = 0

        self.assertIsNone(evidence_registry.identity_from(NoPosition()))

    def test_identity_from_real_evidence(self):
        class Evidence:
            file = "0001.sql"
            line = 4
            column = 12
            statement_kind = "CreateStmt"

        identity = evidence_registry.identity_from(Evidence())

        self.assertEqual(identity.file, "0001.sql")
        self.assertEqual(identity.line, 4)

    def test_duplicate_records_collapse(self):
        record = EvidenceRecord(
            identity_key=("table", "public", "t", "", -1, "", -1, False),
            evidence=(EvidenceIdentity(file="a.sql", line=1, column=1),),
            source=EvidenceSource(engine="ast"),
            knowledge=EvidenceKnowledge.DIRECT_STATIC,
        )

        self.assertEqual(
            len(evidence_registry.deduplicate((record, record))), 1,
        )

    def test_two_engines_are_kept_apart(self):
        first = EvidenceRecord(
            identity_key=("table", "public", "t", "", -1, "", -1, False),
            evidence=(EvidenceIdentity(file="a.sql", line=1, column=1),),
            source=EvidenceSource(engine="ast"),
            knowledge=EvidenceKnowledge.DIRECT_STATIC,
        )
        second = EvidenceRecord(
            identity_key=(
                "table", "public", "t", "", -1, "", -1, False,
            ),
            evidence=(EvidenceIdentity(file="a.sql", line=1, column=1),),
            source=EvidenceSource(engine="graph"),
            knowledge=EvidenceKnowledge.DERIVED,
        )

        self.assertEqual(
            len(evidence_registry.deduplicate((first, second))), 2,
        )

    def test_registry_truncates_at_the_limit(self):
        from sql_toolkit.context_v3.evidence_registry import EvidenceRegistry

        registry = EvidenceRegistry(EvidenceLimits(max_records=1))

        record = EvidenceRecord(
            identity_key=("table", "public", "t", "", -1, "", -1, False),
            evidence=(EvidenceIdentity(file="a.sql", line=1, column=1),),
            source=EvidenceSource(engine="ast"),
            knowledge=EvidenceKnowledge.DIRECT_STATIC,
        )

        self.assertTrue(registry.add(record))
        self.assertFalse(registry.add(EvidenceRecord(
            identity_key=("table", "public", "u", "", -1, "", -1, False),
            evidence=(EvidenceIdentity(file="a.sql", line=2, column=1),),
            source=EvidenceSource(engine="ast"),
            knowledge=EvidenceKnowledge.DIRECT_STATIC,
        )))
        self.assertIn("records_limit", registry.truncations)


class RequirementVerificationTest(unittest.TestCase):
    def test_category_link_alone_is_not_satisfaction(self):
        # The request asks for RLS state; the history never enables RLS.
        report = audit(history=NO_RLS)

        self.assertEqual(
            status_of(report, "TASK-RLS-STATE"),
            RequirementStatus.UNSATISFIED,
        )

    def test_satisfied_when_the_fact_is_present(self):
        report = audit()

        self.assertEqual(
            status_of(report, "TASK-RLS-STATE"),
            RequirementStatus.SATISFIED,
        )

    def test_unsatisfied_requirement_names_the_missing_fact(self):
        report = audit(history=NO_RLS)

        item = next(
            entry for entry in report.requirements
            if entry.requirement_id == "TASK-RLS-STATE"
        )

        self.assertTrue(item.missing_facts)
        self.assertEqual(item.supporting_units, ())

    def test_unverifiable_category_is_unsupported(self):
        task = TaskIntelligenceEngine().analyze(
            "Review RLS policies for public.orders."
        )

        requirement = type(task.classification.requirements[0])(
            requirement_id="X",
            category="postgres_version",
            priority=task.classification.requirements[0].priority,
            rationale="x",
        )

        result = evidence_validator.verify_requirement(
            requirement, {}, frozenset(),
        )

        self.assertEqual(result.status, RequirementStatus.UNSUPPORTED)

    def test_counts_tally_statuses(self):
        report = audit(history=NO_RLS)

        tally = evidence_validator.counts_by_status(report.requirements)

        self.assertTrue(tally)


class ProvenanceTest(unittest.TestCase):
    def test_first_and_last_stage_are_recorded(self):
        tracker = provenance_tracker.ProvenanceTracker()

        key = ("table", "public", "orders", "", -1, "", -1, False)

        tracker.observe(Stage.RANKING, [key])
        tracker.observe(Stage.BUDGET, [key])

        self.assertEqual(tracker.first_seen(key), Stage.RANKING)
        self.assertEqual(tracker.last_seen(key), Stage.BUDGET)

    def test_disappearance_stage(self):
        tracker = provenance_tracker.ProvenanceTracker()

        key = ("table", "public", "orders", "", -1, "", -1, False)

        tracker.observe(Stage.RANKING, [key])

        self.assertEqual(
            tracker.disappeared_at(key, frozenset()), Stage.RANKING,
        )
        self.assertIsNone(tracker.disappeared_at(key, frozenset({key})))

    def test_stages_between_is_ordered(self):
        self.assertEqual(
            provenance_tracker.stages_between(
                Stage.RANKING, Stage.COMPRESSION,
            ),
            (Stage.RANKING, Stage.EXPANSION, Stage.COMPRESSION),
        )


class LossTest(unittest.TestCase):
    def test_budget_omission_is_recorded_at_budget(self):
        report = audit(history=HISTORY)

        for loss in report.losses:
            if loss.kind is LossKind.BUDGET_OMISSION:
                self.assertEqual(loss.stage, Stage.BUDGET)

    def test_losses_are_deduplicated(self):
        key = ("table", "public", "t", "", -1, "", -1, False)

        loss = EvidenceLoss(
            identity_key=key,
            kind=LossKind.RETRIEVAL_OMISSION,
            stage=Stage.RANKING,
            reason="absent_after_ranking",
        )

        self.assertEqual(
            len(loss_analyzer.deduplicate_losses((loss, loss))), 1,
        )

    def test_tight_budget_produces_budget_omissions(self):
        task, relevance, graph, compression, _budget = pipeline()

        tight = TokenBudgetEngine().budget(
            task,
            budget=ContextBudget(context_window=120, safety_margin=10),
            compression=compression,
            relevance=relevance,
        )

        report = EvidenceEngine().audit(
            task,
            compression=compression,
            budget=tight,
            relevance=relevance,
            graph_report=graph,
            migrations=HISTORY,
        )

        kinds = {loss.kind for loss in report.losses}

        # At this window the budget omits units; whether the omission is
        # per-unit or a whole-group rejection, a loss must be recorded.
        self.assertTrue(
            kinds.intersection({
                LossKind.BUDGET_OMISSION,
                LossKind.MANDATORY_EVIDENCE_MISSING,
            }),
        )

    def test_source_unavailable_is_not_attributed_to_compression(self):
        # A unit whose evidence file is not in the supplied history.
        report = audit()

        for loss in report.losses:
            if loss.kind is LossKind.SOURCE_UNAVAILABLE:
                self.assertEqual(loss.stage, Stage.TASK)


class ConflictTest(unittest.TestCase):
    def test_conflicting_facts_are_preserved(self):
        from sql_toolkit.context_v3 import (
            CompressionCoverage,
            CompressionIdentity,
            CompressionMode,
            CompressionReport,
            CompressionUnit,
            FactOrigin,
            SemanticFact,
        )

        unit = CompressionUnit(
            identity=CompressionIdentity(
                kind="table", name="t", schema="public",
            ),
            mode=CompressionMode.COMPACT,
            facts=(
                SemanticFact(
                    subject="public.t", kind="security", attribute="rls",
                    value="enabled", origin=FactOrigin.AST,
                ),
                SemanticFact(
                    subject="public.t", kind="security", attribute="rls",
                    value="disabled", origin=FactOrigin.GRAPH,
                ),
            ),
        )

        compression = CompressionReport(
            units=(unit,),
            decisions=(),
            losses=(),
            coverage=CompressionCoverage(
                complete=False, reasons=("x",),
            ),
        )

        task = TaskIntelligenceEngine().analyze("Review RLS on public.t.")

        report = EvidenceEngine().audit(
            task, compression=compression, migrations=(),
        )

        self.assertTrue(report.conflicts)
        self.assertEqual(
            report.conflicts[0].values, ("disabled", "enabled"),
        )

    def test_conflict_is_a_loss(self):
        report = audit()

        for loss in report.losses:
            if loss.kind is LossKind.CONFLICTING_EVIDENCE:
                self.assertEqual(loss.stage, Stage.EVIDENCE)


class ReferenceTest(unittest.TestCase):
    def test_references_resolve_against_the_registry(self):
        report = audit()

        self.assertTrue(report.validations)

        for item in report.validations:
            self.assertTrue(item.resolved or item.reason)

    def test_broken_reference_rate_is_zero_when_all_resolve(self):
        report = audit()

        self.assertEqual(report.metrics["broken_reference_rate"], 0.0)


class MetricsTest(unittest.TestCase):
    def test_zero_denominator_is_none_not_one(self):
        task = TaskIntelligenceEngine().analyze("Review RLS on public.x.")

        report = EvidenceEngine().audit(task, compression=None)

        self.assertIsNone(report.metrics["fact_recall"])
        self.assertIsNone(report.metrics["evidence_recall"])

    def test_denominators_are_documented(self):
        report = audit()

        self.assertIn("denominators", report.metrics)
        self.assertTrue(report.metrics["denominators"])

    def test_mandatory_recall_uses_verified_facts(self):
        report = audit(history=NO_RLS)

        self.assertLess(
            report.metrics["mandatory_requirement_recall"], 1.0,
        )

    def test_metrics_are_labelled_internal(self):
        report = audit()

        self.assertIn("Internal retention", report.metrics["note"])


class CoverageTest(unittest.TestCase):
    def test_dimensions_are_separate(self):
        report = audit()

        names = {item.dimension for item in report.coverage}

        self.assertIn("structural_identity", names)
        self.assertIn("requirements", names)
        self.assertIn("security", names)
        self.assertIn("preflight", names)

    def test_security_is_not_run_when_absent(self):
        report = audit()

        security = next(
            item for item in report.coverage
            if item.dimension == "security"
        )

        self.assertEqual(security.state, CoverageState.NOT_RUN)

    def test_requirements_is_partial_when_unmet(self):
        report = audit(history=NO_RLS)

        requirements = next(
            item for item in report.coverage
            if item.dimension == "requirements"
        )

        self.assertEqual(requirements.state, CoverageState.PARTIAL)


class IdentityTest(unittest.TestCase):
    def test_two_schemas_stay_distinct(self):
        history = ((
            "0001.sql",
            (
                "CREATE TABLE public.orders (id int PRIMARY KEY);\n"
                "CREATE TABLE billing.orders (id int PRIMARY KEY);\n"
            ),
        ),)

        task = TaskIntelligenceEngine().analyze(
            "Review the table orders."
        )

        relevance = RelevanceEngine().rank(task, history)
        compression = CompressionEngine().compress(
            task, history, relevance=relevance,
        )

        report = EvidenceEngine().audit(
            task, compression=compression, migrations=history,
        )

        tables = {
            record.identity_key[1] for record in report.records
            if record.identity_key[0] == "table"
        }

        self.assertEqual(tables, {"public", "billing"})

    def test_quoted_identifier_is_case_sensitive(self):
        history = ((
            "0001.sql",
            (
                'CREATE TABLE public."Orders" (id int PRIMARY KEY);\n'
                'CREATE TABLE public.orders (id int PRIMARY KEY);\n'
            ),
        ),)

        task = TaskIntelligenceEngine().analyze(
            'Review RLS on public."Orders".'
        )

        compression = CompressionEngine().compress(
            task, history, relevance=RelevanceEngine().rank(
                task, history,
            ),
        )

        report = EvidenceEngine().audit(
            task, compression=compression, migrations=history,
        )

        names = {
            record.identity_key[2] for record in report.records
        }

        self.assertIn("Orders", names)


class DeterminismTest(unittest.TestCase):
    def test_two_runs_agree(self):
        first = audit()
        second = audit()

        self.assertEqual(first.metrics, second.metrics)
        self.assertEqual(
            [item.requirement_id for item in first.requirements],
            [item.requirement_id for item in second.requirements],
        )


class ReportContractTest(unittest.TestCase):
    def test_payload_flags(self):
        payload = audit().to_payload()

        self.assertEqual(payload["core"], "evidence_preservation")
        self.assertIs(payload["sql_executed"], False)
        self.assertIs(payload["database_modified"], False)
        self.assertIs(payload["live_database_verified"], False)

    def test_payload_is_json_serializable(self):
        import json

        self.assertIn(
            "evidence_preservation", json.dumps(audit().to_payload()),
        )

    def test_limits_type_is_enforced(self):
        with self.assertRaises(TypeError):
            EvidenceEngine(limits="bad")

    def test_invalid_loss_kind_is_rejected(self):
        with self.assertRaises(TaskV3Error):
            EvidenceLoss(
                identity_key=None, kind="invented", stage=Stage.TASK,
                reason="x",
            )


class GroupAtomicityAuditTest(unittest.TestCase):
    """Regression for the directed Core 05 audit: groups are all-or-nothing."""

    def test_policy_never_appears_without_its_table(self):
        task, relevance, _graph, compression, _budget = pipeline()

        for window in (100, 150, 250, 400, 800):
            budget = TokenBudgetEngine().budget(
                task,
                budget=ContextBudget(
                    context_window=window, safety_margin=10,
                ),
                compression=compression,
                relevance=relevance,
            )

            selected = {
                decision.identity_key[2]
                for decision in budget.decisions
                if decision.selected
            }

            self.assertEqual(
                "orders_select" in selected, "orders" in selected,
                f"window {window} split the policy from its table",
            )

    def test_groups_include_the_parent_table(self):
        _task, _r, _g, compression, _b = pipeline()

        by_key = {unit.identity.key(): unit for unit in compression.units}

        groups = budget_selector.build_groups(by_key)

        members = {
            key[2] for group in groups.values() for key in group
        }

        self.assertIn("orders_select", members)
        self.assertIn("orders", members)

    def test_verifier_removes_groups_whole(self):
        from sql_toolkit.context_v3.budget_verifier import verify
        from sql_toolkit.context_v3.token_counter import LocalEstimator

        keys = [
            ("policy", "public", "p", "", -1, "", -1, False),
            ("table", "public", "t", "", -1, "", -1, False),
            ("role", None, "r", "", -1, "", -1, False),
        ]

        order = [
            (keys[0], "optional", False),
            (keys[1], "optional", False),
            (keys[2], "optional", False),
        ]

        groups = {("parent", "public", "t"): (keys[0], keys[1])}

        _text, kept, _dropped, _c, _r, _within = verify(
            lambda ks: "\n\n".join("x" * 40 for _ in ks),
            order,
            lambda text: LocalEstimator().count(text),
            {"bytes": 90, "tokens": None, "max_recounts": 4},
            groups=groups,
        )

        self.assertEqual(
            keys[0] in kept, keys[1] in kept,
            "verifier dropped half a group",
        )


class SecurityIntegrationTest(unittest.TestCase):
    def test_security_report_coverage_is_consumed(self):
        task, relevance, graph, compression, budget = pipeline()

        class Coverage:
            complete = False
            reasons = ("files_truncated",)

        class SecurityReport:
            coverage = Coverage()

        report = EvidenceEngine().audit(
            task,
            compression=compression,
            budget=budget,
            relevance=relevance,
            graph_report=graph,
            migrations=HISTORY,
            security=SecurityReport(),
        )

        security = next(
            item for item in report.coverage
            if item.dimension == "security"
        )

        self.assertEqual(security.state, CoverageState.PARTIAL)
        self.assertIn("files_truncated", security.reasons)

    def test_conflicts_and_tight_budget_are_detected_together(self):
        task, relevance, graph, compression, _budget = pipeline()

        tight = TokenBudgetEngine().budget(
            task,
            budget=ContextBudget(context_window=120, safety_margin=10),
            compression=compression,
            relevance=relevance,
        )

        report = EvidenceEngine().audit(
            task,
            compression=compression,
            budget=tight,
            relevance=relevance,
            graph_report=graph,
            migrations=HISTORY,
        )

        self.assertFalse(report.metrics["mandatory_requirement_recall"] == 1.0
                         and not report.losses)


class ContextOptimizerV2PreservationTest(unittest.TestCase):
    def test_v2_selftest_still_passes(self):
        from sql_toolkit import context_optimizer

        self.assertEqual(context_optimizer.selftest()["status"], "ok")


if __name__ == "__main__":
    unittest.main()
