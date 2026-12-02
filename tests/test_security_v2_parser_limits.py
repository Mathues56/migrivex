"""Preventive parser limits and atomic preflight tests."""

import unittest
from unittest.mock import patch

from sql_toolkit.security_v2.ast_adapter import (
    SecurityAstAdapter,
)
from sql_toolkit.security_v2.limits import (
    ResourceBudget,
    SecurityLimits,
)
from sql_toolkit.security_v2.state import SecurityStateRegistry

MODULE = "sql_toolkit.security_v2.ast_adapter"

TABLE = "CREATE TABLE public.example (id int);"


class ParserLimitTests(unittest.TestCase):

    def make_adapter(self, **limits):
        budget = ResourceBudget(
            SecurityLimits(**limits)
        )

        return SecurityAstAdapter(
            SecurityStateRegistry(budget)
        )

    def test_normal_source(self):
        adapter = self.make_adapter()

        result = adapter.ingest(TABLE, "001.sql")

        self.assertTrue(result.coverage_complete)
        self.assertEqual(adapter.registry.active_count, 1)

    def test_character_limit_before_parser(self):
        adapter = self.make_adapter()

        with (
            patch(
                MODULE + ".MAX_PARSER_INPUT_BYTES",
                32,
            ),
            patch(
                MODULE + ".parse_sql"
            ) as parser,
        ):
            result = adapter.ingest(
                "x" * 33,
                "001.sql",
            )

        parser.assert_not_called()

        self.assertFalse(result.coverage_complete)
        self.assertIn(
            "parser_input_limit",
            result.reasons,
        )

    def test_utf8_limit_before_parser(self):
        adapter = self.make_adapter()

        with (
            patch(
                MODULE + ".MAX_PARSER_INPUT_BYTES",
                32,
            ),
            patch(
                MODULE + ".parse_sql"
            ) as parser,
        ):
            result = adapter.ingest(
                chr(233) * 17,
                "001.sql",
            )

        parser.assert_not_called()

        self.assertIn(
            "parser_input_limit",
            result.reasons,
        )

    def test_exact_parser_boundary(self):
        adapter = self.make_adapter()

        with patch(
            MODULE + ".MAX_PARSER_INPUT_BYTES",
            len(TABLE.encode("utf-8")),
        ):
            result = adapter.ingest(
                TABLE,
                "001.sql",
            )

        self.assertTrue(result.coverage_complete)

    def test_rejected_input_does_not_create_objects(self):
        adapter = self.make_adapter()

        with patch(
            MODULE + ".MAX_PARSER_INPUT_BYTES",
            8,
        ):
            adapter.ingest(TABLE, "001.sql")

        self.assertEqual(
            adapter.registry.active_count,
            0,
        )

    def test_rejected_input_blocks_following_files(self):
        adapter = self.make_adapter()

        with patch(
            MODULE + ".MAX_PARSER_INPUT_BYTES",
            8,
        ):
            adapter.ingest(TABLE, "001.sql")

        with patch(
            MODULE + ".parse_sql"
        ) as parser:
            result = adapter.ingest(
                TABLE,
                "002.sql",
            )

        parser.assert_not_called()

        self.assertIn(
            "previous_stream_incomplete",
            result.reasons,
        )

    def test_declaration_limit_before_mutation(self):
        adapter = self.make_adapter(
            max_declarations=1,
        )

        result = adapter.ingest(
            TABLE
            + "CREATE TABLE public.second (id int);",
            "001.sql",
        )

        self.assertFalse(result.coverage_complete)

        self.assertIn(
            "parser_declaration_limit",
            result.reasons,
        )

        self.assertEqual(
            adapter.registry.active_count,
            0,
        )

        self.assertEqual(
            adapter.budget.used["declarations"],
            0,
        )

    def test_exact_declaration_boundary(self):
        adapter = self.make_adapter(
            max_declarations=1,
        )

        result = adapter.ingest(
            TABLE,
            "001.sql",
        )

        self.assertTrue(result.coverage_complete)

    def test_zero_declaration_budget(self):
        adapter = self.make_adapter(
            max_declarations=0,
        )

        result = adapter.ingest(
            TABLE,
            "001.sql",
        )

        self.assertFalse(result.coverage_complete)

        self.assertEqual(
            adapter.registry.active_count,
            0,
        )

    def test_cumulative_declaration_budget(self):
        adapter = self.make_adapter(
            max_declarations=1,
        )

        first = adapter.ingest(
            TABLE,
            "001.sql",
        )

        second = adapter.ingest(
            "CREATE TABLE public.second (id int);",
            "002.sql",
        )

        self.assertTrue(first.coverage_complete)
        self.assertFalse(second.coverage_complete)

        self.assertEqual(
            adapter.registry.active_count,
            1,
        )

    def test_total_byte_budget_preserved(self):
        adapter = self.make_adapter(
            max_bytes=1,
        )

        with patch(
            MODULE + ".parse_sql"
        ) as parser:
            result = adapter.ingest(
                TABLE,
                "001.sql",
            )

        parser.assert_not_called()
        self.assertFalse(result.coverage_complete)

    def test_unsupported_statement_not_treated_as_success(self):
        adapter = self.make_adapter()

        result = adapter.ingest(
            "SELECT 1;",
            "001.sql",
        )

        self.assertFalse(result.coverage_complete)


if __name__ == "__main__":
    unittest.main()
