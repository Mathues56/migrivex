"""Tests for the Operation Intelligence Core (Engine 04, second core).

Each test verifies a real guarantee: recognition of a family, non-exclusive
characteristics, declared transaction context, version gating, enrichment
from Core 01 state without invention, resource limits and determinism. All
expectations are written from the SQL text, never copied from the code.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.preflight_v2 import (
    MigrationLimits,
    MigrationStateOrchestrator,
    OperationCategory,
    OperationEngine,
    OperationKind,
    TransactionContext,
    operation_rules,
)
from sql_toolkit.preflight_v2.operation_catalog import (
    registered_kinds,
    version_notes_for,
)
from sql_toolkit.preflight_v2.operation_engine import (
    annotation_for_type_change,
)


def analyze(sql, **kwargs):
    engine = OperationEngine()
    return engine.analyze([("1.sql", sql)], **kwargs)


def kinds(report):
    return [op.kind for op in report.operations]


def only(report):
    assert len(report.operations) == 1, report.operations
    return report.operations[0]


class StructuralFamilyTests(unittest.TestCase):

    def test_create_schema_and_table(self):
        report = analyze(
            "CREATE SCHEMA app; CREATE TABLE app.t (id int);"
        )

        self.assertEqual(
            kinds(report),
            [OperationKind.CREATE_SCHEMA, OperationKind.CREATE_TABLE],
        )
        self.assertTrue(report.complete)

    def test_alter_column_type_has_multiple_characteristics(self):
        op = only(analyze(
            "ALTER TABLE app.t ALTER COLUMN c TYPE uuid;"
        ))

        self.assertEqual(op.kind, OperationKind.ALTER_COLUMN_TYPE)
        self.assertTrue(op.has(OperationCategory.STRUCTURAL))
        # Conversion and rewrite are explicitly unverified.
        self.assertIn("conversion_not_verified", op.unknowns)
        self.assertIn("table_rewrite_not_verified", op.unknowns)

    def test_drop_column_is_structural_and_destructive(self):
        op = only(analyze("ALTER TABLE app.t DROP COLUMN c;"))

        self.assertEqual(op.kind, OperationKind.DROP_COLUMN)
        self.assertTrue(op.has(OperationCategory.STRUCTURAL))
        self.assertTrue(op.has(OperationCategory.DESTRUCTIVE))

    def test_drop_table_destructive(self):
        op = only(analyze("DROP TABLE app.t;"))

        self.assertEqual(op.kind, OperationKind.DROP_TABLE)
        self.assertTrue(op.has(OperationCategory.DESTRUCTIVE))
        self.assertIn("potential_data_loss", op.potential_effects)

    def test_rename_column(self):
        op = only(analyze(
            "ALTER TABLE app.t RENAME COLUMN a TO b;"
        ))

        self.assertEqual(op.kind, OperationKind.RENAME_COLUMN)

    def test_set_and_drop_default(self):
        report = analyze(
            "ALTER TABLE app.t ALTER COLUMN c SET DEFAULT 1;"
            "ALTER TABLE app.t ALTER COLUMN c DROP DEFAULT;"
        )

        self.assertEqual(
            kinds(report),
            [OperationKind.SET_DEFAULT, OperationKind.DROP_DEFAULT],
        )

    def test_not_null_changes(self):
        report = analyze(
            "ALTER TABLE app.t ALTER COLUMN c SET NOT NULL;"
            "ALTER TABLE app.t ALTER COLUMN c DROP NOT NULL;"
        )

        self.assertEqual(
            kinds(report),
            [OperationKind.SET_NOT_NULL, OperationKind.DROP_NOT_NULL],
        )


class DataManipulationTests(unittest.TestCase):

    def test_update_without_where(self):
        op = only(analyze("UPDATE app.t SET c = 1;"))

        self.assertIn("affects_all_rows_declared", op.potential_effects)
        self.assertIn(
            "potential_data_loss", op.potential_effects
        )

    def test_update_with_where(self):
        op = only(analyze("UPDATE app.t SET c = 1 WHERE id = 2;"))

        self.assertIn("conditional_on_expression", op.potential_effects)
        self.assertNotIn(
            "affects_all_rows_declared", op.potential_effects
        )
        self.assertIn("predicate_not_evaluated", op.unknowns)

    def test_delete_without_where(self):
        op = only(analyze("DELETE FROM app.t;"))

        self.assertIn("affects_all_rows_declared", op.potential_effects)

    def test_delete_with_where(self):
        op = only(analyze("DELETE FROM app.t WHERE id = 1;"))

        self.assertIn("conditional_on_expression", op.potential_effects)

    def test_row_count_never_assumed(self):
        for sql in (
            "UPDATE app.t SET c = 1;",
            "DELETE FROM app.t;",
            "DELETE FROM app.t WHERE id = 1;",
        ):
            with self.subTest(sql=sql):
                op = only(analyze(sql))
                self.assertIn("row_count_unknown", op.unknowns)

    def test_truncate(self):
        op = only(analyze("TRUNCATE TABLE app.t;"))

        self.assertEqual(op.kind, OperationKind.TRUNCATE)
        self.assertTrue(op.has(OperationCategory.DESTRUCTIVE))

    def test_insert(self):
        op = only(analyze("INSERT INTO app.t (id) VALUES (1);"))

        self.assertEqual(op.kind, OperationKind.INSERT)
        self.assertTrue(
            op.has(OperationCategory.DATA_MANIPULATION)
        )


class ConstraintIndexTests(unittest.TestCase):

    def test_add_constraint_not_valid(self):
        op = only(analyze(
            "ALTER TABLE app.t ADD CONSTRAINT c CHECK (id > 0) NOT VALID;"
        ))

        self.assertEqual(op.kind, OperationKind.ADD_CONSTRAINT)
        self.assertTrue(op.has(OperationCategory.CONSTRAINT))
        self.assertIn("not_valid_deferred_validation", op.unknowns)

    def test_validate_constraint(self):
        op = only(analyze(
            "ALTER TABLE app.t VALIDATE CONSTRAINT c;"
        ))

        self.assertEqual(op.kind, OperationKind.VALIDATE_CONSTRAINT)

    def test_drop_constraint(self):
        op = only(analyze(
            "ALTER TABLE app.t DROP CONSTRAINT c;"
        ))

        self.assertEqual(op.kind, OperationKind.DROP_CONSTRAINT)

    def test_create_index_concurrently_flagged(self):
        op = only(analyze(
            "CREATE INDEX CONCURRENTLY i ON app.t (id);"
        ))

        self.assertEqual(op.kind, OperationKind.CREATE_INDEX)
        self.assertTrue(op.has(OperationCategory.INDEX))
        self.assertIn(
            "concurrent_requires_outside_transaction", op.unknowns,
        )

    def test_drop_index_concurrently(self):
        op = only(analyze("DROP INDEX CONCURRENTLY i;"))

        self.assertEqual(op.kind, OperationKind.DROP_INDEX)
        self.assertTrue(op.has(OperationCategory.INDEX))
        self.assertIn(
            "concurrent_requires_outside_transaction", op.unknowns,
        )

    def test_reindex(self):
        op = only(analyze("REINDEX TABLE app.t;"))

        self.assertEqual(op.kind, OperationKind.REINDEX)
        self.assertTrue(op.has(OperationCategory.MAINTENANCE))


class SecurityAndMaintenanceTests(unittest.TestCase):

    def test_grant_and_revoke(self):
        report = analyze(
            "GRANT SELECT ON app.t TO reader;"
            "REVOKE SELECT ON app.t FROM reader;"
        )

        self.assertEqual(
            kinds(report), [OperationKind.GRANT, OperationKind.REVOKE]
        )
        for op in report.operations:
            self.assertTrue(op.has(OperationCategory.SECURITY))

    def test_policy_lifecycle(self):
        report = analyze(
            "CREATE POLICY p ON app.t USING (true);"
            "ALTER POLICY p ON app.t USING (false);"
            "DROP POLICY p ON app.t;"
        )

        self.assertEqual(kinds(report), [
            OperationKind.CREATE_POLICY,
            OperationKind.ALTER_POLICY,
            OperationKind.DROP_POLICY,
        ])

    def test_rls_toggles(self):
        report = analyze(
            "ALTER TABLE app.t ENABLE ROW LEVEL SECURITY;"
            "ALTER TABLE app.t DISABLE ROW LEVEL SECURITY;"
            "ALTER TABLE app.t FORCE ROW LEVEL SECURITY;"
            "ALTER TABLE app.t NO FORCE ROW LEVEL SECURITY;"
        )

        self.assertEqual(kinds(report), [
            OperationKind.ENABLE_RLS,
            OperationKind.DISABLE_RLS,
            OperationKind.FORCE_RLS,
            OperationKind.NO_FORCE_RLS,
        ])

    def test_vacuum_and_analyze(self):
        report = analyze(
            "VACUUM app.t; ANALYZE app.t;"
        )

        self.assertEqual(
            kinds(report), [OperationKind.VACUUM, OperationKind.ANALYZE]
        )

    def test_refresh_materialized_view(self):
        op = only(analyze(
            "REFRESH MATERIALIZED VIEW app.mv;"
        ))

        self.assertEqual(
            op.kind, OperationKind.REFRESH_MATERIALIZED_VIEW
        )


class TransactionContextTests(unittest.TestCase):

    def test_unknown_without_begin(self):
        op = only(analyze("CREATE TABLE app.t (id int);"))

        self.assertEqual(
            op.transaction, TransactionContext.UNKNOWN
        )

    def test_inside_declared_block(self):
        report = analyze(
            "BEGIN; CREATE TABLE app.t (id int); COMMIT;"
        )

        create = next(
            op for op in report.operations
            if op.kind == OperationKind.CREATE_TABLE
        )

        self.assertEqual(
            create.transaction, TransactionContext.INSIDE_BLOCK
        )

    def test_begin_itself_is_outside_block(self):
        report = analyze("BEGIN;")

        self.assertEqual(
            only(report).transaction, TransactionContext.OUTSIDE_BLOCK
        )

    def test_transaction_kind_classified(self):
        report = analyze("SAVEPOINT sp;")

        op = only(report)

        self.assertEqual(
            op.kind, OperationKind.TRANSACTION_CONTROL
        )
        self.assertTrue(op.has(OperationCategory.TRANSACTION))

    def test_concurrent_inside_block_flagged(self):
        report = analyze(
            "BEGIN; CREATE INDEX CONCURRENTLY i ON app.t (id); COMMIT;"
        )

        index = next(
            op for op in report.operations
            if op.kind == OperationKind.CREATE_INDEX
        )

        self.assertEqual(
            index.transaction, TransactionContext.INSIDE_BLOCK
        )
        self.assertIn(
            "concurrent_requires_outside_transaction", index.unknowns
        )


class PostgresVersionTests(unittest.TestCase):

    def test_version_gated_note_applied_when_known(self):
        op = only(analyze(
            "ALTER TABLE app.t ADD COLUMN c int DEFAULT 0;",
            postgres_version=160000,
        ))

        self.assertTrue(any(
            "PG11+" in effect for effect in op.potential_effects
        ))

    def test_version_gated_note_withheld_when_unknown(self):
        op = only(analyze(
            "ALTER TABLE app.t ADD COLUMN c int DEFAULT 0;"
        ))

        self.assertFalse(any(
            "PG11+" in effect for effect in op.potential_effects
        ))

    def test_version_notes_are_documented(self):
        notes = version_notes_for(OperationKind.REINDEX, 120000)

        self.assertTrue(any("PG12" in note for note in notes))
        # Unknown version keeps only unconditional notes.
        unknown = version_notes_for(OperationKind.REINDEX, None)
        self.assertFalse(any("PG12" in note for note in unknown))

    def test_invalid_version_rejected(self):
        with self.assertRaises(ValueError):
            analyze("SELECT 1;", postgres_version=42)


class StateIntegrationTests(unittest.TestCase):

    def setUp(self):
        self.state = MigrationStateOrchestrator().reconstruct([
            (
                "0001.sql",
                ("CREATE SCHEMA app;"
                "CREATE TABLE app.orders (id integer, customer_id integer);"),
            )
        ]).historical_state

    def test_prior_type_attached_when_known(self):
        report = OperationEngine().analyze(
            [("0002.sql",
              ("ALTER TABLE app.orders "
              "ALTER COLUMN customer_id TYPE uuid;"))],
            state=self.state,
        )

        op = only(report)

        self.assertIn(
            "previous_declared_type:pg_catalog.int4",
            op.declared_changes,
        )

        annotation = annotation_for_type_change(op, self.state)

        self.assertTrue(annotation["prior_state_known"])
        self.assertEqual(
            annotation["previous_declared_type"], "pg_catalog.int4"
        )
        self.assertEqual(
            annotation["conversion_compatibility"], "not_verified"
        )
        self.assertEqual(
            annotation["effective_database_state"], "not_verified"
        )

    def test_unknown_prior_state_is_explicit(self):
        report = OperationEngine().analyze(
            [("0002.sql",
              "ALTER TABLE app.ghost ALTER COLUMN x TYPE uuid;")],
            state=self.state,
        )

        op = only(report)

        self.assertIn("previous_state_object_unknown", op.unknowns)

        annotation = annotation_for_type_change(op, self.state)

        self.assertFalse(annotation["prior_state_known"])
        self.assertIsNone(annotation["previous_declared_type"])

    def test_recognition_independent_of_structural_support(self):
        # An operation the state core cannot fold is still recognized here.
        report = analyze(
            "CREATE INDEX i ON app.t (id);"
        )

        op = only(report)

        self.assertEqual(op.kind, OperationKind.CREATE_INDEX)


class RobustnessTests(unittest.TestCase):

    def test_invalid_sql_reports_parse_error(self):
        report = analyze("CREATE TABLE app.broken (id int")

        self.assertTrue(report.parse_failed)
        self.assertIn("parse_error", report.reasons)
        self.assertFalse(report.complete)

    def test_utf8_bom_accepted(self):
        report = analyze(
            "﻿CREATE SCHEMA app;"
        )

        self.assertEqual(kinds(report), [OperationKind.CREATE_SCHEMA])
        self.assertTrue(report.complete)

    def test_quoted_and_unqualified_targets_preserved(self):
        report = analyze(
            'CREATE TABLE "App"."Users" ("ID" int);'
        )

        op = only(report)

        self.assertEqual(op.target, "App.Users")

        report2 = analyze("CREATE TABLE users (id int);")
        op2 = only(report2)

        self.assertEqual(op2.target, "users")
        self.assertIn("target_schema_not_stated", op2.unknowns)

    def test_unrecognized_statement(self):
        # A SELECT is not a migration operation; it is explicitly unknown.
        report = analyze("SELECT 1;")

        op = only(report)

        self.assertEqual(op.kind, OperationKind.UNRECOGNIZED)
        self.assertTrue(op.has(OperationCategory.UNKNOWN))

    def test_multi_action_alter_yields_records_and_marks_unknown(self):
        report = analyze(
            "ALTER TABLE app.t ADD COLUMN a int, ADD COLUMN b int;"
        )

        self.assertEqual(
            kinds(report),
            [OperationKind.ADD_COLUMN, OperationKind.ADD_COLUMN],
        )
        for op in report.operations:
            self.assertIn("multi_action_alter", op.unknowns)

    def test_multiple_drop_targets_flagged(self):
        report = analyze("DROP TABLE app.a, app.b;")

        self.assertEqual(len(report.operations), 2)
        for op in report.operations:
            self.assertIn("multiple_targets", op.unknowns)


class ResourceLimitTests(unittest.TestCase):

    def test_operations_limit(self):
        engine = OperationEngine(MigrationLimits(max_operations=1))
        report = engine.analyze([
            ("1.sql",
             "CREATE SCHEMA app; CREATE TABLE app.t (id int);")
        ])

        self.assertEqual(len(report.operations), 1)
        self.assertFalse(report.complete)
        self.assertIn("operations_limit", report.reasons)

    def test_work_limit(self):
        engine = OperationEngine(MigrationLimits(max_work=1))
        report = engine.analyze([
            ("1.sql",
             "CREATE SCHEMA app; CREATE TABLE app.t (id int);")
        ])

        self.assertFalse(report.complete)
        self.assertIn("work_limit", report.reasons)

    def test_evidence_limit(self):
        engine = OperationEngine(MigrationLimits(max_evidence=1))
        report = engine.analyze([
            ("1.sql", "CREATE SCHEMA app; CREATE TABLE app.t (id int);")
        ])

        self.assertFalse(report.complete)
        self.assertIn("evidence_limit", report.reasons)


class RulesAndDeterminismTests(unittest.TestCase):

    def test_rules_carry_no_severity(self):
        op = only(analyze("DELETE FROM app.t;"))
        signals = operation_rules.evaluate(op)

        names = {signal.rule for signal in signals}

        self.assertIn("delete_without_where", names)
        self.assertIn("effect_depends_on_unknowns", names)

        for signal in signals:
            self.assertFalse(hasattr(signal, "severity"))

    def test_declared_removal_only_for_object_removal(self):
        dropped = only(analyze("DROP TABLE app.t;"))
        names = {s.rule for s in operation_rules.evaluate(dropped)}
        self.assertIn("declared_removal", names)

        # A DELETE removes rows, not the object; it must not claim object
        # removal.
        deleted = only(analyze("DELETE FROM app.t;"))
        names = {s.rule for s in operation_rules.evaluate(deleted)}
        self.assertNotIn("declared_removal", names)

    def test_transaction_incompatible_rule(self):
        op = only(analyze("VACUUM app.t;"))
        signals = operation_rules.evaluate(op)

        self.assertIn(
            "transaction_incompatible",
            {signal.rule for signal in signals},
        )

    def test_determinism(self):
        sql = (
            "CREATE SCHEMA app;"
            "CREATE TABLE app.t (id int);"
            "DELETE FROM app.t;"
            "CREATE INDEX i ON app.t (id);"
        )

        first = analyze(sql)
        second = analyze(sql)

        self.assertEqual(kinds(first), kinds(second))
        self.assertEqual(
            [op.unknowns for op in first.operations],
            [op.unknowns for op in second.operations],
        )
        self.assertEqual(first.reasons, second.reasons)

    def test_payload_never_claims_live_state(self):
        payload = analyze("CREATE TABLE app.t (id int);").to_payload()

        self.assertFalse(payload["sql_executed"])
        self.assertFalse(payload["database_modified"])
        self.assertFalse(payload["live_database_verified"])
        self.assertFalse(payload["effective_schema_verified"])
        self.assertEqual(payload["scope"], "historical_migrations")

    def test_catalog_is_populated(self):
        self.assertGreater(len(registered_kinds()), 20)

    def test_previous_engines_untouched(self):
        # Importing the new core must not disturb the Security V2 or graph
        # engines; a smoke check keeps the regression visible.
        from sql_toolkit import dependency_graph_v2  # noqa: F401
        from sql_toolkit.security_v2 import model as security_model

        self.assertEqual(
            security_model.KnowledgeState.KNOWN, "known"
        )


if __name__ == "__main__":
    unittest.main()
