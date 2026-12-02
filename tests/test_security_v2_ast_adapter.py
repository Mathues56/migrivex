"""Tests of the actual PostgreSQL AST adapter."""

import unittest
from unittest.mock import patch

from sql_toolkit.security_v2.ast_adapter import (
    SecurityAstAdapter,
    analyze_source,
)
from sql_toolkit.security_v2.limits import SecurityLimits


class SecurityAstAdapterTests(unittest.TestCase):

    def test_create_table(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
        )

        state = registry.lookup("public", "orders")

        self.assertTrue(report.coverage_complete)
        self.assertEqual(report.statements_applied, 1)
        self.assertIs(state.rls_enabled, False)
        self.assertIs(state.rls_forced, False)

    def test_enable_rls(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
            "ALTER TABLE public.orders "
            "ENABLE ROW LEVEL SECURITY;"
        )

        self.assertTrue(report.coverage_complete)
        self.assertEqual(report.statements_applied, 2)
        self.assertTrue(
            registry.lookup("public", "orders").rls_enabled
        )

    def test_disable_rls(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
            "ALTER TABLE public.orders "
            "ENABLE ROW LEVEL SECURITY;"
            "ALTER TABLE public.orders "
            "DISABLE ROW LEVEL SECURITY;"
        )

        self.assertTrue(report.coverage_complete)
        self.assertFalse(
            registry.lookup("public", "orders").rls_enabled
        )

    def test_force_rls(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
            "ALTER TABLE public.orders "
            "FORCE ROW LEVEL SECURITY;"
        )

        state = registry.lookup("public", "orders")

        self.assertTrue(report.coverage_complete)
        self.assertTrue(state.rls_forced)
        self.assertFalse(state.rls_enabled)

    def test_no_force_rls(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
            "ALTER TABLE public.orders "
            "FORCE ROW LEVEL SECURITY;"
            "ALTER TABLE public.orders "
            "NO FORCE ROW LEVEL SECURITY;"
        )

        self.assertTrue(report.coverage_complete)
        self.assertFalse(
            registry.lookup("public", "orders").rls_forced
        )

    def test_quoted_identifier(self):
        registry, report = analyze_source(
            'CREATE TABLE public."Example.Table" (id bigint);'
        )

        self.assertTrue(report.coverage_complete)
        self.assertIsNotNone(
            registry.lookup("public", "Example.Table")
        )
        self.assertIsNone(
            registry.lookup("public", "example.table")
        )

    def test_schema_with_dot(self):
        registry, report = analyze_source(
            'CREATE TABLE "a.b".c (id bigint);'
            'CREATE TABLE a."b.c" (id bigint);'
        )

        self.assertTrue(report.coverage_complete)
        self.assertEqual(registry.active_count, 2)
        self.assertNotEqual(
            registry.lookup("a.b", "c").identity,
            registry.lookup("a", "b.c").identity,
        )

    def test_unqualified_name_is_unknown(self):
        registry, report = analyze_source(
            "CREATE TABLE orders (id bigint);"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(report.statements_unresolved, 1)
        self.assertEqual(registry.active_count, 0)

    def test_if_not_exists_is_not_assumed(self):
        registry, report = analyze_source(
            "CREATE TABLE IF NOT EXISTS "
            "public.orders (id bigint);"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(report.statements_unsupported, 1)
        self.assertEqual(registry.active_count, 0)

    def test_drop_table(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
            "DROP TABLE public.orders;"
        )

        self.assertTrue(report.coverage_complete)
        self.assertEqual(registry.active_count, 0)
        self.assertEqual(registry.history_count, 2)

    def test_recreation_has_new_generation(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
            "DROP TABLE public.orders;"
            "CREATE TABLE public.orders (id bigint);"
        )

        self.assertTrue(report.coverage_complete)
        self.assertEqual(
            registry.lookup(
                "public", "orders"
            ).identity.generation,
            2,
        )

    def test_cascade_is_unsupported(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
            "DROP TABLE public.orders CASCADE;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(registry.active_count, 1)

    def test_multi_object_drop_is_not_partially_applied(self):
        registry, report = analyze_source(
            "CREATE TABLE public.a (id bigint);"
            "CREATE TABLE public.b (id bigint);"
            "DROP TABLE public.a, public.b;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(registry.active_count, 2)

    def test_transaction_blocks_file_mutation(self):
        registry, report = analyze_source(
            "BEGIN;"
            "CREATE TABLE public.orders (id bigint);"
            "ROLLBACK;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(registry.active_count, 0)
        self.assertIn(
            "transaction_unsupported",
            report.reasons,
        )

    def test_parse_error_preserves_empty_state(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
            "CREATE TABLE ;"
        )

        self.assertTrue(report.parse_failed)
        self.assertFalse(report.coverage_complete)
        self.assertEqual(registry.active_count, 0)

    def test_unknown_relation_is_not_invented(self):
        registry, report = analyze_source(
            "ALTER TABLE public.orders "
            "ENABLE ROW LEVEL SECURITY;"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(registry.active_count, 0)
        self.assertEqual(report.statements_unresolved, 1)

    def test_policy_requires_future_adapter(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
            "CREATE POLICY orders_read ON public.orders "
            "FOR SELECT USING (false);"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(report.statements_unsupported, 1)
        self.assertEqual(registry.history_count, 1)

    def test_unsupported_statement_blocks_later_changes(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
            "ALTER TABLE public.orders RENAME TO archive;"
            "CREATE TABLE public.customers (id bigint);"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(registry.active_count, 1)
        self.assertIsNone(
            registry.lookup("public", "customers")
        )

    def test_incomplete_stream_blocks_next_file(self):
        adapter = SecurityAstAdapter()

        adapter.ingest(
            "CREATE TABLE orders (id bigint);",
            "001.sql",
        )

        report = adapter.ingest(
            "CREATE TABLE public.orders (id bigint);",
            "002.sql",
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(adapter.registry.active_count, 0)
        self.assertIn(
            "previous_stream_incomplete",
            report.reasons,
        )

    def test_multiple_files_share_historical_state(self):
        adapter = SecurityAstAdapter()

        first = adapter.ingest(
            "CREATE TABLE public.orders (id bigint);",
            "001.sql",
        )

        second = adapter.ingest(
            "ALTER TABLE public.orders "
            "ENABLE ROW LEVEL SECURITY;",
            "002.sql",
        )

        self.assertTrue(first.coverage_complete)
        self.assertTrue(second.coverage_complete)
        self.assertTrue(
            adapter.registry.lookup(
                "public", "orders"
            ).rls_enabled
        )

    def test_source_location_preserved(self):
        registry, _report = analyze_source(
            "-- Comment\n"
            "CREATE TABLE public.orders (id bigint);",
            filename="001.sql",
        )

        evidence = registry.history()[0].evidence

        self.assertEqual(evidence.file, "001.sql")
        self.assertEqual(evidence.line, 2)
        self.assertEqual(
            evidence.statement_type,
            "CreateStmt",
        )

    def test_byte_limit_prevents_parser_call(self):
        with patch(
            "sql_toolkit.security_v2.ast_adapter.parse_sql"
        ) as parser:
            registry, report = analyze_source(
                "CREATE TABLE public.orders (id bigint);",
                limits=SecurityLimits(max_bytes=5),
            )

        parser.assert_not_called()
        self.assertFalse(report.coverage_complete)
        self.assertEqual(registry.active_count, 0)

    def test_utf8_byte_limit(self):
        source = 'CREATE TABLE public."cafe" (id bigint);'
        source = source.replace("cafe", "caf\u00e9")

        with patch(
            "sql_toolkit.security_v2.ast_adapter.parse_sql"
        ) as parser:
            _registry, report = analyze_source(
                source,
                limits=SecurityLimits(
                    max_bytes=len(source)
                ),
            )

        parser.assert_not_called()
        self.assertIn("bytes_limit", report.reasons)

    def test_zero_file_budget(self):
        with patch(
            "sql_toolkit.security_v2.ast_adapter.parse_sql"
        ) as parser:
            registry, report = analyze_source(
                "CREATE TABLE public.orders (id bigint);",
                limits=SecurityLimits(max_files=0),
            )

        parser.assert_not_called()
        self.assertEqual(registry.active_count, 0)
        self.assertIn("files_limit", report.reasons)

    def test_declaration_limit_preserves_state(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
            "ALTER TABLE public.orders "
            "ENABLE ROW LEVEL SECURITY;",
            limits=SecurityLimits(max_declarations=1),
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(registry.history_count, 0)
        self.assertEqual(registry.active_count, 0)
        self.assertIsNone(
            registry.lookup("public", "orders")
        )
        self.assertEqual(
            registry.budget.used["declarations"],
            0,
        )
        self.assertIn(
            "parser_declaration_limit",
            report.reasons,
        )

    def test_object_limit_prevents_state_mutation(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);",
            limits=SecurityLimits(max_objects=0),
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(registry.active_count, 0)
        self.assertEqual(registry.history_count, 0)

    def test_duplicate_table_blocks_stream(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
            "CREATE TABLE public.orders (id bigint);"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(registry.active_count, 1)
        self.assertIn("conflict", report.reasons)

    def test_multi_action_alter_is_atomic(self):
        registry, report = analyze_source(
            "CREATE TABLE public.orders (id bigint);"
            "ALTER TABLE public.orders "
            "ENABLE ROW LEVEL SECURITY, "
            "FORCE ROW LEVEL SECURITY;"
        )

        self.assertFalse(report.coverage_complete)

        state = registry.lookup("public", "orders")

        self.assertFalse(state.rls_enabled)
        self.assertFalse(state.rls_forced)


if __name__ == "__main__":
    unittest.main()
