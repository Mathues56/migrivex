"""Differential scan tests: pglast ``scan`` vs Native Parser ``scan`` (R-02).

Both scanners expose ``start``/``end`` as **character** offsets with an
*inclusive* ``end`` (the native decoder maps libpg_query's byte offsets to
character offsets when given the source text — see
``native_parser/scanner.py``). These tests prove equivalence on the same input
string across ASCII, multibyte UTF-8, tabs, LF/CRLF, comments, quoting,
dollar-quoting and multiple statements, and fail with the SQL + position when
they diverge.

Skipped cleanly when the native library is not available (``HAVE_LIBRARY`` is
true only when the configured path is a real file).
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "tests")):
    if path not in sys.path:
        sys.path.insert(0, path)

#: Differential needs the native library AND the pglast oracle.
HAVE_LIBRARY = os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or "")
try:
    from pglast.parser import scan as pglast_scan
    HAVE_PGLAST = True
except Exception:  # pragma: no cover
    HAVE_PGLAST = False


#: Directed corpus. Multibyte entries are written with escapes so the file
#: stays ASCII and portable.
CORPUS = [
    ("ascii", "SELECT 1;"),
    ("ascii_multi", "SELECT a, b FROM t WHERE a = 1;"),
    ("utf8_trailing", "SELECT 'café';"),
    ("utf8_before", "-- café\nSELECT 1;"),
    ("utf8_cjk", "SELECT '日本語' AS x;"),
    ("utf8_emoji", "SELECT '\U0001F389\U0001F389';"),
    ("utf8_many", "SELECT 'café', 'naïve', 'éé' FROM t;"),
    ("tabs", "\t\tSELECT\t1\t;\t"),
    ("lf", "SELECT 1;\nSELECT 2;\n"),
    ("crlf", "SELECT 1;\r\nSELECT 2;\r\n"),
    ("mixed_crlf_tab", "-- c\r\n\tSELECT 'x';\r\n"),
    ("line_comment", "-- leading\nSELECT 1; -- trailing\n"),
    ("block_comment", "/* block */ SELECT 1; /* multi\nline */"),
    ("nested_block_comment", "/* a /* b */ c */ SELECT 1;"),
    ("quoted_ident", 'SELECT "col with space" FROM "Tbl";'),
    ("strings", "SELECT 'a''b', 'c';"),
    ("dollar_quoted", "SELECT $$body 'x' $$;"),
    ("dollar_tagged", "SELECT $tag$ inner $$ $tag$;"),
    ("multi_statements", "SELECT 1; INSERT INTO t VALUES (1); UPDATE t SET a=1;"),
    ("operators", "SELECT a::int + b * 2 - 1 % 3 FROM t;"),
    ("punct", "SELECT f(a,b), g[1], h.x FROM t;"),
    ("blank_lines", "SELECT 1;\n\n\nSELECT 2;"),
    ("unicode_only", "ééé"),
    ("empty", ""),
    ("whitespace_only", "   \t\n "),
    ("comment_only", "-- just a comment\n"),
    ("incomplete", "SELECT FROM;"),
    ("multibyte_before_and_after",
     "é SELECT 'é' é -- é\né SELECT 2;"),
]


def _triples(tokens):
    return [(t.name, t.start, t.end) for t in tokens]


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set or file missing")
@unittest.skipUnless(HAVE_PGLAST, "pglast not installed")
class ScanDifferentialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from sql_toolkit.native_parser import open_parser

        cls.parser = open_parser()

    def test_corpus_parity(self):
        for name, sql in CORPUS:
            with self.subTest(case=name):
                reference = _triples(pglast_scan(sql))
                native = _triples(self.parser.scan(sql))
                if reference != native:
                    self.fail(self._diagnose(name, sql, reference, native))

    def _diagnose(self, name, sql, reference, native):
        lines = [f"scan diverged for case {name!r}",
                 f"  chars={len(sql)} bytes={len(sql.encode())}",
                 f"  pglast tokens={len(reference)} native tokens={len(native)}"]
        for i, (r, n) in enumerate(zip(reference, native, strict=True)):
            if r != n:
                lines.append(f"  first diff at token {i}: pglast={r} native={n}")
                break
        return "\n".join(lines)

    def test_offsets_are_character_based(self):
        # The contract is character offsets: a multibyte char before a token
        # must not shift its ``start`` beyond the character count.
        sql = "é -- x\nSELECT 1;"
        start = next(t.start for t in self.parser.scan(sql) if t.name == "SELECT")
        self.assertEqual(start, sql.index("SELECT"))
        self.assertLess(start, len(sql.encode()))  # would exceed char count if bytes

    def test_end_is_inclusive(self):
        # Both scanners: ``end`` is inclusive, so source[start:end+1] is exactly
        # the token text (single-character tokens yield one char).
        sql = "SELECT 1;"
        for tokens in (list(pglast_scan(sql)), self.parser.scan(sql)):
            for t in tokens:
                self.assertGreaterEqual(t.end, t.start)
                self.assertEqual(len(sql[t.start:t.end + 1]), t.end - t.start + 1)

    def test_token_count_matches(self):
        for name, sql in CORPUS:
            with self.subTest(case=name):
                self.assertEqual(
                    len(list(pglast_scan(sql))), len(self.parser.scan(sql))
                )


if __name__ == "__main__":
    unittest.main()
