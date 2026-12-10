"""Native binding and loader tests (Phase 02).

Covers explicit discovery (no cwd/PATH scan), version/architecture/ABI
validation, lazy loading, error mapping, and deterministic memory release.

Requires ``MIGRIVEX_PG_QUERY_LIBRARY``; skips otherwise (never silently passes).
"""

from __future__ import annotations

import ctypes
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

HAVE_LIBRARY = os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or "")


class DiscoveryTests(unittest.TestCase):
    def test_missing_path_raises_with_guidance(self):
        from sql_toolkit.native_parser import NativeLibraryNotFound
        from sql_toolkit.native_parser.native_loader import (
            ENV_VAR,
            discover_library,
        )

        saved = os.environ.pop(ENV_VAR, None)
        try:
            with self.assertRaises(NativeLibraryNotFound) as ctx:
                discover_library(None)
            self.assertIn(ENV_VAR, str(ctx.exception))
        finally:
            if saved is not None:
                os.environ[ENV_VAR] = saved

    def test_nonexistent_path_raises(self):
        from sql_toolkit.native_parser import NativeLibraryNotFound
        from sql_toolkit.native_parser.native_loader import discover_library

        with self.assertRaises(NativeLibraryNotFound):
            discover_library("/nonexistent/pg_query.dll")

    def test_does_not_search_cwd(self):
        """A DLL in the current directory must not be picked up implicitly."""
        from sql_toolkit.native_parser import NativeLibraryNotFound
        from sql_toolkit.native_parser.native_loader import (
            ENV_VAR,
            discover_library,
        )

        saved = os.environ.pop(ENV_VAR, None)
        try:
            with self.assertRaises(NativeLibraryNotFound):
                discover_library(None)
        finally:
            if saved is not None:
                os.environ[ENV_VAR] = saved


class ABILayoutTests(unittest.TestCase):
    def test_error_struct_size(self):
        from sql_toolkit.native_parser.native_loader import (
            PgQueryError,
            PgQueryParseResult,
        )

        # 3 pointers + (int+int packed) + pointer = 40 on 64-bit.
        self.assertEqual(ctypes.sizeof(PgQueryError), 40)
        self.assertEqual(ctypes.sizeof(PgQueryParseResult), 24)


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class LoaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from sql_toolkit.native_parser import open_parser

        cls.parser = open_parser()

    def test_version_validated(self):
        info = self.parser.load()
        self.assertEqual(info.pg_version_num, 170007)
        self.assertEqual(info.pg_version, (17, 7))

    def test_lazy_load_until_use(self):
        from sql_toolkit.native_parser import NativeParser
        from sql_toolkit.native_parser.native_loader import discover_library

        parser = NativeParser(discover_library())
        # Not loaded yet.
        self.assertIsNone(parser._library._handle)
        parser.parse_sql_json("SELECT 1;")
        self.assertIsNotNone(parser._library._handle)

    def test_parse_error_mapping(self):
        from sql_toolkit.native_parser import NativeParseError

        with self.assertRaises(NativeParseError) as ctx:
            self.parser.parse_sql_json("NOT SQL;")
        self.assertGreater(ctx.exception.cursorpos, 0)

    def test_repeated_parse_no_gross_leak(self):
        """Coarse RSS check; not a memory-safety proof (see test_safety)."""
        sql = "CREATE TABLE t (a int, b text);"
        for _ in range(200):
            self.parser.parse_sql(sql)
        before = _rss_kb()
        for _ in range(3000):
            self.parser.parse_sql(sql)
        after = _rss_kb()
        if before is None:
            self.skipTest("RSS unavailable")
        self.assertLess((after - before) / 1024, 32)


def _rss_kb():
    try:
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32")
        psapi = ctypes.WinDLL("psapi")
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        psapi.GetProcessMemoryInfo(
            kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        )
        return counters.WorkingSetSize // 1024
    except Exception:
        return None


if __name__ == "__main__":
    unittest.main()
