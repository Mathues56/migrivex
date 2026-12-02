"""Tests for the Lock & Execution Risk Core (Engine 04, sixth core).

Fixtures are real SQL parsed through the previous engines. Expected lock
modes come from the PostgreSQL "Table-Level Locks" documentation, not from
the code under test.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.preflight_v2 import (
    LockEngine,
    LockLimits,
    LockMode,
    LockScope,
    LockV2Error,
    OperationEngine,
    RewriteStatus,
    ScanStatus,
)
from sql_toolkit.preflight_v2.execution_risk import parse_timeout
from sql_toolkit.preflight_v2.lock_catalog import registered_rules
from sql_toolkit.preflight_v2.lock_matrix import (
    MATRIX,
    ORDERED_MODES,
    blocks_reads,
    blocks_writes,
    compatible_modes,
    conflicting_modes,
    conflicts,
    scope_of,
)


def engine_analyze(sql, *, postgres_version=None, limits=None):
    operations = OperationEngine().analyze(
        [("candidate.sql", sql)], postgres_version=postgres_version
    )
    return LockEngine(limits).analyze(
        operations.operations, postgres_version=postgres_version
    )


def by_kind(report, operation_kind):
    matches = [
        item for item in report.operations
        if item.operation_kind == operation_kind
    ]
    assert matches, (operation_kind, [i.operation_kind
                                      for i in report.operations])
    return matches


class LockMatrixTests(unittest.TestCase):

    def test_eight_modes_and_64_pairs(self):
        self.assertEqual(len(ORDERED_MODES), 8)
        self.assertEqual(len(MATRIX), 64)

    def test_matrix_is_symmetric(self):
        for held in ORDERED_MODES:
            for requested in ORDERED_MODES:
                with self.subTest(held=held, requested=requested):
                    self.assertEqual(
                        conflicts(held, requested),
                        conflicts(requested, held),
                    )

    def test_self_conflict_matches_documentation(self):
        expected = {
            LockMode.ACCESS_SHARE: False,
            LockMode.ROW_SHARE: False,
            LockMode.ROW_EXCLUSIVE: False,
            LockMode.SHARE_UPDATE_EXCLUSIVE: True,
            LockMode.SHARE: False,
            LockMode.SHARE_ROW_EXCLUSIVE: True,
            LockMode.EXCLUSIVE: True,
            LockMode.ACCESS_EXCLUSIVE: True,
        }
        for mode, value in expected.items():
            with self.subTest(mode=mode):
                self.assertEqual(conflicts(mode, mode), value)

    def test_conflict_counts_match_official_table(self):
        # Per-mode conflict counts from the PostgreSQL conflict table.
        expected = {
            LockMode.ACCESS_SHARE: 1,
            LockMode.ROW_SHARE: 3,
            LockMode.ROW_EXCLUSIVE: 5,
            LockMode.SHARE_UPDATE_EXCLUSIVE: 6,
            LockMode.SHARE: 5,
            LockMode.SHARE_ROW_EXCLUSIVE: 7,
            LockMode.EXCLUSIVE: 7,
            LockMode.ACCESS_EXCLUSIVE: 8,
        }
        for mode, count in expected.items():
            with self.subTest(mode=mode):
                self.assertEqual(len(conflicting_modes(mode)), count)

    def test_read_blocking(self):
        self.assertFalse(blocks_reads(LockMode.ACCESS_SHARE))
        self.assertTrue(blocks_reads(LockMode.ACCESS_EXCLUSIVE))

    def test_write_blocking(self):
        self.assertFalse(blocks_writes(LockMode.ROW_EXCLUSIVE))
        self.assertTrue(blocks_writes(LockMode.SHARE))

    def test_compatibility_complement(self):
        for mode in ORDERED_MODES:
            self.assertEqual(
                set(conflicting_modes(mode))
                | set(compatible_modes(mode)),
                set(ORDERED_MODES),
            )

    def test_row_and_advisory_are_not_table_modes(self):
        self.assertEqual(scope_of(LockMode.ROW_LEVEL), LockScope.ROW)
        self.assertEqual(scope_of(LockMode.ADVISORY), LockScope.ADVISORY)
        with self.assertRaises(LockV2Error):
            conflicts(LockMode.ROW_LEVEL, LockMode.ACCESS_SHARE)


class OperationLockTests(unittest.TestCase):

    def sample(self):
        return engine_analyze("""
            CREATE TABLE public.t (id int, c int);
            DROP TABLE public.t;
            TRUNCATE TABLE public.t;
            UPDATE public.t SET c = 1;
            CREATE INDEX i ON public.t (id);
            CREATE INDEX CONCURRENTLY ci ON public.t (id);
            DROP INDEX i;
            VACUUM public.t;
            VACUUM FULL public.t;
            ANALYZE public.t;
            REFRESH MATERIALIZED VIEW public.mv;
            REFRESH MATERIALIZED VIEW CONCURRENTLY public.mv;
        """, postgres_version=150000)

    def test_drop_table_access_exclusive(self):
        report = self.sample()
        item = by_kind(report, "DROP_TABLE")[0]
        self.assertIn(LockMode.ACCESS_EXCLUSIVE, item.modes())

    def test_truncate_access_exclusive(self):
        report = self.sample()
        item = by_kind(report, "TRUNCATE")[0]
        self.assertIn(LockMode.ACCESS_EXCLUSIVE, item.modes())

    def test_update_row_exclusive_with_row_lock(self):
        report = self.sample()
        item = by_kind(report, "UPDATE")[0]
        self.assertIn(LockMode.ROW_EXCLUSIVE, item.modes())
        self.assertTrue(any(
            requirement.scope == LockScope.ROW
            for requirement in item.requirements
        ))

    def test_create_index_share(self):
        report = self.sample()
        modes = [item.modes() for item in by_kind(report, "CREATE_INDEX")]
        self.assertIn((LockMode.SHARE,), modes)

    def test_create_index_concurrently_share_update_exclusive(self):
        report = self.sample()
        modes = [item.modes() for item in by_kind(report, "CREATE_INDEX")]
        self.assertIn((LockMode.SHARE_UPDATE_EXCLUSIVE,), modes)

    def test_vacuum_modes(self):
        report = self.sample()
        vacuums = by_kind(report, "VACUUM")
        modes = [item.modes() for item in vacuums]
        self.assertIn((LockMode.SHARE_UPDATE_EXCLUSIVE,), modes)
        self.assertIn((LockMode.ACCESS_EXCLUSIVE,), modes)

    def test_refresh_materialized_view_modes(self):
        report = self.sample()
        items = by_kind(report, "REFRESH_MATERIALIZED_VIEW")
        modes = [item.modes() for item in items]
        self.assertIn((LockMode.EXCLUSIVE,), modes)
        self.assertIn((LockMode.SHARE_UPDATE_EXCLUSIVE,), modes)

    def test_create_table_does_not_signal_blocking(self):
        report = self.sample()
        item = by_kind(report, "CREATE_TABLE")[0]
        rules = {signal.rule_id for signal in item.signals}
        self.assertNotIn("LOCK-CONFLICT-READS", rules)


class ForeignKeyTests(unittest.TestCase):

    def test_fk_has_two_objects(self):
        report = engine_analyze(
            "ALTER TABLE public.a ADD CONSTRAINT fk "
            "FOREIGN KEY (b_id) REFERENCES public.b(id);",
            postgres_version=150000,
        )
        item = by_kind(report, "ADD_CONSTRAINT")[0]
        targets = {requirement.target for requirement in item.requirements}
        self.assertIn("public.a", targets)
        self.assertIn("public.b", targets)

    def test_not_valid_skips_scan(self):
        report = engine_analyze(
            "ALTER TABLE public.a ADD CONSTRAINT c CHECK (id > 0) NOT VALID;",
            postgres_version=150000,
        )
        item = by_kind(report, "ADD_CONSTRAINT")[0]
        self.assertEqual(
            item.scan.status, ScanStatus.SCAN_NOT_REQUIRED_WITHIN_MODEL
        )

    def test_validate_constraint_scans(self):
        report = engine_analyze(
            "ALTER TABLE public.a VALIDATE CONSTRAINT c;",
            postgres_version=150000,
        )
        item = by_kind(report, "VALIDATE_CONSTRAINT")[0]
        self.assertEqual(
            item.scan.status, ScanStatus.SCAN_REQUIRED_WITHIN_MODEL
        )


class RewriteTests(unittest.TestCase):

    def test_vacuum_full_rewrites(self):
        report = engine_analyze("VACUUM FULL public.t;",
                                postgres_version=150000)
        item = by_kind(report, "VACUUM")[0]
        self.assertEqual(
            item.rewrite.status,
            RewriteStatus.REWRITE_REQUIRED_WITHIN_MODEL,
        )

    def test_add_column_without_default_no_rewrite(self):
        report = engine_analyze(
            "ALTER TABLE public.t ADD COLUMN c int;",
            postgres_version=150000,
        )
        item = by_kind(report, "ADD_COLUMN")[0]
        self.assertEqual(
            item.rewrite.status,
            RewriteStatus.REWRITE_NOT_REQUIRED_WITHIN_MODEL,
        )

    def test_add_column_constant_default_pg11_no_rewrite(self):
        # PostgreSQL 11+ stores a constant default in the catalog, so the
        # table is not rewritten.
        report = engine_analyze(
            "ALTER TABLE public.t ADD COLUMN c int DEFAULT 0;",
            postgres_version=150000,
        )
        item = by_kind(report, "ADD_COLUMN")[0]
        self.assertEqual(
            item.rewrite.status,
            RewriteStatus.REWRITE_NOT_REQUIRED_WITHIN_MODEL,
        )
        self.assertIn("constant_default", item.rewrite.conditions)

    def test_add_column_expression_default_pg11_possible(self):
        # A non-constant default may be volatile and still rewrite.
        report = engine_analyze(
            "ALTER TABLE public.t ADD COLUMN c timestamptz DEFAULT now();",
            postgres_version=150000,
        )
        item = by_kind(report, "ADD_COLUMN")[0]
        self.assertEqual(item.rewrite.status, RewriteStatus.REWRITE_POSSIBLE)
        self.assertIn("non_constant_default", item.rewrite.conditions)

    def test_add_column_default_pg10_required(self):
        report = engine_analyze(
            "ALTER TABLE public.t ADD COLUMN c int DEFAULT 0;",
            postgres_version=100000,
        )
        item = by_kind(report, "ADD_COLUMN")[0]
        self.assertEqual(
            item.rewrite.status,
            RewriteStatus.REWRITE_REQUIRED_WITHIN_MODEL,
        )

    def test_add_column_default_unknown_version(self):
        report = engine_analyze(
            "ALTER TABLE public.t ADD COLUMN c int DEFAULT 0;"
        )
        item = by_kind(report, "ADD_COLUMN")[0]
        self.assertEqual(item.rewrite.status, RewriteStatus.UNKNOWN)

    def test_type_change_possible_rewrite(self):
        report = engine_analyze(
            "ALTER TABLE public.t ALTER COLUMN c TYPE bigint;",
            postgres_version=150000,
        )
        item = by_kind(report, "ALTER_COLUMN_TYPE")[0]
        self.assertEqual(item.rewrite.status, RewriteStatus.REWRITE_POSSIBLE)

    def test_drop_column_not_rewritten(self):
        report = engine_analyze(
            "ALTER TABLE public.t DROP COLUMN c;", postgres_version=150000
        )
        item = by_kind(report, "DROP_COLUMN")[0]
        self.assertEqual(
            item.rewrite.status,
            RewriteStatus.REWRITE_NOT_REQUIRED_WITHIN_MODEL,
        )


class ScanTests(unittest.TestCase):

    def test_set_not_null_pg11_required(self):
        report = engine_analyze(
            "ALTER TABLE public.t ALTER COLUMN c SET NOT NULL;",
            postgres_version=110000,
        )
        item = by_kind(report, "SET_NOT_NULL")[0]
        self.assertEqual(
            item.scan.status, ScanStatus.SCAN_REQUIRED_WITHIN_MODEL
        )

    def test_set_not_null_pg12_possible(self):
        report = engine_analyze(
            "ALTER TABLE public.t ALTER COLUMN c SET NOT NULL;",
            postgres_version=120000,
        )
        item = by_kind(report, "SET_NOT_NULL")[0]
        self.assertEqual(item.scan.status, ScanStatus.SCAN_POSSIBLE)

    def test_create_index_scans(self):
        report = engine_analyze(
            "CREATE INDEX i ON public.t (id);", postgres_version=150000
        )
        item = by_kind(report, "CREATE_INDEX")[0]
        self.assertEqual(
            item.scan.status, ScanStatus.SCAN_REQUIRED_WITHIN_MODEL
        )


class TransactionTests(unittest.TestCase):

    def test_concurrent_inside_block_incompatible(self):
        report = engine_analyze(
            "BEGIN; CREATE INDEX CONCURRENTLY i ON public.t (id); COMMIT;",
            postgres_version=150000,
        )
        index = by_kind(report, "CREATE_INDEX")[0]
        self.assertTrue(index.transaction_incompatible)
        rules = {signal.rule_id for signal in index.signals}
        self.assertIn("LOCK-TRANSACTION-CONCURRENT", rules)

    def test_concurrent_outside_block_not_incompatible(self):
        report = engine_analyze(
            "CREATE INDEX CONCURRENTLY i ON public.t (id);",
            postgres_version=150000,
        )
        index = by_kind(report, "CREATE_INDEX")[0]
        self.assertFalse(index.transaction_incompatible)

    def test_unknown_transaction_context_reported(self):
        report = engine_analyze(
            "CREATE INDEX i ON public.t (id);", postgres_version=150000
        )
        index = by_kind(report, "CREATE_INDEX")[0]
        self.assertIn("transaction_context_unknown", index.unknowns)


class TimeoutTests(unittest.TestCase):

    def test_parse_timeout_units(self):
        self.assertEqual(parse_timeout("5s"), 5000)
        self.assertEqual(parse_timeout("1000"), 1000)
        self.assertEqual(parse_timeout("250ms"), 250)
        self.assertEqual(parse_timeout("2min"), 120000)
        self.assertIsNone(parse_timeout("forever"))

    def test_declared_timeout_captured(self):
        report = engine_analyze(
            "SET LOCAL lock_timeout = '5s';", postgres_version=150000
        )
        self.assertTrue(report.timeouts)
        timeout = report.timeouts[0]
        self.assertEqual(timeout["setting"], "lock_timeout")
        self.assertEqual(timeout["scope"], "local")
        self.assertEqual(timeout["parsed_ms"], 5000)

    def test_unrelated_setting_ignored(self):
        report = engine_analyze(
            "SET work_mem = '64MB';", postgres_version=150000
        )
        self.assertEqual(report.timeouts, ())

    def test_reset_timeout(self):
        report = engine_analyze(
            "RESET statement_timeout;", postgres_version=150000
        )
        self.assertEqual(report.timeouts[0]["scope"], "reset")


class LimitAndEvidenceTests(unittest.TestCase):

    def test_operations_limit(self):
        report = engine_analyze(
            "DROP TABLE public.a; DROP TABLE public.b;",
            limits=LockLimits(max_operations=1),
        )
        self.assertFalse(report.coverage.complete)
        self.assertIn("operations_limit", report.coverage.reasons)
        self.assertTrue(report.truncated)

    def test_determinism(self):
        sql = (
            "CREATE INDEX i ON public.t (id);"
            "VACUUM FULL public.t;"
            "ALTER TABLE public.t ADD COLUMN c int DEFAULT 0;"
        )
        first = engine_analyze(sql, postgres_version=150000)
        second = engine_analyze(sql, postgres_version=150000)

        self.assertEqual(
            [a.operation_kind for a in first.operations],
            [a.operation_kind for a in second.operations],
        )
        self.assertEqual(
            [a.modes() for a in first.operations],
            [a.modes() for a in second.operations],
        )

    def test_no_live_claims(self):
        payload = engine_analyze(
            "DROP TABLE public.t;", postgres_version=150000
        ).to_payload()

        self.assertFalse(payload["sql_executed"])
        self.assertFalse(payload["database_modified"])
        self.assertFalse(payload["lock_observed"])
        self.assertFalse(payload["live_database_verified"])
        self.assertFalse(payload["duration_estimated"])

    def test_catalog_well_formed(self):
        rules = registered_rules()
        self.assertGreaterEqual(len(rules), 20)
        ids = [rule.rule_id for rule in rules]
        self.assertEqual(len(ids), len(set(ids)))
        for rule in rules:
            self.assertTrue(rule.limitations)


class CrossCoreIntegrationTests(unittest.TestCase):

    def test_full_pipeline_all_engines(self):
        from sql_toolkit import dependency_graph_v2 as dg
        from sql_toolkit.preflight_v2 import (
            CompatibilityEngine,
            ImpactEngine,
            MigrationStateOrchestrator,
        )

        history = (
            "CREATE TABLE public.orders (id integer, customer_id integer);"
        )
        state = MigrationStateOrchestrator().reconstruct(
            [("0001.sql", history)]
        ).historical_state
        collector = dg.extract_structured(history, "h.sql")
        graph = dg.DependencyGraph(
            collector.freeze(), declared=collector.registry.known()
        )

        candidate = (
            "ALTER TABLE public.orders ALTER COLUMN customer_id TYPE bigint;"
            "CREATE INDEX CONCURRENTLY i ON public.orders (customer_id);"
        )
        operations = OperationEngine().analyze(
            [("0002.sql", candidate)], state=state
        )
        impact = ImpactEngine().analyze(graph, operations.operations)
        compatibility = CompatibilityEngine().analyze(
            operations.operations, state=state, impact=impact,
            postgres_version=150000,
        )
        lock = LockEngine().analyze(
            operations.operations, postgres_version=150000
        )

        self.assertTrue(compatibility.findings)
        self.assertTrue(lock.operations)
        self.assertTrue(lock.coverage.complete)
        # CONCURRENTLY index reports SHARE UPDATE EXCLUSIVE.
        index = by_kind(lock, "CREATE_INDEX")[0]
        self.assertIn(
            LockMode.SHARE_UPDATE_EXCLUSIVE, index.modes()
        )


if __name__ == "__main__":
    unittest.main()
