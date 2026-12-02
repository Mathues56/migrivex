"""Tests for the Compatibility Core (Engine 04, fourth core).

Fixtures are real SQL parsed through the four engines; expectations come
from the SQL text and PostgreSQL's documented type behaviour, not from the
code under test.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit import dependency_graph_v2 as dg
from sql_toolkit.preflight_v2 import (
    CompatibilityDimension,
    CompatibilityEngine,
    CompatibilityLimits,
    CompatibilityStatus,
    ImpactEngine,
    MigrationStateOrchestrator,
    OperationEngine,
)
from sql_toolkit.preflight_v2.compatibility_catalog import (
    registered_rules,
)
from sql_toolkit.preflight_v2.type_compatibility import (
    compare_types,
    parse_type,
)


def state_of(*sources):
    return MigrationStateOrchestrator().reconstruct(
        [(f"{index}.sql", source) for index, source in enumerate(sources)]
    ).historical_state


def graph_of(*sources):
    collector = dg.extract_structured("\n".join(sources), "h.sql")
    return dg.DependencyGraph(
        collector.freeze(), declared=collector.registry.known()
    )


def analyze(candidate_sql, *, state=None, graph=None, impact=None,
            postgres_version=None, limits=None):
    operations = OperationEngine().analyze(
        [("candidate.sql", candidate_sql)], state=state
    )

    if graph is not None:
        impact = ImpactEngine().analyze(graph, operations.operations)

    return CompatibilityEngine(limits).analyze(
        operations.operations,
        state=state,
        impact=impact,
        postgres_version=postgres_version,
    )


def findings_for(report, rule_suffix):
    return [
        item for item in report.findings
        if item.rule_id.endswith(rule_suffix)
    ]


def type_findings(report):
    return [
        item for item in report.findings
        if item.type_compatibility is not None
    ]


class TypeParsingTests(unittest.TestCase):

    def test_known_aliases(self):
        self.assertEqual(parse_type("integer").canonical, "int4")
        self.assertEqual(parse_type("int").canonical, "int4")
        self.assertEqual(parse_type("varchar").canonical, "varchar")
        self.assertEqual(
            parse_type("character varying").canonical, "varchar"
        )
        self.assertEqual(
            parse_type("double precision").canonical, "float8"
        )

    def test_qualified_pg_catalog_type(self):
        parsed = parse_type("pg_catalog.int4")
        self.assertTrue(parsed.resolved)
        self.assertEqual(parsed.canonical, "int4")

    def test_modifiers_parsed(self):
        parsed = parse_type("numeric(12,2)")
        self.assertEqual(parsed.modifiers, ("12", "2"))

    def test_array_detected(self):
        parsed = parse_type("integer[]")
        self.assertTrue(parsed.is_array)
        self.assertEqual(parsed.canonical, "int4")

    def test_user_defined_type_unresolved(self):
        parsed = parse_type("app.my_enum")
        self.assertFalse(parsed.resolved)
        self.assertEqual(parsed.unsupported_reason, "user_defined_type")

    def test_unknown_name_unresolved(self):
        parsed = parse_type("mysterytype")
        self.assertFalse(parsed.resolved)
        self.assertEqual(parsed.unsupported_reason, "unknown_type")


class TypeConversionTests(unittest.TestCase):

    def test_integer_widening(self):
        result = compare_types("smallint", "integer")
        self.assertEqual(
            result.status, CompatibilityStatus.COMPATIBLE_WITHIN_MODEL
        )
        self.assertTrue(result.capacity_preserved)

    def test_integer_narrowing(self):
        result = compare_types("bigint", "integer")
        self.assertEqual(
            result.status, CompatibilityStatus.POTENTIALLY_INCOMPATIBLE
        )

    def test_varchar_widening_and_narrowing(self):
        self.assertEqual(
            compare_types("varchar(50)", "varchar(255)").status,
            CompatibilityStatus.COMPATIBLE_WITHIN_MODEL,
        )
        self.assertEqual(
            compare_types("varchar(255)", "varchar(50)").status,
            CompatibilityStatus.POTENTIALLY_INCOMPATIBLE,
        )

    def test_numeric_precision_reduction(self):
        result = compare_types("numeric(12,2)", "numeric(8,2)")
        self.assertEqual(
            result.status, CompatibilityStatus.POTENTIALLY_INCOMPATIBLE
        )

    def test_numeric_precision_increase(self):
        result = compare_types("numeric(12,2)", "numeric(14,4)")
        self.assertEqual(
            result.status, CompatibilityStatus.COMPATIBLE_WITHIN_MODEL
        )

    def test_text_to_varchar_narrowing(self):
        result = compare_types("text", "varchar(50)")
        self.assertEqual(
            result.status, CompatibilityStatus.POTENTIALLY_INCOMPATIBLE
        )

    def test_json_to_jsonb(self):
        result = compare_types("json", "jsonb")
        self.assertEqual(
            result.status, CompatibilityStatus.COMPATIBLE_WITHIN_MODEL
        )

    def test_integer_to_uuid_requires_explicit(self):
        result = compare_types("integer", "uuid")
        self.assertEqual(
            result.status, CompatibilityStatus.EXPLICIT_CONVERSION_REQUIRED
        )
        self.assertTrue(result.explicit_conversion_required)

    def test_using_clause_marks_declared_change(self):
        result = compare_types("integer", "uuid", using=True)
        self.assertEqual(
            result.status, CompatibilityStatus.DECLARED_CONTRACT_CHANGED
        )
        self.assertFalse(result.explicit_conversion_required)

    def test_timestamp_to_timestamptz(self):
        result = compare_types("timestamp", "timestamptz")
        self.assertEqual(
            result.status, CompatibilityStatus.EXPLICIT_CONVERSION_REQUIRED
        )

    def test_unknown_previous_type(self):
        result = compare_types(None, "uuid")
        self.assertEqual(result.status, CompatibilityStatus.UNKNOWN)

    def test_unknown_type_unsupported(self):
        result = compare_types("app.my_enum", "text")
        self.assertEqual(result.status, CompatibilityStatus.UNSUPPORTED)

    def test_same_type_not_applicable(self):
        result = compare_types("integer", "integer")
        self.assertEqual(
            result.status, CompatibilityStatus.NOT_APPLICABLE
        )

    def test_missing_modifier_is_unknown_not_unlimited(self):
        result = compare_types("varchar", "varchar(50)")
        self.assertEqual(result.status, CompatibilityStatus.UNKNOWN)


class EngineTypeIntegrationTests(unittest.TestCase):

    def setUp(self):
        self.state = state_of(
            "CREATE TABLE public.t (c integer, n numeric(12,2), "
            "v varchar(50), u varchar(20));"
        )

    def test_widening_reported_compatible(self):
        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c TYPE bigint;",
            state=self.state,
        )
        finding = type_findings(report)[0]

        self.assertEqual(finding.rule_id, "COMP-TYPE-WIDEN")
        self.assertEqual(
            finding.status, CompatibilityStatus.COMPATIBLE_WITHIN_MODEL
        )
        self.assertEqual(
            finding.dimension, CompatibilityDimension.TYPE_CONVERSION
        )
        tc = finding.type_compatibility
        self.assertEqual(tc.previous, "pg_catalog.int4")
        self.assertEqual(tc.proposed, "pg_catalog.int8")

    def test_unknown_prior_state_is_explicit(self):
        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN missing TYPE uuid;",
            state=self.state,
        )

        state_findings = findings_for(report, "COMP-STATE-UNKNOWN")
        self.assertTrue(state_findings)
        self.assertEqual(
            state_findings[0].status, CompatibilityStatus.UNKNOWN
        )

    def test_using_clause_preserved_and_not_evaluated(self):
        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c TYPE uuid USING c::text::uuid;",
            state=self.state,
        )

        using = findings_for(report, "COMP-TYPE-USING")
        self.assertTrue(using)
        self.assertTrue(any(
            "not evaluated" in limitation
            for limitation in using[0].limitations
        ))

    def test_unresolved_user_type(self):
        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c TYPE app.custom_enum;",
            state=self.state,
        )

        unresolved = findings_for(report, "COMP-TYPE-UNRESOLVED")
        self.assertTrue(unresolved)
        self.assertEqual(
            unresolved[0].status, CompatibilityStatus.UNSUPPORTED
        )


class StructuralTests(unittest.TestCase):

    def setUp(self):
        self.state = state_of(
            "CREATE TABLE public.t (c integer, keep text);"
        )

    def test_add_column_additive(self):
        report = analyze(
            "ALTER TABLE public.t ADD COLUMN extra text;",
            state=self.state,
        )
        finding = findings_for(report, "COMP-COLUMN-ADD")[0]

        self.assertEqual(
            finding.status, CompatibilityStatus.COMPATIBLE_WITHIN_MODEL
        )

    def test_drop_column_contract_changed(self):
        report = analyze(
            "ALTER TABLE public.t DROP COLUMN c;", state=self.state
        )
        finding = findings_for(report, "COMP-COLUMN-DROP")[0]

        self.assertEqual(
            finding.status, CompatibilityStatus.DECLARED_CONTRACT_CHANGED
        )

    def test_rename_column_contract_changed(self):
        report = analyze(
            "ALTER TABLE public.t RENAME COLUMN c TO d;", state=self.state
        )
        finding = findings_for(report, "COMP-COLUMN-RENAME")[0]

        self.assertEqual(
            finding.status, CompatibilityStatus.DECLARED_CONTRACT_CHANGED
        )

    def test_set_not_null_data_dimension(self):
        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c SET NOT NULL;",
            state=self.state,
        )
        finding = findings_for(report, "COMP-NULL-SET")[0]

        self.assertEqual(finding.dimension, CompatibilityDimension.DATA)
        self.assertEqual(
            finding.status, CompatibilityStatus.POTENTIALLY_INCOMPATIBLE
        )
        self.assertIn(
            "existing_nulls_not_verified", finding.conditions
        )

    def test_drop_not_null(self):
        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c DROP NOT NULL;",
            state=self.state,
        )
        finding = findings_for(report, "COMP-NULL-DROP")[0]

        self.assertEqual(
            finding.status, CompatibilityStatus.DECLARED_CONTRACT_CHANGED
        )

    def test_set_default_does_not_rewrite_rows(self):
        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c SET DEFAULT 0;",
            state=self.state,
        )
        finding = findings_for(report, "COMP-DEFAULT-SET")[0]

        self.assertIn("existing rows are not rewritten", finding.message)

    def test_drop_default(self):
        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c DROP DEFAULT;",
            state=self.state,
        )
        self.assertTrue(findings_for(report, "COMP-DEFAULT-DROP"))

    def test_drop_table_contract(self):
        report = analyze("DROP TABLE public.t;", state=self.state)
        finding = findings_for(report, "COMP-OBJECT-DROP-TABLE")[0]

        self.assertEqual(
            finding.status, CompatibilityStatus.DECLARED_CONTRACT_CHANGED
        )


class SequentialStateTests(unittest.TestCase):

    def test_successive_alter_uses_prior_operation_state(self):
        state = state_of("CREATE TABLE public.t (c integer);")

        operations = OperationEngine().analyze([(
            "candidate.sql",
            ("ALTER TABLE public.t ALTER COLUMN c TYPE bigint;"
            "ALTER TABLE public.t ALTER COLUMN c TYPE integer;"),
        )], state=state)

        report = CompatibilityEngine().analyze(operations.operations,
                                               state=state)

        sequential = type_findings(report)
        self.assertEqual(len(sequential), 2)

        # First compares int4 -> int8, second int8 -> int4 (the intermediate
        # state), not int4 -> int4.
        self.assertEqual(
            sequential[0].type_compatibility.previous, "pg_catalog.int4"
        )
        self.assertEqual(
            sequential[0].type_compatibility.proposed, "pg_catalog.int8"
        )
        self.assertEqual(
            sequential[1].type_compatibility.previous, "pg_catalog.int8"
        )
        self.assertEqual(
            sequential[1].status,
            CompatibilityStatus.POTENTIALLY_INCOMPATIBLE,
        )

    def test_original_snapshot_unchanged(self):
        state = state_of("CREATE TABLE public.t (c integer);")

        analyze(
            "ALTER TABLE public.t ALTER COLUMN c TYPE bigint;"
            "ALTER TABLE public.t ALTER COLUMN c TYPE numeric(10,2);",
            state=state,
        )

        self.assertEqual(
            state.tables[0].column("c").type.label(), "pg_catalog.int4"
        )

    def test_later_operation_does_not_change_earlier_finding(self):
        state = state_of("CREATE TABLE public.t (c integer);")

        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c TYPE bigint;"
            "ALTER TABLE public.t ALTER COLUMN c TYPE uuid;",
            state=state,
        )

        first = type_findings(report)[0]
        self.assertEqual(
            first.type_compatibility.proposed, "pg_catalog.int8"
        )


class DependencyIntegrationTests(unittest.TestCase):

    def test_column_level_dependency_reported(self):
        history = """
            CREATE TABLE public.orders (id int, customer_id int);
            CREATE INDEX idx_c ON public.orders (customer_id);
        """
        state = state_of(history)
        graph = graph_of(history)

        report = analyze(
            "ALTER TABLE public.orders DROP COLUMN customer_id;",
            state=state, graph=graph,
        )

        direct = findings_for(report, "COMP-DEPENDENCY-DIRECT")
        self.assertTrue(direct)
        self.assertEqual(
            direct[0].dimension, CompatibilityDimension.DEPENDENT_OBJECTS
        )

    def test_table_level_dependency_is_not_column_incompatibility(self):
        history = """
            CREATE TABLE public.orders (id int, customer_id int);
            CREATE VIEW public.v AS SELECT id FROM public.orders;
        """
        state = state_of(history)
        graph = graph_of(history)

        report = analyze(
            "ALTER TABLE public.orders DROP COLUMN customer_id;",
            state=state, graph=graph,
        )

        table_level = findings_for(report, "COMP-DEPENDENCY-TABLE-LEVEL")
        self.assertTrue(table_level)
        self.assertEqual(
            table_level[0].status, CompatibilityStatus.UNKNOWN
        )


class VersionAndEvidenceTests(unittest.TestCase):

    def test_unknown_version_reported(self):
        state = state_of("CREATE TABLE public.t (c integer);")

        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c TYPE bigint;",
            state=state,
        )

        self.assertTrue(findings_for(report, "COMP-VERSION-UNKNOWN"))

    def test_known_version_omits_unknown_rule(self):
        state = state_of("CREATE TABLE public.t (c integer);")

        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c TYPE bigint;",
            state=state, postgres_version=150000,
        )

        self.assertFalse(findings_for(report, "COMP-VERSION-UNKNOWN"))

    def test_evidence_preserved(self):
        state = state_of("CREATE TABLE public.t (c integer);")

        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c TYPE bigint;",
            state=state,
        )

        finding = type_findings(report)[0]
        self.assertTrue(finding.evidence)
        self.assertEqual(finding.evidence[0].origin, "candidate")

    def test_no_live_state_claimed(self):
        state = state_of("CREATE TABLE public.t (c integer);")

        payload = analyze(
            "ALTER TABLE public.t ALTER COLUMN c TYPE bigint;",
            state=state,
        ).to_payload()

        self.assertFalse(payload["sql_executed"])
        self.assertFalse(payload["database_modified"])
        self.assertFalse(payload["live_database_verified"])
        self.assertFalse(payload["effective_schema_verified"])
        self.assertFalse(payload["same_schema_verified"])


class LimitAndDeterminismTests(unittest.TestCase):

    def test_operations_limit(self):
        state = state_of("CREATE TABLE public.t (c integer, d integer);")

        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c TYPE bigint;"
            "ALTER TABLE public.t ALTER COLUMN d TYPE bigint;",
            state=state,
            limits=CompatibilityLimits(max_operations=1),
        )

        self.assertFalse(report.coverage.complete)
        self.assertIn("operations_limit", report.coverage.reasons)
        self.assertFalse(report.coverage.complete and report.truncated)

    def test_findings_limit(self):
        state = state_of("CREATE TABLE public.t (c integer);")

        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c TYPE bigint;",
            state=state,
            limits=CompatibilityLimits(max_findings=1),
        )

        self.assertFalse(report.coverage.complete)
        self.assertIn("findings_limit", report.coverage.reasons)

    def test_determinism(self):
        state = state_of("CREATE TABLE public.t (c integer, v varchar(10));")

        sql = (
            "ALTER TABLE public.t ALTER COLUMN c TYPE bigint;"
            "ALTER TABLE public.t ALTER COLUMN v TYPE varchar(20);"
        )

        first = analyze(sql, state=state, postgres_version=150000)
        second = analyze(sql, state=state, postgres_version=150000)

        self.assertEqual(
            [(f.rule_id, f.status) for f in first.findings],
            [(f.rule_id, f.status) for f in second.findings],
        )
        self.assertEqual(first.coverage.reasons,
                         second.coverage.reasons)

    def test_catalog_well_formed(self):
        rules = registered_rules()

        self.assertGreaterEqual(len(rules), 15)

        identifiers = [rule.rule_id for rule in rules]
        self.assertEqual(len(identifiers), len(set(identifiers)))

        for rule in rules:
            self.assertTrue(rule.rule_id.startswith("COMP-"))
            self.assertIsInstance(rule.conditions, tuple)
            self.assertIsInstance(rule.limitations, tuple)
            self.assertTrue(rule.limitations)


class FourCoreIntegrationTests(unittest.TestCase):

    def test_full_pipeline(self):
        history = """
            CREATE TABLE public.orders (
                id integer,
                customer_id integer,
                amount numeric(12,2),
                label varchar(50)
            );
            CREATE INDEX idx_amount ON public.orders (amount);
            CREATE VIEW public.v AS SELECT id FROM public.orders;
        """
        state = state_of(history)
        graph = graph_of(history)

        candidate = (
            "ALTER TABLE public.orders "
            "ALTER COLUMN customer_id TYPE bigint;"
            "ALTER TABLE public.orders "
            "ALTER COLUMN label TYPE varchar(20);"
            "ALTER TABLE public.orders DROP COLUMN amount;"
        )

        operations = OperationEngine().analyze(
            [("candidate.sql", candidate)], state=state
        )
        impact = ImpactEngine().analyze(graph, operations.operations)
        report = CompatibilityEngine().analyze(
            operations.operations, state=state, impact=impact,
            postgres_version=150000,
        )

        rules = {finding.rule_id for finding in report.findings}

        self.assertIn("COMP-TYPE-WIDEN", rules)
        self.assertIn("COMP-TYPE-NARROW", rules)
        self.assertIn("COMP-COLUMN-DROP", rules)
        # The dropped column carried a real index: column-level dependency.
        self.assertIn("COMP-DEPENDENCY-DIRECT", rules)
        self.assertTrue(report.has_incompatibility())

    def test_no_severity_assigned(self):
        state = state_of("CREATE TABLE public.t (c integer);")

        report = analyze(
            "ALTER TABLE public.t ALTER COLUMN c TYPE bigint;",
            state=state,
        )

        for finding in report.findings:
            self.assertFalse(hasattr(finding, "severity"))


if __name__ == "__main__":
    unittest.main()
