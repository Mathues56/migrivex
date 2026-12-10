"""Scanner tests (Phase 03 optimization).

The Phase 02 scanner decode was ~5.4 ms per corpus because it rebuilt an enum
number->name map on every token. Phase 03 caches that map. These tests verify the
optimization did not change output and measure the improvement is real.
"""

from __future__ import annotations

import os
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

HAVE_LIBRARY = os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or "")

CORPUS = [
    "SELECT * FROM app.orders WHERE id = 1;",
    (
        "CREATE TABLE app.orders (id bigint primary key, user_id bigint "
        "references app.users(id), total numeric(12,2));"
    ),
    "WITH recent AS (SELECT * FROM app.orders LIMIT 10) SELECT * FROM recent;",
]

try:
    import pglast.parser as _pp
    HAVE_PGLAST = True
except Exception:  # pragma: no cover
    HAVE_PGLAST = False


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class ScannerCorrectnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from sql_toolkit.native_parser import open_parser

        cls.parser = open_parser()

    @unittest.skipUnless(HAVE_PGLAST, "pglast not installed")
    def test_matches_pglast(self):
        for sql in CORPUS:
            ours = [(t.start, t.end, t.name, t.kind) for t in self.parser.scan(sql)]
            ref = [(t.start, t.end, t.name, t.kind) for t in _pp.scan(sql)]
            self.assertEqual(ours, ref, sql)

    def test_token_shape(self):
        tokens = self.parser.scan("SELECT 1;")
        self.assertTrue(tokens)
        first = tokens[0]
        for attr in ("start", "end", "name", "kind"):
            self.assertTrue(hasattr(first, attr))
        # end is inclusive and >= start.
        self.assertGreaterEqual(first.end, first.start)

    def test_enum_cache_is_used(self):
        """After a warm scan, the enum caches are populated."""

        from sql_toolkit.native_parser import scanner

        self.parser.scan("SELECT 1;")
        self.assertIn("Token", scanner._enum_caches)
        self.assertIn("KeywordKind", scanner._enum_caches)


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class ScannerPerformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from sql_toolkit.native_parser import open_parser

        cls.parser = open_parser()
        cls.parser.scan("SELECT 1;")  # warm the enum cache

    def test_enum_lookup_cache_is_materially_faster(self):
        """A cached enum lookup must be much faster than rebuilding the map.

        Phase 02 rebuilt the ``{number: name}`` map on *every token*. The correct
        baseline is therefore one rebuild *per lookup*, not one per decode. (An
        earlier version cleared the cache once per decode — only ~2 lookups — so
        the two paths differed by ~15% and the assertion flipped under load.)
        We measure the per-lookup cost directly; it is the property the cache
        changed, and it is large enough to be immune to scheduling noise.
        """

        import statistics

        from sql_toolkit.native_parser import ast_schema
        from sql_toolkit.native_parser import scanner as sc

        self.parser.scan("SELECT 1;")  # warm caches

        def median_ms(fn, n=3000):
            samples = []
            for _ in range(n):
                start = time.perf_counter()
                fn()
                samples.append((time.perf_counter() - start) * 1000)
            return statistics.median(samples)

        rebuild_ms = median_ms(lambda: ast_schema.raw_enum_values("Token"))
        cached_ms = median_ms(lambda: sc._enum_name_by_number("Token", 3))
        # The cache must be at least one order of magnitude cheaper per lookup.
        self.assertLess(
            cached_ms, rebuild_ms / 10,
            f"cached {cached_ms:.5f}ms not 10x below rebuild {rebuild_ms:.5f}ms",
        )


if __name__ == "__main__":
    unittest.main()
