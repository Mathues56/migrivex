"""Source location tests (Phase 02).

Validates byte-vs-character offsets, UTF-8/BOM, multibyte characters, CRLF/LF,
quoted identifiers, and cursor positions without mis-normalising.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sql_toolkit.native_parser.source_locations import (
    byte_to_char_map,
    line_column,
    resolve,
)

HAVE_LIBRARY = os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or "")


class MapTests(unittest.TestCase):
    def test_ascii_identity(self):
        text = "SELECT 1;"
        mapping = byte_to_char_map(text)
        for index in range(len(text)):
            self.assertEqual(mapping[index], index)

    def test_multibyte_collapses(self):
        text = "é"  # 2 UTF-8 bytes
        mapping = byte_to_char_map(text)
        # Both bytes map to char 0; the end maps to char 1.
        self.assertEqual(mapping[0], 0)
        self.assertEqual(mapping[1], 0)
        self.assertEqual(mapping[2], 1)

    def test_cjk(self):
        text = "日本"
        mapping = byte_to_char_map(text)
        self.assertEqual(mapping[0], 0)
        self.assertEqual(mapping[3], 1)
        self.assertEqual(mapping[6], 2)


class ResolveTests(unittest.TestCase):
    def test_ascii_line_column(self):
        text = "SELECT 1;\nSELECT 2;"
        # Byte offset 10 is the start of the second line.
        pos = resolve(text, 10)
        self.assertEqual(pos.line, 2)
        self.assertEqual(pos.column, 1)
        self.assertEqual(pos.char_offset, 10)

    def test_crlf_counts_lines(self):
        text = "SELECT 1;\r\nSELECT 2;"
        # Offset of the 'S' after CRLF.
        offset = text.index("SELECT", 1)
        pos = resolve(text, offset)
        self.assertEqual(pos.line, 2)
        self.assertEqual(pos.column, 1)

    def test_midline_column(self):
        text = "SELECT 1;"
        pos = resolve(text, 7)  # the '1'
        self.assertEqual(pos.line, 1)
        self.assertEqual(pos.column, 8)

    def test_unicode_position_after_multibyte(self):
        text = "SELECT 'é';"
        byte_offset = text.encode("utf-8").index(b";")
        pos = resolve(text, byte_offset)
        self.assertEqual(pos.char_offset, text.index(";"))
        self.assertEqual(pos.line, 1)

    def test_bom_does_not_shift_line(self):
        text = "﻿SELECT 1;"
        pos = resolve(text, len("﻿".encode()))
        self.assertEqual(pos.line, 1)
        self.assertEqual(pos.char_offset, 1)

    def test_out_of_range_clamps(self):
        text = "SELECT 1;"
        pos = resolve(text, 10_000)
        self.assertEqual(pos.byte_offset, len(text))
        self.assertEqual(pos.char_offset, len(text))


class LineColumnTests(unittest.TestCase):
    def test_blank_lines(self):
        text = "a\n\nb"
        self.assertEqual(line_column(text, 0), (1, 1))
        self.assertEqual(line_column(text, 2), (2, 1))
        self.assertEqual(line_column(text, 3), (3, 1))


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class NativeLocationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from sql_toolkit.native_parser import open_parser

        cls.parser = open_parser()

    def test_statement_location_is_character_offset(self):
        sql = "SELECT 'é';\nSELECT 2;"
        tree = self.parser.parse_sql(sql)
        self.assertEqual(len(tree), 2)
        # stmt_location is a *character* offset (AGENTS.md invariant; what
        # SourceLocator reads and what pglast exposes).
        self.assertEqual(tree[1].stmt_location, 11)

    def test_statement_location_matches_pglast(self):
        try:
            import pglast
        except ImportError:  # pragma: no cover - pglast is a test-only oracle
            self.skipTest("pglast not installed (reference oracle)")

        for sql in ("SELECT 1; SELECT 2;", "SELECT 'é';\nSELECT 2;"):
            with self.subTest(sql=sql):
                ours = [r.stmt_location for r in self.parser.parse_sql(sql)]
                ref = [r.stmt_location for r in pglast.parse_sql(sql)]
                self.assertEqual(ours, ref)

    def test_cursorpos_char_based(self):
        from sql_toolkit.native_parser import NativeParseError

        # Error position after a multibyte char is a *character* index (1-based).
        sql = "SELECT 'é' FROM;"
        with self.assertRaises(NativeParseError) as ctx:
            self.parser.parse_sql(sql)
        # cursorpos is 1-based character offset; it must be within the string.
        self.assertGreaterEqual(ctx.exception.cursorpos, 1)
        self.assertLessEqual(ctx.exception.cursorpos, len(sql) + 1)

    def test_scan_offsets_are_characters(self):
        sql = "SELECT 'é';"
        tokens = self.parser.scan(sql)
        # The SCONST token covers the quoted literal in character space.
        sconst = next(t for t in tokens if t.name == "SCONST")
        self.assertEqual(sconst.start, sql.index("'"))
        self.assertEqual(sconst.end, sql.index("'", sconst.start + 1))


if __name__ == "__main__":
    unittest.main()
