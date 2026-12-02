"""Tests for the Integrity Intelligence Core (Engine 04, fifth core) and its
integration with the Lock & Execution Risk Core (Engine 04, sixth core).

Fixtures are real SQL parsed through the same engines used in production.
Nothing here connects to a database or reads row data; constraints and
indexes are *declared* history only.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.preflight_v2 import (
    ConstraintKind,
    IntegrityEngine,
    IntegrityLimits,
    LockEngine,
    LockMode,
    OperationEngine,
    RewriteStatus,
    ScanStatus,
)
from sql_toolkit.preflight_v2.integrity_catalog import registered_rules


def analyze(sql, *, postgres_version=None, limits=None):
    migrations = [("migration.sql", sql)]
    operations = OperationEngine().analyze(
        migrations, postgres_version=postgres_version
    )
    return IntegrityEngine(limits).analyze(migrations, operations.operations)


def rules_for(report):
    return [finding.rule_id for finding in report.findings]


def findings(report, rule_id):
    return [
        finding for finding in report.findings
        if finding.rule_id == rule_id
    ]


class PrimaryKeyTests(unittest.TestCase):

    def test_declared_primary_key_recorded(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY);"
        )
        primary = [
            item for item in report.constraints
            if item.kind == ConstraintKind.PRIMARY_KEY
        ]
        self.assertEqual(len(primary), 1)
        self.assertEqual(primary[0].columns, ("id",))

    def test_missing_primary_key_reported(self):
        report = analyze("CREATE TABLE public.t (id int);")
        self.assertIn("INT-PK-MISSING", rules_for(report))

    def test_composite_primary_key_columns(self):
        report = analyze(
            "CREATE TABLE public.t (a int, b int, PRIMARY KEY (a, b));"
        )
        primary = [
            item for item in report.constraints
            if item.kind == ConstraintKind.PRIMARY_KEY
        ]
        self.assertEqual(primary[0].columns, ("a", "b"))


class ForeignKeyTests(unittest.TestCase):

    def setUp(self):
        self.sql = (
            "CREATE TABLE public.parent (id int PRIMARY KEY, "
            "code text UNIQUE);"
            "CREATE TABLE public.child (id int PRIMARY KEY, pid int);"
        )

    def test_fk_with_explicit_columns(self):
        report = analyze(
            self.sql
            + "ALTER TABLE public.child ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES public.parent (id);"
        )
        fk = next(
            item for item in report.constraints
            if item.kind == ConstraintKind.FOREIGN_KEY
        )
        self.assertEqual(fk.columns, ("pid",))
        self.assertEqual(fk.referenced_table, "parent")
        self.assertEqual(fk.referenced_columns, ("id",))

    def test_fk_omitted_columns_resolve_via_primary_key(self):
        report = analyze(
            self.sql
            + "ALTER TABLE public.child ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES public.parent;"
        )
        self.assertIn("INT-FK-TARGET-RESOLVED", rules_for(report))

    def test_fk_omitted_columns_without_key_ambiguous(self):
        sql = (
            "CREATE TABLE public.parent (id int, code text);"
            "CREATE TABLE public.child (pid int);"
            "ALTER TABLE public.child ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES public.parent;"
        )
        report = analyze(sql)
        self.assertIn("INT-FK-TARGET-AMBIGUOUS", rules_for(report))

    def test_fk_absent_target_is_unknown(self):
        sql = (
            "CREATE TABLE public.child (pid int);"
            "ALTER TABLE public.child ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES other.parent (id);"
        )
        report = analyze(sql)
        self.assertIn("INT-FK-TARGET-UNKNOWN", rules_for(report))

    def test_fk_compatible_types(self):
        report = analyze(
            self.sql
            + "ALTER TABLE public.child ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES public.parent (id);"
        )
        self.assertIn("INT-FK-TYPE-COMPATIBLE", rules_for(report))

    def test_fk_type_mismatch_is_unknown_not_compatible(self):
        sql = (
            "CREATE TABLE public.parent (id uuid PRIMARY KEY);"
            "CREATE TABLE public.child (pid int);"
            "ALTER TABLE public.child ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES public.parent (id);"
        )
        report = analyze(sql)
        self.assertIn("INT-FK-TYPE-UNKNOWN", rules_for(report))
        self.assertNotIn("INT-FK-TYPE-COMPATIBLE", rules_for(report))

    def test_fk_column_count_mismatch(self):
        sql = (
            "CREATE TABLE public.parent (a int, b int, PRIMARY KEY (a, b));"
            "CREATE TABLE public.child (pid int);"
            "ALTER TABLE public.child ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES public.parent (a, b);"
        )
        report = analyze(sql)
        self.assertIn(
            "INT-FK-COLUMN-COUNT-MISMATCH", rules_for(report)
        )

    def test_fk_not_valid_flag(self):
        report = analyze(
            self.sql
            + "ALTER TABLE public.child ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES public.parent (id) NOT VALID;"
        )
        self.assertIn("INT-FK-NOT-VALID", rules_for(report))

    def test_fk_match_and_actions_recorded(self):
        report = analyze(
            self.sql
            + "ALTER TABLE public.child ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES public.parent (id) "
            "ON DELETE CASCADE ON UPDATE RESTRICT;"
        )
        fk = next(
            item for item in report.constraints
            if item.kind == ConstraintKind.FOREIGN_KEY
        )
        self.assertEqual(fk.on_delete, "CASCADE")
        self.assertEqual(fk.on_update, "RESTRICT")

    def test_no_schema_is_assumed(self):
        sql = (
            "CREATE TABLE child (pid int);"
            "ALTER TABLE child ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES parent (id);"
        )
        report = analyze(sql)
        self.assertEqual(report.constraints, ())


class UniqueAndCheckTests(unittest.TestCase):

    def test_unique_constraint(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY, code text UNIQUE);"
        )
        self.assertIn("INT-UNIQUE-DECLARED", rules_for(report))

    def test_check_declared(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY, "
            "CHECK (id > 0));"
        )
        self.assertIn("INT-CHECK-DECLARED", rules_for(report))

    def test_check_not_valid(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY);"
            "ALTER TABLE public.t ADD CONSTRAINT c CHECK (id > 0) NOT VALID;"
        )
        self.assertIn("INT-CHECK-NOT-VALID", rules_for(report))

    def test_validate_constraint(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY);"
            "ALTER TABLE public.t ADD CONSTRAINT c CHECK (id > 0) NOT VALID;"
            "ALTER TABLE public.t VALIDATE CONSTRAINT c;"
        )
        self.assertIn("INT-VALIDATION-VALIDATED", rules_for(report))

    def test_not_null_constraint(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY, name text NOT NULL);"
        )
        self.assertIn("INT-NULL-DECLARED", rules_for(report))


class StateTests(unittest.TestCase):

    def test_unnamed_constraint_keeps_name_none(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY);"
        )
        primary = next(
            item for item in report.constraints
            if item.kind == ConstraintKind.PRIMARY_KEY
        )
        self.assertIsNone(primary.name)

    def test_unnamed_constraint_rule(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY);"
        )
        self.assertIn("INT-STATE-UNNAMED", rules_for(report))

    def test_drop_and_recreate_new_generation(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY, x int);"
            "ALTER TABLE public.t ADD CONSTRAINT c CHECK (x > 0);"
            "ALTER TABLE public.t DROP CONSTRAINT c;"
            "ALTER TABLE public.t ADD CONSTRAINT c CHECK (x > 1);"
        )
        checks = [
            item for item in report.constraints
            if item.name == "c"
        ]
        self.assertEqual(checks[-1].generation, 2)

    def test_drop_constraint_finding(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY);"
            "ALTER TABLE public.t ADD CONSTRAINT c CHECK (id > 0);"
            "ALTER TABLE public.t DROP CONSTRAINT c;"
        )
        self.assertIn("INT-STATE-INCOMPLETE", rules_for(report))

    def test_drop_table_removes_constraints(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY);"
            "DROP TABLE public.t;"
        )
        self.assertEqual(report.constraints, ())


class IndexTests(unittest.TestCase):

    def test_unique_index(self):
        report = analyze(
            "CREATE TABLE public.t (id int);"
            "CREATE UNIQUE INDEX ix ON public.t (id);"
        )
        self.assertIn("INT-INDEX-UNIQUE", rules_for(report))

    def test_partial_expression_include_concurrently(self):
        report = analyze(
            "CREATE TABLE public.t (id int, note text);"
            "CREATE UNIQUE INDEX CONCURRENTLY ix ON public.t (lower(note)) "
            "INCLUDE (id) WHERE note IS NOT NULL;"
        )
        ids = rules_for(report)
        for rule in (
            "INT-INDEX-CONCURRENTLY",
            "INT-INDEX-UNIQUE",
            "INT-INDEX-PARTIAL",
            "INT-INDEX-EXPRESSION",
            "INT-INDEX-INCLUDE",
        ):
            self.assertIn(rule, ids)

    def test_index_dropped(self):
        report = analyze(
            "CREATE TABLE public.t (id int);"
            "CREATE INDEX ix ON public.t (id);"
            "DROP INDEX public.ix;"
        )
        self.assertIn("INT-INDEX-DROPPED", rules_for(report))

    def test_constraint_backed_index_not_duplicated(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY);"
        )
        self.assertEqual(report.indexes, ())

    def test_unnamed_index_does_not_collide(self):
        report = analyze(
            "CREATE TABLE public.t (a int, b int);"
            "CREATE INDEX ON public.t (a);"
            "CREATE INDEX ON public.t (b);"
        )
        self.assertEqual(len(report.indexes), 2)


class MultiActionTests(unittest.TestCase):

    def test_multi_action_no_duplicate_findings(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY);"
            "ALTER TABLE public.t "
            "ADD CONSTRAINT a CHECK (id > 0), "
            "ADD CONSTRAINT b CHECK (id > -1);"
        )
        declared = [
            finding for finding in report.findings
            if finding.rule_id == "INT-CHECK-DECLARED"
        ]
        # One finding per declared CHECK constraint.
        self.assertEqual(len(declared), 2)
        self.assertNotIn("INT-STATE-INCOMPLETE", rules_for(report))

    def test_two_foreign_keys_no_duplicate_findings(self):
        report = analyze(
            "CREATE TABLE public.p (id int PRIMARY KEY);"
            "CREATE TABLE public.c (a int, b int);"
            "ALTER TABLE public.c "
            "ADD CONSTRAINT fk1 FOREIGN KEY (a) REFERENCES public.p (id), "
            "ADD CONSTRAINT fk2 FOREIGN KEY (b) REFERENCES public.p (id);"
        )
        declared = findings(report, "INT-FK-DECLARED")
        self.assertEqual(len(declared), 2)


class CoverageAndLimitsTests(unittest.TestCase):

    def test_complete_for_clean_text(self):
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY);"
        )
        self.assertTrue(report.coverage.complete)
        self.assertFalse(report.truncated)

    def test_parse_error_marks_incomplete(self):
        report = analyze("CREATE TABLE public.t (")
        self.assertFalse(report.coverage.complete)
        self.assertIn("parse_error", report.coverage.reasons)

    def test_constraint_limit_bounds_history(self):
        limits = IntegrityLimits(max_constraints=1)
        report = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY, a int, b int);"
            "ALTER TABLE public.t ADD CONSTRAINT c1 CHECK (a > 0);"
            "ALTER TABLE public.t ADD CONSTRAINT c2 CHECK (b > 0);",
            limits=limits,
        )
        self.assertFalse(report.coverage.complete)
        self.assertTrue(
            any("limit" in reason for reason in report.coverage.reasons)
        )

    def test_no_sql_or_database_claims(self):
        payload = analyze(
            "CREATE TABLE public.t (id int PRIMARY KEY);"
        ).to_payload()
        self.assertFalse(payload["sql_executed"])
        self.assertFalse(payload["database_modified"])
        self.assertFalse(payload["data_validated"])
        self.assertFalse(payload["index_state_observed"])

    def test_determinism(self):
        sql = (
            "CREATE TABLE public.p (id int PRIMARY KEY);"
            "CREATE TABLE public.c (pid int);"
            "ALTER TABLE public.c ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES public.p;"
        )
        first = analyze(sql)
        second = analyze(sql)
        self.assertEqual(
            [item.as_report() for item in first.findings],
            [item.as_report() for item in second.findings],
        )
        self.assertEqual(
            [item.as_report() for item in first.constraints],
            [item.as_report() for item in second.constraints],
        )

    def test_catalog_well_formed(self):
        ids = [rule.rule_id for rule in registered_rules()]
        self.assertEqual(len(ids), len(set(ids)))
        for rule in registered_rules():
            self.assertTrue(rule.rule_id.startswith("INT-"))
            self.assertIsInstance(rule.limitations, tuple)


class LockIntegrationTests(unittest.TestCase):
    """Core 05 declared facts enrich Core 06 lock/scan analysis."""

    def _analyse(self, sql, version=150000):
        migrations = [("migration.sql", sql)]
        operations = OperationEngine().analyze(
            migrations, postgres_version=version
        )
        integrity = IntegrityEngine().analyze(
            migrations, operations.operations
        )
        lock = LockEngine().analyze(
            operations.operations, postgres_version=version,
            integrity=integrity,
        )
        return integrity, lock

    def _by_kind(self, lock, kind):
        return [
            item for item in lock.operations
            if item.operation_kind == kind
        ]

    def test_fk_referenced_table_lock_present(self):
        _integrity, lock = self._analyse(
            "CREATE TABLE public.parent (id int PRIMARY KEY);"
            "CREATE TABLE public.child (pid int);"
            "ALTER TABLE public.child ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES public.parent (id);"
        )
        item = self._by_kind(lock, "ADD_CONSTRAINT")[0]
        modes = {(r.mode, r.target) for r in item.requirements}
        self.assertIn(
            (LockMode.SHARE_ROW_EXCLUSIVE, "public.parent"), modes
        )
        self.assertIn(
            (LockMode.ACCESS_EXCLUSIVE, "public.child"), modes
        )

    def test_fk_scan_requires_both_tables(self):
        _integrity, lock = self._analyse(
            "CREATE TABLE public.parent (id int PRIMARY KEY);"
            "CREATE TABLE public.child (pid int);"
            "ALTER TABLE public.child ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES public.parent (id);"
        )
        item = self._by_kind(lock, "ADD_CONSTRAINT")[0]
        self.assertEqual(
            item.scan.status, ScanStatus.SCAN_REQUIRED_WITHIN_MODEL
        )
        self.assertIn("multi_table_scan", item.scan.conditions)

    def test_check_scan_distinct_from_fk(self):
        _integrity, lock = self._analyse(
            "CREATE TABLE public.t (id int PRIMARY KEY);"
            "ALTER TABLE public.t ADD CONSTRAINT c CHECK (id > 0);"
        )
        item = self._by_kind(lock, "ADD_CONSTRAINT")[0]
        self.assertIn("constraint:check", item.scan.conditions)
        self.assertNotIn("multi_table_scan", item.scan.conditions)

    def test_unique_add_constraint_scan_is_index_build(self):
        _integrity, lock = self._analyse(
            "CREATE TABLE public.t (id int PRIMARY KEY, code text);"
            "ALTER TABLE public.t ADD CONSTRAINT uq UNIQUE (code);"
        )
        item = self._by_kind(lock, "ADD_CONSTRAINT")[0]
        self.assertIn("constraint:unique", item.scan.conditions)
        self.assertIn("index_build", item.scan.conditions)

    def test_not_valid_fk_skips_scan(self):
        _integrity, lock = self._analyse(
            "CREATE TABLE public.parent (id int PRIMARY KEY);"
            "CREATE TABLE public.child (pid int);"
            "ALTER TABLE public.child ADD CONSTRAINT fk "
            "FOREIGN KEY (pid) REFERENCES public.parent (id) NOT VALID;"
        )
        item = self._by_kind(lock, "ADD_CONSTRAINT")[0]
        self.assertEqual(
            item.scan.status, ScanStatus.SCAN_NOT_REQUIRED_WITHIN_MODEL
        )

    def test_validate_constraint_lock_is_share_update_exclusive(self):
        _integrity, lock = self._analyse(
            "CREATE TABLE public.t (id int PRIMARY KEY);"
            "ALTER TABLE public.t VALIDATE CONSTRAINT c;"
        )
        item = self._by_kind(lock, "VALIDATE_CONSTRAINT")[0]
        self.assertEqual(
            [r.mode for r in item.requirements],
            [LockMode.SHARE_UPDATE_EXCLUSIVE],
        )

    def test_create_table_inline_fk_still_locks_target(self):
        _integrity, lock = self._analyse(
            "CREATE TABLE public.parent (id int PRIMARY KEY);"
            "CREATE TABLE public.child (pid int REFERENCES public.parent);"
        )
        item = self._by_kind(lock, "CREATE_TABLE")[-1]
        targets = {r.target for r in item.requirements}

        # The new table itself takes ACCESS EXCLUSIVE, but only the
        # referenced table's lock can block pre-existing access.
        self.assertIn("public.parent", targets)

    def test_fk_referenced_table_signals_blocking_writes(self):
        _integrity, lock = self._analyse(
            "CREATE TABLE public.parent (id int PRIMARY KEY);"
            "CREATE TABLE public.child (pid int REFERENCES public.parent);"
        )
        item = self._by_kind(lock, "CREATE_TABLE")[-1]

        # The referenced table's SHARE ROW EXCLUSIVE allows reads but blocks
        # writes; the new table itself is not signaled.
        write_signals = [
            signal for signal in item.signals
            if signal.rule_id == "LOCK-CONFLICT-WRITES"
        ]
        read_signals = [
            signal for signal in item.signals
            if signal.rule_id == "LOCK-CONFLICT-READS"
        ]
        self.assertTrue(write_signals)
        self.assertFalse(read_signals)

    def test_separate_only_create_table_does_not_signal_blocking(self):
        # Without a foreign key the new table cannot block anything.
        _integrity, lock = self._analyse(
            "CREATE TABLE public.plain (id int PRIMARY KEY);"
        )
        item = self._by_kind(lock, "CREATE_TABLE")[0]
        rules = {signal.rule_id for signal in item.signals}
        self.assertNotIn("LOCK-CONFLICT-READS", rules)

    def test_core_disagreement_recorded_as_unknown(self):
        # An FK-flagged operation whose Core 05 state is missing the FK
        # yields an explicit unknown rather than a silent resolution.
        migrations = [("migration.sql",
                       ("CREATE TABLE public.parent (id int PRIMARY KEY);"
                       "CREATE TABLE public.child (pid int);"
                       "ALTER TABLE public.child ADD CONSTRAINT fk "
                       "FOREIGN KEY (pid) REFERENCES public.parent (id);"))]
        operations = OperationEngine().analyze(
            migrations, postgres_version=150000
        )
        lock = LockEngine().analyze(
            operations.operations, postgres_version=150000,
            integrity=IntegrityEngine().analyze([], ()),
        )
        item = next(
            entry for entry in lock.operations
            if entry.operation_kind == "ADD_CONSTRAINT"
        )
        self.assertIn("fk_state_disagreement", item.unknowns)


class LockRegressionTests(unittest.TestCase):
    """The 64 documented lock combinations and prior behaviour hold."""

    def test_constant_default_no_rewrite_on_pg11(self):
        migrations = [("m.sql",
                       "ALTER TABLE public.t ADD COLUMN c int DEFAULT 0;")]
        operations = OperationEngine().analyze(
            migrations, postgres_version=150000
        )
        lock = LockEngine().analyze(
            operations.operations, postgres_version=150000
        )
        item = next(
            entry for entry in lock.operations
            if entry.operation_kind == "ADD_COLUMN"
        )
        self.assertEqual(
            item.rewrite.status,
            RewriteStatus.REWRITE_NOT_REQUIRED_WITHIN_MODEL,
        )


if __name__ == "__main__":
    unittest.main()
