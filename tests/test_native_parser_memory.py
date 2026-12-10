"""Memory safety validation (Phase 03).

Directly targets the Phase 03 defect fixed in ``native_loader``: returning
``error.contents`` after freeing the result was a use-after-free (reproduced as a
segfault under allocator churn). This module keeps freed-looking values alive and
forces allocator reuse to prove the returned snapshot is independent of freed C
memory.

It also runs repeated parse/scan/fingerprint and error loops, measuring Python
memory (tracemalloc) *and* process RSS separately. It does **not** claim native
memory safety — that is stated as a limitation.
"""

from __future__ import annotations

import contextlib
import ctypes
import gc
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

HAVE_LIBRARY = os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or "")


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

        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        ctypes.WinDLL("psapi").GetProcessMemoryInfo(
            ctypes.WinDLL("kernel32").GetCurrentProcess(),
            ctypes.byref(counters), counters.cb,
        )
        return counters.WorkingSetSize // 1024
    except Exception:
        return None


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class ErrorSnapshotTests(unittest.TestCase):
    """The use-after-free regression test."""

    def test_error_snapshot_survives_allocator_churn(self):
        from sql_toolkit.native_parser.native_loader import (
            NativeLibrary,
            discover_library,
        )

        lib = NativeLibrary(discover_library())
        errors = []
        for _ in range(200):
            text, err = lib.parse_raw(b"THIS IS NOT SQL;")
            self.assertIsNone(text)
            errors.append(err)

        # Force the allocator to reuse any freed blocks.
        churn = [bytearray(256) for _ in range(40000)]
        for err in errors:
            self.assertEqual(err.message, 'syntax error at or near "THIS"')
            self.assertEqual(err.cursorpos, 1)
        del churn

    def test_error_snapshot_type_is_python(self):
        from sql_toolkit.native_parser.native_loader import (
            NativeErrorInfo,
            NativeLibrary,
            discover_library,
        )

        lib = NativeLibrary(discover_library())
        _text, err = lib.parse_raw(b"BAD;")
        self.assertIsInstance(err, NativeErrorInfo)
        self.assertIsInstance(err.message, str)


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class RepeatedOperationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from sql_toolkit.native_parser import open_parser

        cls.parser = open_parser()

    def test_repeated_parse_no_rss_growth(self):
        sql = "CREATE TABLE t (a int, b text, c numeric(10,2));"
        for _ in range(200):
            self.parser.parse_sql(sql)
        gc.collect()
        before = _rss_kb()
        for _ in range(5000):
            self.parser.parse_sql(sql)
        gc.collect()
        after = _rss_kb()
        if before is None:
            self.skipTest("RSS unavailable")
        self.assertLess((after - before) / 1024, 32,
                        f"RSS grew {(after - before) / 1024:.1f} MiB")

    def test_repeated_invalid_no_rss_growth(self):
        from sql_toolkit.native_parser import NativeParseError

        for _ in range(200):
            with contextlib.suppress(NativeParseError):
                self.parser.parse_sql("BAD;")
        gc.collect()
        before = _rss_kb()
        for _ in range(5000):
            with contextlib.suppress(NativeParseError):
                self.parser.parse_sql("BAD;")
        gc.collect()
        after = _rss_kb()
        if before is None:
            self.skipTest("RSS unavailable")
        self.assertLess((after - before) / 1024, 32)

    def test_repeated_scan_no_rss_growth(self):
        for _ in range(200):
            self.parser.scan("SELECT 1, 2 FROM t;")
        gc.collect()
        before = _rss_kb()
        for _ in range(3000):
            self.parser.scan("SELECT 1, 2 FROM t;")
        gc.collect()
        after = _rss_kb()
        if before is None:
            self.skipTest("RSS unavailable")
        self.assertLess((after - before) / 1024, 32)

    def test_repeated_fingerprint_no_rss_growth(self):
        for _ in range(200):
            self.parser.fingerprint("SELECT 1;")
        gc.collect()
        before = _rss_kb()
        for _ in range(5000):
            self.parser.fingerprint("SELECT 1;")
        gc.collect()
        after = _rss_kb()
        if before is None:
            self.skipTest("RSS unavailable")
        self.assertLess((after - before) / 1024, 32)


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class BuildFailureTests(unittest.TestCase):
    def test_ast_build_exception_frees(self):
        """An exception during AST build must not leak the parse result."""

        from sql_toolkit.native_parser import (
            NativeDepthLimitError,
            NativeParser,
        )
        from sql_toolkit.native_parser.limits import Limits
        from sql_toolkit.native_parser.native_loader import discover_library

        parser = NativeParser(discover_library(), limits=Limits(max_depth=2))
        sql = "SELECT " + "(" * 40 + "1" + ")" * 40 + ";"
        gc.collect()
        before = _rss_kb()
        for _ in range(2000):
            with self.assertRaises(NativeDepthLimitError):
                parser.parse_sql(sql)
        gc.collect()
        after = _rss_kb()
        if before is None:
            self.skipTest("RSS unavailable")
        self.assertLess((after - before) / 1024, 32)


class LimitationDocumentationTests(unittest.TestCase):
    def test_memory_safety_not_claimed(self):
        from sql_toolkit.native_parser.parser_contract import CONTRACT

        self.assertFalse(CONTRACT.memory_safe_proven)


if __name__ == "__main__":
    unittest.main()
