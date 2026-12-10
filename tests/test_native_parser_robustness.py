"""Robustness / fuzz tests (Phase 03).

Deterministic seeds. The goal is that *nothing crashes the process*: every input
either parses or is rejected with a typed error. A crash here would be a real
defect (and is exactly what the worker exists to contain).

The corpus is built from structured generators with a fixed seed, so failures
reproduce. Cases are classified by outcome count, not individually asserted for
meaning (we do not know the "right" answer for garbage; we assert no crash and
correct exception types).
"""

from __future__ import annotations

import contextlib
import os
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

HAVE_LIBRARY = os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or "")

SEED = 20231205


def _generated_cases(n=300):
    """Deterministic structured fuzz corpus."""

    rng = random.Random(SEED)
    base = [
        "SELECT 1;",
        "CREATE TABLE t (a int);",
        "INSERT INTO t VALUES (1);",
        "WITH c AS (SELECT 1) SELECT * FROM c;",
    ]
    cases = list(base)

    # Truncations.
    for sql in base:
        for cut in range(1, len(sql)):
            cases.append(sql[:cut])

    # Byte-level mutations of keywords and punctuation.
    alphabet = list("()[]{}'\"$;,. \n\t0123456789abcdefSELECTFROMWHERE")
    for _ in range(n):
        base_sql = rng.choice(base)
        chars = list(base_sql)
        for _ in range(rng.randint(1, 6)):
            op = rng.random()
            pos = rng.randrange(len(chars) + 1)
            if op < 0.4 and chars:
                chars[rng.randrange(len(chars))] = rng.choice(alphabet)
            elif op < 0.7:
                chars.insert(pos, rng.choice(alphabet))
            elif chars:
                del chars[min(pos, len(chars) - 1)]
        cases.append("".join(chars))

    # Structural stress.
    cases.append("")  # empty
    cases.append(" " * 1000)  # whitespace
    cases.append("-- comment only\n")
    cases.append("/* block */")
    cases.append("SELECT " + "(" * 300 + "1" + ")" * 300 + ";")
    cases.append("SELECT " + ", ".join(f"c{i}" for i in range(2000)) + ";")
    cases.append("'" + "x" * 100000 + "'")
    cases.append("SELECT '" + "日本" * 1000 + "';")
    cases.append(";" * 1000)
    cases.append("SELECT 1;" * 500)
    cases.append("CREATE TABLE \"" + "t" * 5000 + "\" (a int);")
    cases.append("SELECT $$ " + "-" * 5000 + " $$;")
    cases.append("SELECT $tag$ " + "/*" * 1000 + " $tag$;")
    cases.append("\x00SELECT 1;")
    cases.append("SELECT '\x00';")
    # Unicode at the edges of the BMP and a lone surrogate (unencodable; must
    # raise a typed NativeInputError, never a raw UnicodeEncodeError).
    cases.append("SELECT '\U0001F600';")
    cases.append("SELECT '\ud800';")
    # Nested dollar-quoting and a NUL inside a dollar-quoted body.
    cases.append("SELECT $a$ $b$ inner $b$ $a$;")
    cases.append("SELECT $q$ a\x00b $q$;")
    # Truncated multi-byte UTF-8 encoded as text then cut on a char boundary.
    cases.append("SELECT '日本"[:9])

    return cases


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class FuzzTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from sql_toolkit.native_parser import open_parser

        cls.parser = open_parser()
        cls.cases = _generated_cases()

    def test_no_crash_tracked_outcomes(self):
        from sql_toolkit.native_parser.native_errors import NativeParserError

        parsed = rejected = 0
        unexpected = []
        for sql in self.cases:
            try:
                self.parser.parse_sql(sql)
                parsed += 1
            except NativeParserError:
                rejected += 1
            except RecursionError:
                # Python-side recursion guard is acceptable; not a crash.
                rejected += 1
            except Exception as error:
                unexpected.append((type(error).__name__, repr(error)[:80]))
        # No process crash and no unexpected exception type.
        self.assertEqual(unexpected[:5], [],
                         f"{len(unexpected)} unexpected exceptions")
        self.assertGreater(parsed + rejected, 0)

    def test_scan_no_crash(self):
        from sql_toolkit.native_parser.native_errors import NativeParserError

        unexpected = []
        for sql in self.cases[:200]:
            try:
                self.parser.scan(sql)
            except NativeParserError:
                pass
            except Exception as error:
                unexpected.append((type(error).__name__, repr(error)[:80]))
        self.assertEqual(unexpected[:5], [])

    def test_fingerprint_no_crash(self):
        from sql_toolkit.native_parser.native_errors import NativeParserError

        unexpected = []
        for sql in self.cases[:200]:
            try:
                self.parser.fingerprint(sql)
            except NativeParserError:
                pass
            except Exception as error:
                unexpected.append((type(error).__name__, repr(error)[:80]))
        self.assertEqual(unexpected[:5], [])

    def test_deep_nesting_does_not_crash(self):
        from sql_toolkit.native_parser.native_errors import NativeParserError

        for depth in (50, 200, 500, 1000):
            sql = "SELECT " + "(" * depth + "1" + ")" * depth + ";"
            with contextlib.suppress(NativeParserError, RecursionError):
                self.parser.parse_sql(sql)

    def test_generated_case_determinism(self):
        """The corpus must be identical across two builds of itself."""

        self.assertEqual(_generated_cases(), _generated_cases())


if __name__ == "__main__":
    unittest.main()
