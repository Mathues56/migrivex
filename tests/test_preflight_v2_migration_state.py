"""Tests for the Migration State Core (Engine 04, second core).

Each test targets a guarantee the core must keep: immutable historical
state, isolated candidate replay, real generations, atomic reservations,
and explicit partial coverage. Reference expectations are written by hand
from the migration text, never copied from the code under test.
"""

import dataclasses
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.preflight_v2 import (
    DomainState,
    MigrationLimits,
    MigrationStateOrchestrator,
    ObjectIdentity,
    SupportState,
    schema_state,
)


def history(sql, filename="0001.sql"):
    return [(filename, sql)]


def orchestrator(limits=None):
    return MigrationStateOrchestrator(limits)


def table(state, schema, name, generation=None):
    for item in state.tables:
        if item.identity.schema != schema or item.identity.name != name:
            continue
        if generation is not None and (
            item.identity.generation != generation
        ):
            continue
        return item
    return None


class SchemaAndTableTests(unittest.TestCase):

    def test_fully_supported_history_is_complete(self):
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.t (id bigint NOT NULL, name text);
        """))

        self.assertTrue(report.coverage.complete)
        self.assertEqual(report.coverage.reasons, ())

        for domain, state in report.coverage.domains:
            self.assertEqual(
                state, DomainState.KNOWN, f"{domain} unexpectedly unknown"
            )

    def test_create_schema_and_table(self):
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.users (id bigint, email text);
        """))

        state = report.historical_state

        self.assertEqual(state.schemas, ("app",))

        users = table(state, "app", "users")

        self.assertIsNotNone(users)
        self.assertEqual(
            [column.name for column in users.columns],
            ["id", "email"],
        )
        self.assertTrue(users.active)

    def test_table_without_schema_is_not_assumed_public(self):
        report = orchestrator().reconstruct(history(
            "CREATE TABLE users (id bigint);"
        ))

        self.assertEqual(report.historical_state.tables, ())

        self.assertTrue(report.coverage.domain_unknown("tables"))
        self.assertFalse(report.coverage.complete)


class ColumnStructuralTests(unittest.TestCase):

    def _users(self):
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.users (
                id bigint NOT NULL,
                email text DEFAULT 'x',
                amount numeric(12,2)
            );
        """))
        return report.historical_state, table(
            report.historical_state, "app", "users"
        )

    def test_column_types_and_modifiers(self):
        _state, users = self._users()

        amount = users.column("amount")

        self.assertEqual(amount.type.names, ("pg_catalog", "numeric"))
        self.assertEqual(amount.type.modifiers, ("12", "2"))

    def test_column_not_null_and_default(self):
        _state, users = self._users()

        self.assertTrue(users.column("id").not_null)
        self.assertEqual(users.column("email").default, "x")

    def test_array_type_bounds_recorded(self):
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.tags (labels text[]);
        """))

        column = table(report.historical_state, "app", "tags").column(
            "labels"
        )

        self.assertEqual(len(column.type.array_bounds), 1)

    def test_column_primary_key_marks_constraint_coverage_partial(self):
        # ``id bigint NOT NULL`` in the shared fixture has no PK; this
        # dedicated table verifies a PK column is marked partial.
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.k (id bigint PRIMARY KEY);
        """))

        column = table(report.historical_state, "app", "k").column("id")

        self.assertEqual(
            column.constraint_coverage, SupportState.PARTIAL
        )


class AlterColumnTests(unittest.TestCase):

    def _propose(self, candidate):
        hist = history("""
            CREATE SCHEMA app;
            CREATE TABLE app.users (
                id bigint NOT NULL,
                email text,
                score integer
            );
        """)
        return orchestrator().propose(hist, ("0002.sql", candidate))

    def test_alter_column_type(self):
        report = self._propose(
            "ALTER TABLE app.users ALTER COLUMN email TYPE varchar(255);"
        )

        column = table(
            report.proposed_state, "app", "users"
        ).column("email")

        self.assertEqual(column.type.names, ("pg_catalog", "varchar"))
        self.assertEqual(column.type.modifiers, ("255",))
        self.assertIn(
            "alter_column_type",
            [t.operation for t in report.transitions],
        )

    def test_set_and_drop_not_null(self):
        report = self._propose(
            "ALTER TABLE app.users ALTER COLUMN email SET NOT NULL;"
        )
        column = table(
            report.proposed_state, "app", "users"
        ).column("email")
        self.assertTrue(column.not_null)

        report = self._propose(
            "ALTER TABLE app.users ALTER COLUMN id DROP NOT NULL;"
        )
        column = table(
            report.proposed_state, "app", "users"
        ).column("id")
        self.assertFalse(column.not_null)

    def test_set_and_drop_default(self):
        report = self._propose(
            "ALTER TABLE app.users ALTER COLUMN score SET DEFAULT 0;"
        )
        column = table(
            report.proposed_state, "app", "users"
        ).column("score")
        self.assertEqual(column.default, "0")

        report = self._propose(
            "ALTER TABLE app.users ALTER COLUMN score SET DEFAULT 1;"
        )
        report = orchestrator().propose(
            history("""
                CREATE SCHEMA app;
                CREATE TABLE app.users (score integer DEFAULT 1);
            """),
            ("0002.sql",
             "ALTER TABLE app.users ALTER COLUMN score DROP DEFAULT;"),
        )
        column = table(
            report.proposed_state, "app", "users"
        ).column("score")
        self.assertIsNone(column.default)

    def test_rename_column_is_not_drop_and_create(self):
        report = self._propose(
            "ALTER TABLE app.users RENAME COLUMN email TO email_address;"
        )

        users = table(report.proposed_state, "app", "users")

        names = [column.name for column in users.columns]

        self.assertIn("email_address", names)
        self.assertNotIn("email", names)
        self.assertEqual(
            [t.operation for t in report.transitions],
            ["rename_column"],
        )


class GenerationAndRemovalTests(unittest.TestCase):

    def test_drop_then_recreate_new_generation(self):
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.t (id bigint);
            DROP TABLE app.t;
            CREATE TABLE app.t (id bigint, name text);
        """))

        state = report.historical_state

        first = table(state, "app", "t", generation=1)
        second = table(state, "app", "t", generation=2)

        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertFalse(first.active)
        self.assertTrue(second.active)

        self.assertEqual(
            schema_state.historical_generations(state, "app", "t"),
            (1, 2),
        )

    def test_history_preserved_after_removal(self):
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.t (id bigint);
            DROP TABLE app.t;
        """))

        state = report.historical_state

        # The dropped table still exists in history, marked inactive.
        self.assertEqual(len(state.tables), 1)
        self.assertFalse(state.tables[0].active)
        self.assertEqual(state.active_tables, ())


class EvidenceAndIsolationTests(unittest.TestCase):

    def test_evidence_preserved(self):
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.t (id bigint);
            ALTER TABLE app.t ADD COLUMN name text;
        """))

        self.assertTrue(report.transitions)
        for transition in report.transitions:
            self.assertEqual(transition.evidence.file, "0001.sql")
            self.assertGreaterEqual(transition.evidence.line, 1)
            self.assertTrue(transition.evidence.statement_type)
            self.assertGreaterEqual(transition.position, 0)

    def test_historical_state_immutable_after_propose(self):
        hist = history("""
            CREATE SCHEMA app;
            CREATE TABLE app.users (id bigint);
        """)

        report = orchestrator().propose(
            hist,
            ("0002.sql", "ALTER TABLE app.users ADD COLUMN x int;"),
        )

        # Snapshot before mutating anything else.
        before = report.historical_state

        self.assertEqual(
            [c.name for c in before.tables[0].columns],
            ["id"],
        )
        self.assertEqual(
            [c.name for c in report.proposed_state.tables[0].columns],
            ["id", "x"],
        )

        with self.assertRaises(dataclasses.FrozenInstanceError):
            before.tables[0].columns = ()

    def test_propose_does_not_mutate_input_history(self):
        migrations = [(
            "0001.sql",
            "CREATE SCHEMA app; CREATE TABLE app.users (id bigint);",
        )]

        orchestrator().propose(
            migrations,
            ("0002.sql", "ALTER TABLE app.users ADD COLUMN y int;"),
        )

        self.assertEqual(
            migrations[0][1],
            "CREATE SCHEMA app; CREATE TABLE app.users (id bigint);",
        )

    def test_candidate_isolation_reports_flagged(self):
        report = orchestrator().propose(
            history("CREATE SCHEMA app; CREATE TABLE app.t (id bigint);"),
            ("0002.sql", "ALTER TABLE app.t ADD COLUMN c int;"),
        )

        self.assertTrue(report.candidate_isolated)
        self.assertFalse(report.sql_executed)
        self.assertFalse(report.database_modified)
        self.assertFalse(report.live_database_verified)
        self.assertFalse(report.effective_schema_verified)


class LimitTests(unittest.TestCase):

    def test_work_limit_reported_not_declaration_limit(self):
        # Abundant declarations, exhausted work: the reason must name the
        # work budget, never masquerade as a declaration limit.
        limits = MigrationLimits(max_declarations=100, max_work=1)
        report = orchestrator(limits).reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.t (id bigint);
        """))

        self.assertFalse(report.coverage.complete)
        self.assertIn("work_limit", report.coverage.reasons)
        self.assertNotIn("declaration_limit", report.coverage.reasons)

    def test_declaration_limit_reported_not_work_limit(self):
        limits = MigrationLimits(max_declarations=1, max_work=100)
        report = orchestrator(limits).reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.t (id bigint);
        """))

        self.assertFalse(report.coverage.complete)
        self.assertIn("declaration_limit", report.coverage.reasons)
        self.assertNotIn("work_limit", report.coverage.reasons)

    def test_table_limit_stops_reconstruction(self):
        limits = MigrationLimits(max_tables=1)
        report = orchestrator(limits).reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.a (id bigint);
            CREATE TABLE app.b (id bigint);
        """))

        self.assertEqual(len(report.historical_state.tables), 1)
        self.assertFalse(report.coverage.complete)
        self.assertIn("tables_limit", report.coverage.reasons)

    def test_column_limit_is_atomic(self):
        # The second table needs two columns, which exceed the remaining
        # column budget as a whole, so it is not partially created.
        limits = MigrationLimits(max_tables=10, max_columns=3)
        report = orchestrator(limits).reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.a (c1 bigint, c2 bigint);
            CREATE TABLE app.b (c1 bigint, c2 bigint);
        """))

        state = report.historical_state

        self.assertEqual(
            [item.identity.name for item in state.tables],
            ["a"],
        )
        self.assertEqual(
            len(table(state, "app", "a").columns),
            2,
        )
        self.assertFalse(report.coverage.complete)
        self.assertIn("columns_limit", report.coverage.reasons)

    def test_reservation_failure_leaves_state_consistent(self):
        # A transition limit of 1 lets the first create through only.
        limits = MigrationLimits(max_transitions=1)
        report = orchestrator(limits).reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.a (id bigint);
        """))

        # The schema consumed the only transition; the table reservation
        # failed and was not applied, so no partial table exists.
        self.assertEqual(report.historical_state.schemas, ("app",))
        self.assertEqual(report.historical_state.tables, ())
        self.assertIn("transitions_limit", report.coverage.reasons)


class RobustnessTests(unittest.TestCase):

    def test_invalid_sql_is_reported_not_raised(self):
        report = orchestrator().reconstruct(history(
            "CREATE TABLE app.broken (id bigint"
        ))

        self.assertFalse(report.coverage.complete)
        self.assertIn("parse_error", report.coverage.reasons)
        self.assertEqual(report.historical_state.tables, ())

    def test_utf8_bom_is_accepted(self):
        report = orchestrator().reconstruct(history(
            "﻿CREATE SCHEMA app;\n"
            "CREATE TABLE app.t (id bigint);"
        ))

        self.assertIsNotNone(table(report.historical_state, "app", "t"))

    def test_quoted_identifiers_preserved(self):
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA "App";
            CREATE TABLE "App"."Users" ("ID" bigint);
        """))

        state = report.historical_state
        self.assertEqual(state.schemas, ("App",))

        users = table(state, "App", "Users")

        self.assertIsNotNone(users)
        self.assertTrue(users.identity.quoted)
        self.assertIsNotNone(users.column("ID"))

    def test_unsupported_statement_marks_domain_unknown(self):
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.t (id bigint);
            CREATE INDEX t_idx ON app.t (id);
        """))

        self.assertFalse(report.coverage.complete)
        self.assertTrue(report.coverage.domain_unknown("indexes"))
        self.assertTrue(report.coverage.domain_unknown("constraints"))

    def test_multi_action_alter_is_unsupported(self):
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.t (id bigint);
            ALTER TABLE app.t ADD COLUMN a int, ADD COLUMN b int;
        """))

        self.assertFalse(report.coverage.complete)
        self.assertTrue(report.coverage.domain_unknown("tables"))
        # No partial column was invented from the multi-action statement.
        self.assertEqual(
            [c.name for c in table(
                report.historical_state, "app", "t"
            ).columns],
            ["id"],
        )

    def test_if_not_exists_is_not_folded(self):
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE IF NOT EXISTS app.t (id bigint);
        """))

        self.assertTrue(report.coverage.domain_unknown("tables"))
        self.assertEqual(report.historical_state.tables, ())

    def test_cascade_drop_is_not_folded(self):
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.t (id bigint);
            DROP TABLE app.t CASCADE;
        """))

        self.assertTrue(report.coverage.domain_unknown("tables"))
        self.assertTrue(report.historical_state.tables[0].active)


class DeterminismAndCompatibilityTests(unittest.TestCase):

    def test_determinism(self):
        sql = """
            CREATE SCHEMA app;
            CREATE TABLE app.a (id bigint);
            CREATE TABLE app.b (id bigint);
            ALTER TABLE app.a ADD COLUMN x text;
        """

        first = orchestrator().reconstruct(history(sql))
        second = orchestrator().reconstruct(history(sql))

        self.assertEqual(
            [t.identity.qualified_name() for t in first.historical_state.tables],
            [t.identity.qualified_name() for t in second.historical_state.tables],
        )
        self.assertEqual(
            [t.operation for t in first.transitions],
            [t.operation for t in second.transitions],
        )
        self.assertEqual(
            first.coverage.reasons, second.coverage.reasons,
        )

    def test_payload_never_claims_live_state(self):
        report = orchestrator().reconstruct(history(
            "CREATE SCHEMA app; CREATE TABLE app.t (id bigint);"
        ))

        payload = report.to_payload()

        self.assertFalse(payload["sql_executed"])
        self.assertFalse(payload["database_modified"])
        self.assertFalse(payload["live_database_verified"])
        self.assertFalse(payload["effective_schema_verified"])
        self.assertEqual(payload["scope"], "historical_migrations")

    def test_compatible_with_existing_engines(self):
        # The same schema text must be accepted by Security V2's loader and
        # the new core without either inventing state for the other.
        from sql_toolkit.security_v2.project_loader import (
            MigrationSource,
        )

        source = MigrationSource(
            "0001.sql",
            "CREATE TABLE public.t (id bigint);",
        )

        report = orchestrator().reconstruct(
            [(source.filename, source.source)]
        )

        self.assertIsNotNone(
            table(report.historical_state, "public", "t")
        )

    def test_identity_is_hashable_and_frozen(self):
        identity = ObjectIdentity(
            kind="table", schema="app", name="t", generation=2
        )

        self.assertEqual(
            identity,
            ObjectIdentity("table", "app", "t", 2, False),
        )
        self.assertFalse(hasattr(identity, "__dict__"))

    def test_schema_state_helper_queries(self):
        report = orchestrator().reconstruct(history("""
            CREATE SCHEMA app;
            CREATE TABLE app.t (id bigint, name text);
        """))

        state = report.historical_state

        self.assertEqual(
            schema_state.table_columns(state, "app", "t"),
            ("id", "name"),
        )
        self.assertIsNone(
            schema_state.column(state, "app", "t", "missing")
        )
        self.assertEqual(
            schema_state.column(state, "app", "t", "name").name,
            "name",
        )


if __name__ == "__main__":
    unittest.main()
