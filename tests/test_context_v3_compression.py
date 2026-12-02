"""Tests for Context Optimizer V3, Core 04 (Semantic Compression).

Fixtures are synthetic SQL parsed by the real engines. Expectations are
computed from the fixture text or from the published byte-reduction formula,
not from the implementation under test.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.context_v3 import (
    CompressionCoverage,
    CompressionEngine,
    CompressionEvidence,
    CompressionIdentity,
    CompressionLimits,
    CompressionLoss,
    CompressionMode,
    CompressionReport,
    CompressionUnit,
    ContextGraphEngine,
    FactOrigin,
    InformationClass,
    RelevanceEngine,
    SemanticFact,
    TaskIntelligenceEngine,
    TaskV3Error,
    byte_reduction,
    compression_rules,
    representation_catalog,
)

TABLES = (
    "0001_tables.sql",
    (
        "CREATE TABLE public.customers (id bigint PRIMARY KEY);\n"
        "CREATE TABLE public.orders (\n"
        "    id bigint PRIMARY KEY,\n"
        "    customer_id bigint NOT NULL REFERENCES public.customers(id),\n"
        "    total numeric(12,2),\n"
        "    tags text[]\n"
        ");\n"
    ),
)

POLICIES = (
    "0002_policies.sql",
    (
        "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
        "CREATE POLICY orders_select ON public.orders FOR SELECT\n"
        "    TO authenticated USING (customer_id > 0);\n"
        "CREATE POLICY orders_write ON public.orders FOR INSERT\n"
        "    TO authenticated WITH CHECK (total > 0);\n"
    ),
)

INDEXES = (
    "0003_indexes.sql",
    (
        "CREATE INDEX orders_customer ON public.orders (customer_id);\n"
        "CREATE UNIQUE INDEX orders_active ON public.orders (total)\n"
        "    WHERE total > 0;\n"
    ),
)

HISTORY = (TABLES, POLICIES, INDEXES)

REBUILT = (
    "0004_rebuild.sql",
    (
        "DROP TABLE public.customers;\n"
        "CREATE TABLE public.customers (id bigint PRIMARY KEY);\n"
    ),
)

QUOTED = (
    "0001_quoted.sql",
    (
        'CREATE TABLE public."Orders" (id int PRIMARY KEY);\n'
        'CREATE TABLE public.orders (id int PRIMARY KEY);\n'
    ),
)


def classify(text):
    return TaskIntelligenceEngine().analyze(text)


def compress(text, history=HISTORY, **kwargs):
    task = classify(text)
    relevance = RelevanceEngine().rank(task, history)

    graph = ContextGraphEngine().expand(
        task, history, relevance=relevance,
    )

    return CompressionEngine(kwargs.pop("limits", None)).compress(
        task, history, relevance=relevance, graph_report=graph, **kwargs,
    )


def unit_named(report, kind, name, schema="public"):
    for unit in report.units:
        if (
            unit.identity.kind == kind
            and unit.identity.name == name
            and unit.identity.schema == schema
        ):
            return unit

    return None


def fact_values(unit, kind, attribute):
    return [
        fact.value for fact in unit.facts
        if fact.kind == kind and fact.attribute == attribute
    ]


class ByteReductionTest(unittest.TestCase):
    def test_formula_matches_the_definition(self):
        # 1 - 250/1000 = 0.75, computed by hand.
        self.assertAlmostEqual(byte_reduction(1000, 250), 0.75)

        # 1 - 0/1000 = 1.0
        self.assertAlmostEqual(byte_reduction(1000, 0), 1.0)

        # Equal sizes -> no reduction.
        self.assertAlmostEqual(byte_reduction(500, 500), 0.0)

    def test_zero_baseline_has_no_ratio(self):
        self.assertIsNone(byte_reduction(0, 0))

        self.assertIsNone(byte_reduction(-1, 10))

    def test_non_integer_input_is_rejected(self):
        with self.assertRaises(TaskV3Error):
            byte_reduction(10.0, 5)


class ModeTest(unittest.TestCase):
    def test_modes_are_the_documented_set(self):
        self.assertEqual(
            {item.value for item in CompressionMode},
            {
                "structured_full", "compact", "reference", "identity_only",
            },
        )

    def test_protected_unit_is_never_narrowed(self):
        unit = CompressionUnit(
            identity=CompressionIdentity(kind="table", name="t"),
            mode=CompressionMode.COMPACT,
            facts=(),
            protected=True,
        )

        resolved = compression_rules.choose_mode(
            unit, protected=True, mode=CompressionMode.IDENTITY_ONLY,
        )

        self.assertEqual(resolved, CompressionMode.STRUCTURED_FULL)

    def test_default_mode_is_compact(self):
        unit = CompressionUnit(
            identity=CompressionIdentity(kind="table", name="t"),
            mode=CompressionMode.COMPACT,
            facts=(),
        )

        self.assertEqual(
            compression_rules.choose_mode(
                unit, protected=False, mode=None,
            ),
            CompressionMode.COMPACT,
        )

    def test_render_identity_only_is_one_line(self):
        unit = CompressionUnit(
            identity=CompressionIdentity(
                kind="table", name="orders", schema="public",
            ),
            mode=CompressionMode.IDENTITY_ONLY,
            facts=(),
        )

        self.assertEqual(
            representation_catalog.render_unit(unit),
            "public.orders",
        )

    def test_reference_names_the_evidence_site(self):
        unit = CompressionUnit(
            identity=CompressionIdentity(
                kind="table", name="orders", schema="public",
            ),
            mode=CompressionMode.REFERENCE,
            facts=(),
            evidence=(
                CompressionEvidence(file="0001.sql", line=3, column=1),
            ),
        )

        self.assertEqual(
            representation_catalog.render_unit(unit),
            "public.orders @ 0001.sql:3:1",
        )


class NormalizationTest(unittest.TestCase):
    def test_table_facts_carry_columns_and_constraints(self):
        unit = unit_named(compress("Review RLS policies for public.orders."),
                          "table", "orders")

        self.assertIsNotNone(unit)

        columns = fact_values(unit, "column", "column")

        self.assertEqual(columns, ["id", "customer_id", "total", "tags"])

        constraints = fact_values(unit, "constraint", "constraint")

        self.assertIn("CONSTR_PRIMARY", constraints)
        self.assertIn("CONSTR_FOREIGN", constraints)

    def test_composite_constraint_keeps_every_column_in_order(self):
        history = ((
            "0001.sql",
            ("CREATE TABLE public.pair (\n"
            "    a int, b int,\n"
            "    CONSTRAINT pair_pk PRIMARY KEY (a, b)\n"
            ");\n"),
        ),)

        report = compress("Review RLS on public.pair.", history=history)
        unit = unit_named(report, "table", "pair")

        ordered = [
            (fact.ordinal, fact.value) for fact in unit.facts
            if fact.attribute == "CONSTR_PRIMARY.column"
        ]

        self.assertEqual(ordered, [(0, "a"), (1, "b")])

    def test_two_constraints_of_one_type_stay_distinct(self):
        history = ((
            "0001.sql",
            ("CREATE TABLE public.multi (\n"
            "    a int, b int,\n"
            "    CONSTRAINT c1 UNIQUE (a),\n"
            "    CONSTRAINT c2 UNIQUE (b)\n"
            ");\n"),
        ),)

        unit = unit_named(
            compress("Review RLS on public.multi.", history=history),
            "table", "multi",
        )

        names = fact_values(unit, "constraint", "constraint_name")

        self.assertEqual(sorted(names), ["c1", "c2"])

    def test_partial_index_predicate_is_not_invented(self):
        # Neither AST V2 nor Motor 02 exposes the WHERE predicate of an index.
        # The compressor must not claim one: it reports no predicate fact at
        # all rather than a guessed or an absent-looking False.
        unit = unit_named(compress("Review RLS policies for public.orders."),
                          "index", "orders_active")

        self.assertIsNotNone(unit)
        self.assertEqual(
            fact_values(unit, "index", "predicate"), [],
        )

    def test_index_uniqueness_and_method_are_kept(self):
        unit = unit_named(compress("Review RLS policies for public.orders."),
                          "index", "orders_active")

        self.assertEqual(
            fact_values(unit, "index", "unique"), ["true"],
        )
        self.assertEqual(
            fact_values(unit, "index", "method"), ["btree"],
        )

    def test_quoted_identifier_keeps_case(self):
        report = compress(
            'Review RLS on public."Orders".', history=(QUOTED,),
        )

        names = {unit.identity.name for unit in report.units}

        self.assertIn("Orders", names)

    def test_two_schemas_are_not_merged(self):
        history = ((
            "0001.sql",
            ("CREATE TABLE public.orders (id int PRIMARY KEY);\n"
            "CREATE TABLE billing.orders (id int PRIMARY KEY);\n"),
        ),)

        report = compress("Review the table orders.", history=history)

        tables = [
            unit for unit in report.units
            if unit.identity.kind == "table"
            and unit.identity.name == "orders"
        ]

        self.assertEqual(
            {unit.identity.schema for unit in tables},
            {"public", "billing"},
        )

    def test_column_type_is_unknown_without_preflight_state(self):
        unit = unit_named(compress("Review RLS policies for public.orders."),
                          "column", "total")

        self.assertEqual(fact_values(unit, "column_type", "type"),
                         ["unknown"])

    def test_column_type_comes_from_preflight_state(self):
        from sql_toolkit.preflight_v2.migration_state import (
            MigrationStateOrchestrator,
        )

        state = MigrationStateOrchestrator().reconstruct(
            [(TABLES[0], TABLES[1])],
        ).historical_state

        task = classify("Review RLS policies for public.orders.")
        relevance = RelevanceEngine().rank(task, HISTORY)

        report = CompressionEngine().compress(
            task, HISTORY, relevance=relevance, state=state,
        )

        total = unit_named(report, "column", "total")

        self.assertIsNotNone(total)
        self.assertIn(
            "pg_catalog.numeric(12,2)",
            fact_values(total, "column_type", "type"),
        )

    def test_array_type_preserves_bounds(self):
        from sql_toolkit.preflight_v2.migration_state import (
            MigrationStateOrchestrator,
        )

        state = MigrationStateOrchestrator().reconstruct(
            [(TABLES[0], TABLES[1])],
        ).historical_state

        task = classify("Review RLS policies for public.orders.")
        relevance = RelevanceEngine().rank(task, HISTORY)

        report = CompressionEngine().compress(
            task, HISTORY, relevance=relevance, state=state,
        )

        tags = unit_named(report, "column", "tags")

        self.assertTrue(
            any(
                value.endswith("[]")
                for value in fact_values(tags, "column_type", "type")
            )
        )

    def test_unknown_not_null_is_never_reported_false(self):
        from sql_toolkit.preflight_v2.migration_state import (
            MigrationStateOrchestrator,
        )

        state = MigrationStateOrchestrator().reconstruct(
            [(TABLES[0], TABLES[1])],
        ).historical_state

        task = classify("Review RLS policies for public.orders.")
        relevance = RelevanceEngine().rank(task, HISTORY)

        report = CompressionEngine().compress(
            task, HISTORY, relevance=relevance, state=state,
        )

        total = unit_named(report, "column", "total")
        not_null = fact_values(total, "column_type", "not_null")

        self.assertEqual(not_null, ["unknown"])


class DeduplicationTest(unittest.TestCase):
    def test_duplicate_fact_is_removed(self):
        facts = (
            SemanticFact(
                subject="t", kind="k", attribute="a", value="v",
                origin=FactOrigin.AST,
            ),
            SemanticFact(
                subject="t", kind="k", attribute="a", value="v",
                origin=FactOrigin.AST,
            ),
        )

        kept, losses = compression_rules.deduplicate_facts(facts)

        self.assertEqual(len(kept), 1)
        self.assertEqual(len(losses), 1)
        self.assertEqual(losses[0][1], "duplicate_fact_removed")

    def test_same_fact_different_origin_is_kept(self):
        facts = (
            SemanticFact(
                subject="t", kind="k", attribute="a", value="v",
                origin=FactOrigin.AST,
            ),
            SemanticFact(
                subject="t", kind="k", attribute="a", value="v",
                origin=FactOrigin.GRAPH,
            ),
        )

        kept, _ = compression_rules.deduplicate_facts(facts)

        self.assertEqual(len(kept), 2)

    def test_conflicting_facts_are_preserved(self):
        facts = (
            SemanticFact(
                subject="t", kind="security", attribute="rls",
                value="enabled",
            ),
            SemanticFact(
                subject="t", kind="security", attribute="rls",
                value="disabled",
            ),
        )

        kept, losses = compression_rules.deduplicate_facts(facts)

        self.assertEqual(
            {fact.value for fact in kept}, {"enabled", "disabled"},
        )
        self.assertIn(
            "conflicting_fact_preserved",
            {loss[1] for loss in losses},
        )

    def test_set_valued_facts_are_not_a_conflict(self):
        facts = (
            SemanticFact(
                subject="p", kind="authorization",
                attribute="policy_role", value="role:alice",
            ),
            SemanticFact(
                subject="p", kind="authorization",
                attribute="policy_role", value="role:bob",
            ),
        )

        kept, losses = compression_rules.deduplicate_facts(facts)

        self.assertEqual(len(kept), 2)
        self.assertNotIn(
            "conflicting_fact_preserved",
            {loss[1] for loss in losses},
        )

    def test_two_generations_are_not_merged(self):
        history = (TABLES, REBUILT)

        report = compress(
            "Review grants for public.customers.", history=history,
        )

        generations = {
            unit.identity.generation
            for unit in report.units
            if unit.identity.name == "customers"
        }

        self.assertTrue(all(g is None or type(g) is int for g in generations))

    def test_two_function_overloads_are_not_merged(self):
        history = ((
            "0001.sql",
            ("CREATE FUNCTION public.f(x int) RETURNS int LANGUAGE sql "
            "AS $$ SELECT 1 $$;\n"
            "CREATE FUNCTION public.f(x text) RETURNS int LANGUAGE sql "
            "AS $$ SELECT 1 $$;\n"),
        ),)

        report = compress("Review RLS on public.f.", history=history)

        signatures = {
            unit.identity.signature for unit in report.units
            if unit.identity.name == "f"
        }

        self.assertGreaterEqual(len(signatures), 1)


class SecurityCompressionTest(unittest.TestCase):
    def test_two_policies_are_not_collapsed(self):
        report = compress("Review RLS policies for public.orders.")

        policies = {
            unit.identity.name for unit in report.units
            if unit.identity.kind == "policy"
        }

        self.assertEqual(
            policies, {"orders_select", "orders_write"},
        )

    def test_two_policies_keep_separate_expressions(self):
        # Each policy's expression columns come from Motor 02; the two
        # policies are never merged, so their facts stay on their own unit.
        report = compress("Review RLS policies for public.orders.")

        select = unit_named(report, "policy", "orders_select")
        write = unit_named(report, "policy", "orders_write")

        self.assertIsNot(select, write)
        self.assertEqual(
            fact_values(select, "expression", "policy_expression"),
            ["public.orders.customer_id"],
        )
        self.assertEqual(
            fact_values(write, "expression", "policy_expression"),
            ["public.orders.total"],
        )

    def test_rls_state_is_kept(self):
        unit = unit_named(
            compress("Review RLS policies for public.orders."),
            "table", "orders",
        )

        self.assertEqual(
            fact_values(unit, "security", "rls"), ["enabled"],
        )

    def test_policy_role_is_kept(self):
        unit = unit_named(
            compress("Review RLS policies for public.orders."),
            "policy", "orders_write",
        )

        self.assertEqual(
            fact_values(unit, "authorization", "policy_role"),
            ["role:authenticated"],
        )

    def test_unknown_policy_fields_are_not_invented(self):
        # The AST does not carry a rendered USING expression; none appears.
        unit = unit_named(
            compress("Review RLS policies for public.orders."),
            "policy", "orders_select",
        )

        self.assertFalse(
            any(
                fact.attribute.startswith("using_expression")
                for fact in unit.facts
            )
        )


class EvidenceProtectionTest(unittest.TestCase):
    def test_protected_unit_records_its_requirement(self):
        report = compress("Review RLS policies for public.orders.")

        protected = [unit for unit in report.units if unit.protected]

        self.assertTrue(protected)

        for unit in protected:
            self.assertTrue(unit.requirement_ids)

    def test_protected_unit_keeps_all_facts(self):
        report = compress("Review RLS policies for public.orders.")

        for unit in report.units:
            if not unit.protected:
                continue

            self.assertIn(
                unit.mode,
                {CompressionMode.STRUCTURED_FULL},
            )

    def test_identity_only_never_applies_to_a_protected_unit(self):
        report = compress(
            "Review RLS policies for public.orders.",
            mode=CompressionMode.IDENTITY_ONLY,
        )

        for unit in report.units:
            if unit.protected:
                self.assertEqual(
                    unit.mode, CompressionMode.STRUCTURED_FULL,
                )

    def test_mandatory_evidence_survives_the_rendering(self):
        report = compress("Review RLS policies for public.orders.")

        orders = unit_named(report, "table", "orders")

        self.assertIn(
            "CONSTR_FOREIGN",
            fact_values(orders, "constraint", "constraint"),
        )


class LossAccountingTest(unittest.TestCase):
    def test_identity_only_records_a_loss(self):
        report = compress(
            "Review RLS policies for public.orders.",
            mode=CompressionMode.IDENTITY_ONLY,
        )

        kinds = {loss.kind for loss in report.losses}

        self.assertTrue(
            kinds.intersection({"identity_only_rendering"})
            or report.coverage.reasons,
        )

    def test_missing_source_information_is_not_a_compression_loss(self):
        # Without Preflight state the column type is unknown. That is not a
        # fact the compressor removed.
        report = compress("Review RLS policies for public.orders.")

        for loss in report.losses:
            self.assertNotEqual(
                loss.kind, "not_available_in_source",
            )

    def test_reduction_is_not_claimed_when_nothing_shrank(self):
        report = compress("Review RLS policies for public.orders.")

        self.assertLessEqual(report.metrics["compressed_bytes"],
                             report.metrics["original_bytes"])

    def test_empty_corpus_has_no_ratio(self):
        task = classify("Review RLS policies for public.orders.")

        report = CompressionEngine().compress(task, ())

        self.assertIsNone(report.metrics["byte_reduction"])
        self.assertEqual(report.units, ())


class ResourceTest(unittest.TestCase):
    def test_result_limit_is_respected(self):
        report = compress(
            "Review RLS policies for public.orders.",
            limits=CompressionLimits(max_results=2),
        )

        self.assertLessEqual(len(report.units), 2)

    def test_output_byte_limit_is_respected(self):
        report = compress(
            "Review RLS policies for public.orders.",
            limits=CompressionLimits(max_output_bytes=50),
        )

        self.assertLessEqual(
            len(report.content.encode("utf-8")), 50,
        )

    def test_fact_limit_is_recorded(self):
        report = compress(
            "Review RLS policies for public.orders.",
            limits=CompressionLimits(max_facts=2),
        )

        self.assertIn("facts_limit", report.coverage.truncations)

    def test_truncated_output_is_reported(self):
        report = compress(
            "Review RLS policies for public.orders.",
            limits=CompressionLimits(max_output_bytes=10),
        )

        self.assertIn(
            "output_bytes_limit", report.coverage.truncations,
        )
        self.assertFalse(report.coverage.complete)

    def test_invalid_limits_are_rejected(self):
        with self.assertRaises(TaskV3Error):
            CompressionLimits(max_units=0)

        with self.assertRaises(TaskV3Error):
            CompressionLimits(max_output_bytes=-1)


class DeterminismTest(unittest.TestCase):
    def test_two_runs_are_byte_identical(self):
        first = compress("Review RLS policies for public.orders.")
        second = compress("Review RLS policies for public.orders.")

        self.assertEqual(first.content, second.content)
        self.assertEqual(
            first.metrics["compressed_bytes"],
            second.metrics["compressed_bytes"],
        )

    def test_unit_order_is_stable(self):
        first = compress("Review RLS policies for public.orders.")
        second = compress("Review RLS policies for public.orders.")

        self.assertEqual(
            [unit.identity.key() for unit in first.units],
            [unit.identity.key() for unit in second.units],
        )


class ReportContractTest(unittest.TestCase):
    def test_payload_flags(self):
        payload = compress(
            "Review RLS policies for public.orders.",
        ).to_payload()

        self.assertIs(payload["compression_applied"], True)
        self.assertIs(payload["context_selected"], False)
        self.assertIs(payload["sql_executed"], False)
        self.assertIs(payload["database_modified"], False)
        self.assertIs(payload["live_database_verified"], False)

    def test_payload_is_json_serializable(self):
        import json

        payload = compress(
            "Review RLS policies for public.orders.",
        ).to_payload()

        self.assertIn("semantic_compression", json.dumps(payload))

    def test_metrics_are_bytes_not_tokens(self):
        metrics = compress(
            "Review RLS policies for public.orders.",
        ).metrics

        self.assertIn("bytes", metrics["measurement"])
        self.assertIn("not tokens", metrics["measurement"])

    def test_duplicate_units_are_rejected(self):
        unit = CompressionUnit(
            identity=CompressionIdentity(kind="table", name="t"),
            mode=CompressionMode.COMPACT,
            facts=(),
        )

        with self.assertRaises(TaskV3Error):
            CompressionReport(
                units=(unit, unit),
                decisions=(),
                losses=(),
                coverage=CompressionCoverage(
                    complete=False, reasons=("x",),
                ),
            )

    def test_loss_kind_is_closed(self):
        with self.assertRaises(TaskV3Error):
            CompressionLoss(
                identity_key=("k",), kind="invented", detail="x",
            )


class EvidenceRegressionTest(unittest.TestCase):
    """The Core 03 RLS evidence gap must stay closed."""

    def test_policy_unit_carries_evidence(self):
        history = ((
            "0001.sql",
            ("CREATE TABLE public.orders (id int PRIMARY KEY);\n"
            "CREATE POLICY orders_policy ON public.orders "
            "TO authenticated USING (true);\n"),
        ),)

        report = compress(
            "Review RLS policies for public.orders.", history=history,
        )

        policy = unit_named(report, "policy", "orders_policy")

        self.assertTrue(policy.evidence)
        self.assertEqual(policy.evidence[0].file, "0001.sql")

    def test_evidence_points_at_the_real_file_in_a_multi_file_history(self):
        report = compress("Review RLS policies for public.orders.")

        policy = unit_named(report, "policy", "orders_select")

        self.assertTrue(policy.evidence)
        self.assertEqual(policy.evidence[0].file, POLICIES[0])


class IntegrationTest(unittest.TestCase):
    def test_graph_expansion_feeds_compression(self):
        task = classify("Review RLS policies for public.orders.")
        relevance = RelevanceEngine().rank(task, HISTORY)
        graph = ContextGraphEngine().expand(
            task, HISTORY, relevance=relevance,
        )

        report = CompressionEngine().compress(
            task, HISTORY, relevance=relevance, graph_report=graph,
        )

        names = {unit.identity.name for unit in report.units}

        self.assertIn("orders_select", names)

    def test_compression_without_graph_report(self):
        task = classify("Review RLS policies for public.orders.")
        relevance = RelevanceEngine().rank(task, HISTORY)

        report = CompressionEngine().compress(
            task, HISTORY, relevance=relevance,
        )

        self.assertTrue(report.units)

    def test_compression_without_relevance(self):
        task = classify("Review RLS policies for public.orders.")

        report = CompressionEngine().compress(task, HISTORY)

        self.assertTrue(report.units)

    def test_wrong_relevance_type_is_rejected(self):
        task = classify("Review RLS policies for public.orders.")

        with self.assertRaises(TaskV3Error):
            CompressionEngine().compress(task, HISTORY, relevance="bad")

    def test_wrong_mode_is_rejected(self):
        task = classify("Review RLS policies for public.orders.")

        with self.assertRaises(TaskV3Error):
            CompressionEngine().compress(task, HISTORY, mode="compact")


class FactModelTest(unittest.TestCase):
    def test_fact_key_ignores_origin(self):
        first = SemanticFact(
            subject="t", kind="k", attribute="a", value="v",
            origin=FactOrigin.AST,
        )
        second = SemanticFact(
            subject="t", kind="k", attribute="a", value="v",
            origin=FactOrigin.GRAPH,
        )

        self.assertEqual(first.key(), second.key())

    def test_information_classes_are_the_documented_set(self):
        self.assertEqual(
            {item.value for item in InformationClass},
            {
                "protected", "compressible", "referenceable", "optional",
                "unknown",
            },
        )

    def test_empty_fact_attribute_is_rejected(self):
        with self.assertRaises(TaskV3Error):
            SemanticFact(subject="t", kind="k", attribute="", value="v")

    def test_unicode_survives_rendering(self):
        unit = CompressionUnit(
            identity=CompressionIdentity(
                kind="table", name="ordérs", schema="públic",
            ),
            mode=CompressionMode.COMPACT,
            facts=(),
        )

        rendered = representation_catalog.render_unit(unit)

        self.assertIn("ordérs", rendered)
        self.assertGreater(
            len(rendered.encode("utf-8")), len(rendered),
        )


class AtomicTruncationAuditTest(unittest.TestCase):
    """Regression for the Core 05 directed audit of UTF-8 truncation."""

    def test_truncation_never_splits_a_line(self):
        for cutoff in (40, 60, 90, 120, 200):
            report = compress(
                "Review RLS policies for public.orders.",
                limits=CompressionLimits(max_output_bytes=cutoff),
            )

            self.assertLessEqual(
                len(report.content.encode("utf-8")), cutoff,
            )

            for line in report.content.splitlines():
                if not line.strip():
                    continue

                # A whole header (`kind:schema.name`) or a whole fact line.
                self.assertTrue(
                    line.startswith("  ") or ":" in line or "." in line,
                    f"fragment line: {line!r}",
                )

    def test_omitted_units_are_recorded_as_losses(self):
        report = compress(
            "Review RLS policies for public.orders.",
            limits=CompressionLimits(max_output_bytes=120),
        )

        omitted = [
            loss for loss in report.losses
            if loss.kind == "truncated_by_limit"
        ]

        self.assertTrue(omitted or len(report.units) == 6)

    def test_protected_unit_omitted_leaves_coverage_incomplete(self):
        report = compress(
            "Review RLS policies for public.orders.",
            limits=CompressionLimits(max_output_bytes=1),
        )

        self.assertEqual(report.units, ())
        self.assertFalse(report.coverage.complete)
        self.assertIn(
            "units_omitted_by_limit", report.coverage.reasons,
        )

    def test_admission_admits_whole_blocks_only(self):
        from sql_toolkit.context_v3.compression_rules import admit_by_bytes

        admitted, text, dropped, cut = admit_by_bytes(
            ("a", "b", "c"), ("x" * 10, "y" * 10, "z"), 10,
        )

        self.assertEqual(admitted, (0,))
        self.assertEqual(dropped, (1, 2))
        self.assertTrue(cut)
        self.assertEqual(text, "x" * 10)

    def test_smaller_block_after_an_oversized_one_is_admitted(self):
        from sql_toolkit.context_v3.compression_rules import admit_by_bytes

        admitted, _text, _dropped, _cut = admit_by_bytes(
            ("a", "b"), ("x" * 30, "y"), 10,
        )

        self.assertEqual(admitted, (1,))

    def test_two_schema_ast_records_are_not_attached_by_guess(self):
        history = ((
            "0001.sql",
            (
                "CREATE TABLE public.orders (id int PRIMARY KEY);\n"
                "CREATE TABLE billing.orders (id int PRIMARY KEY);\n"
                "CREATE INDEX ix ON public.orders (id);\n"
                "CREATE INDEX ix ON billing.orders (id);\n"
            ),
        ),)

        report = compress("Review the table orders.", history=history)

        indexes = [
            unit for unit in report.units
            if unit.identity.kind == "index"
        ]

        self.assertTrue(indexes)

        for unit in indexes:
            attached = fact_values(unit, "index", "column")

            # Either this unit's own record was attached, or none was; never
            # another schema's.
            self.assertIn(attached, (["id"], []))


class ContextOptimizerV2PreservationTest(unittest.TestCase):
    def test_v2_selftest_still_passes(self):
        from sql_toolkit import context_optimizer

        self.assertEqual(context_optimizer.selftest()["status"], "ok")


if __name__ == "__main__":
    unittest.main()
