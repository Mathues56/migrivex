"""Resource accounting tests (Phase 02).

Verifies input/output/node/depth limits are enforced where documented. It also
asserts the *limitation*: limits after the C call do not bound the library's own
memory. That is stated, not tested.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sql_toolkit.native_parser.limits import Limits
from sql_toolkit.native_parser.native_errors import (
    NativeDepthLimitError,
    NativeInputLimitError,
    NativeNodeLimitError,
)

HAVE_LIBRARY = os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or "")


class LimitsValidationTests(unittest.TestCase):
    def test_rejects_non_positive(self):
        for field in ("max_input_bytes", "max_output_bytes", "max_nodes",
                      "max_depth"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                Limits(**{field: 0})

    def test_defaults_positive(self):
        limits = Limits()
        self.assertGreater(limits.max_input_bytes, 0)
        self.assertGreater(limits.max_depth, 0)


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class LimitEnforcementTests(unittest.TestCase):
    def _parser(self, **limits):
        from sql_toolkit.native_parser import NativeParser
        from sql_toolkit.native_parser.native_loader import discover_library

        return NativeParser(discover_library(), limits=Limits(**limits))

    def test_input_limit_before_c_call(self):
        parser = self._parser(max_input_bytes=10)
        with self.assertRaises(NativeInputLimitError):
            parser.parse_sql_json("SELECT 1; SELECT 2; SELECT 3;")

    def test_depth_limit(self):
        parser = self._parser(max_depth=3)
        sql = "SELECT " + "(" * 40 + "1" + ")" * 40 + ";"
        with self.assertRaises(NativeDepthLimitError):
            parser.parse_sql(sql)

    def test_node_limit(self):
        parser = self._parser(max_nodes=3)
        with self.assertRaises(NativeNodeLimitError):
            parser.parse_sql("SELECT a, b, c, d, e FROM t;")

    def test_generous_limits_allow_real_input(self):
        parser = self._parser()
        tree = parser.parse_sql("CREATE TABLE t (id int primary key, name text);")
        self.assertEqual(len(tree), 1)


class DocumentationTests(unittest.TestCase):
    def test_limits_module_states_limitation(self):
        """The limitation must be documented in code, not only prose."""

        from sql_toolkit.native_parser import limits

        self.assertIn("absolute memory/CPU bound", limits.__doc__)


class InvalidUnicodeTests(unittest.TestCase):
    """A lone surrogate cannot be UTF-8 encoded; it must raise a typed error.

    Phase 03 audit: this formerly leaked a raw ``UnicodeEncodeError`` that
    escaped the NativeParserError hierarchy.
    """

    BAD = "SELECT '\ud800';"

    def test_all_methods_raise_native_input_error(self):
        from sql_toolkit.native_parser import (
            NativeInputError,
            NativeParserError,
        )

        # No library needed: encoding fails before any C call.
        from sql_toolkit.native_parser.parser import NativeParser

        parser = NativeParser.__new__(NativeParser)  # bypass discovery
        parser._limits = Limits()

        for method in ("parse_sql_json", "parse_sql", "scan", "split",
                       "fingerprint", "is_utility_stmt"):
            with self.subTest(method=method), self.assertRaises(NativeInputError) as ctx:
                getattr(parser, method)(self.BAD)
            self.assertIsInstance(ctx.exception, NativeParserError)
            self.assertIsInstance(ctx.exception.original, UnicodeEncodeError)


if __name__ == "__main__":
    unittest.main()
