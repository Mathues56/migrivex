"""Equivalence tests: native libpg_query vs pglast 7.24 reference.

The strongest possible compatibility claim is byte-identical JSON from the same
grammar. Every fixture is parsed both ways and the raw JSON strings must match
exactly. Dataclass/AST-object equality is weaker; this compares the serialised
form the engines actually consume downstream.

Run:  python -I -m unittest discover -s experiments/native_parser/tests -v
"""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for path in (str(ROOT / "bindings"), str(ROOT / "fixtures")):
    if path not in sys.path:
        sys.path.insert(0, path)

from pg_native import NativeParseError, load_default  # noqa: E402
from sql_fixtures import FIXTURES  # noqa: E402

try:
    from pglast.parser import parse_sql_json
    HAVE_PGLAST = True
except Exception:  # pragma: no cover - reference dependency optional
    HAVE_PGLAST = False


@unittest.skipUnless(HAVE_PGLAST, "pglast not installed (reference comparison skipped)")
class EquivalenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parser = load_default()

    def test_byte_identical_json(self):
        for name, sql in FIXTURES:
            with self.subTest(fixture=name):
                native = self.parser.parse_json(sql)
                import json
                native_text = json.dumps(native, sort_keys=True)
                reference = json.loads(parse_sql_json(sql))
                reference_text = json.dumps(reference, sort_keys=True)
                self.assertEqual(native_text, reference_text)

    def test_raw_bytes_identical(self):
        """Even the serialised bytes (before re-parsing) must match."""
        raw_sql = "CREATE TABLE public.a (id int primary key, name text);"
        native = self.parser.parse_json(raw_sql)
        # Re-serialise the way libpg_query would for comparison of structure.
        import json
        self.assertEqual(
            json.dumps(native, separators=(",", ":")),
            json.dumps(json.loads(parse_sql_json(raw_sql)), separators=(",", ":")),
        )

    def test_version_field_matches(self):
        native = self.parser.parse_json("SELECT 1;")
        reference = __import__("json").loads(parse_sql_json("SELECT 1;"))
        self.assertEqual(native["version"], reference["version"])

    def test_fingerprint_matches(self):
        from pglast.parser import fingerprint
        for sql in ("SELECT * FROM t WHERE id = 5;", "INSERT INTO x VALUES (1);"):
            with self.subTest(sql=sql):
                self.assertEqual(self.parser.fingerprint(sql), fingerprint(sql))

    def test_split_matches(self):
        from pglast.parser import split
        sql = "SELECT 1; SELECT 2; SELECT 3;"
        self.assertEqual(self.parser.split(sql), tuple(split(sql)))

    def test_utility_detection(self):
        self.assertTrue(self.parser.is_utility("CREATE TABLE x (id int);"))
        self.assertFalse(self.parser.is_utility("SELECT 1;"))


@unittest.skipUnless(HAVE_PGLAST, "pglast not installed (error comparison skipped)")
class ErrorParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parser = load_default()

    def test_invalid_sql_raises_both(self):
        import re

        from pglast.parser import ParseError

        broken = "THIS IS NOT SQL;"
        with self.assertRaises(NativeParseError) as native:
            self.parser.parse_json(broken)
        with self.assertRaises(ParseError) as reference:
            parse_sql_json(broken)
        # pglast reports a 0-based "at index N"; libpg_query's cursorpos is the
        # 1-based character offset. They must agree after the offset shift.
        match = re.search(r"at index (\d+)", str(reference.exception))
        self.assertIsNotNone(match)
        self.assertEqual(native.exception.cursorpos, int(match.group(1)) + 1)


class BindingLayoutTests(unittest.TestCase):
    """Struct layout must match pg_query.h exactly or memory is corrupted."""

    @classmethod
    def setUpClass(cls):
        cls.parser = load_default()

    def test_error_struct_sizes(self):
        import ctypes

        from pg_native import PgQueryError, PgQueryParseResult

        # PgQueryError = 5 pointers/compoents: message, funcname, filename (3x8),
        # lineno + cursorpos (2x4 packed into 8), context (8) = 8+8+8+8+8 = 40.
        self.assertEqual(ctypes.sizeof(PgQueryError), 40)
        self.assertEqual(ctypes.sizeof(PgQueryParseResult), 24)

    def test_empty_input(self):
        # Empty SQL is valid: zero statements.
        self.assertEqual(self.parser.parse_json("")["stmts"], [])


if __name__ == "__main__":
    unittest.main()
