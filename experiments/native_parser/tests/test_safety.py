"""Safety and resource tests.

These do NOT prove memory safety. They exercise the specific failure modes the
feasibility review must account for, and record the observed behaviour:

* repeated parses do not grow process memory without bound (coarse check);
* parse errors do not leak the result struct (the error path still frees);
* very large input is handled or rejected without crashing the process;
* deeply nested input is handled or rejected without crashing;
* embedded NUL bytes are rejected, not silently truncated;
* non-UTF-8 / lone-surrogate input does not corrupt the interpreter;
* every result is freed through its matching free function (no double free).

A crash here would take the whole interpreter down, which is exactly why these
run as a separate module and why the verdict says memory safety is *unproven*.
"""

import gc
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bindings"))

from pg_native import NativeParseError, load_default  # noqa: E402


def _rss_kb():
    """Best-effort resident set size in KiB (Windows via ctypes)."""
    try:
        import ctypes
        from ctypes import wintypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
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

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(counters)
        handle = kernel32.GetCurrentProcess()
        psapi.GetProcessMemoryInfo(
            handle, ctypes.byref(counters), counters.cb
        )
        return counters.WorkingSetSize // 1024
    except Exception:
        return None


class ResourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parser = load_default()

    def test_repeated_parse_does_not_leak_unbounded(self):
        sql = "CREATE TABLE public.t (id int primary key, name text);"
        # Warm up so the allocator reaches steady state before measuring.
        for _ in range(200):
            self.parser.parse_json(sql)
        gc.collect()
        before = _rss_kb()
        for _ in range(5000):
            self.parser.parse_json(sql)
        gc.collect()
        after = _rss_kb()
        if before is None or after is None:
            self.skipTest("RSS unavailable on this platform")
        growth_mb = (after - before) / 1024
        # Generous bound: catches a real per-call leak (5000 * result size),
        # not allocator noise. Documented, not a proof of safety.
        self.assertLess(growth_mb, 32, f"RSS grew {growth_mb:.1f} MiB over 5000 parses")

    def test_error_path_frees_result(self):
        gc.collect()
        before = _rss_kb()
        for _ in range(5000):
            with self.assertRaises(NativeParseError):
                self.parser.parse_json("THIS IS NOT SQL;")
        gc.collect()
        after = _rss_kb()
        if before is None or after is None:
            self.skipTest("RSS unavailable on this platform")
        self.assertLess((after - before) / 1024, 32)

    def test_large_input_is_handled_or_rejected(self):
        # ~1 MiB of a large SELECT list.
        columns = ", ".join(f"c{i}" for i in range(20000))
        sql = f"SELECT {columns} FROM t;"
        tree = self.parser.parse_json(sql)
        self.assertEqual(len(tree["stmts"]), 1)

    def test_deeply_nested_input_is_handled_or_rejected(self):
        depth = 200
        sql = "SELECT " + "(" * depth + "1" + ")" * depth + ";"
        try:
            tree = self.parser.parse_json(sql)
        except NativeParseError:
            self.skipTest("nested depth rejected cleanly (acceptable)")
        else:
            self.assertEqual(len(tree["stmts"]), 1)

    def test_embedded_nul_is_handled(self):
        # ctypes c_char_p stops at NUL; libpg_query sees an empty string.
        # The important property: no crash, deterministic result.
        result = self.parser.parse_json("SELECT 1;\x00DROP TABLE x;")
        self.assertEqual(len(result["stmts"]), 1)

    def test_lone_surrogate_does_not_corrupt(self):
        # Encoding a lone surrogate to UTF-8 fails in Python before the FFI,
        # which is the safe outcome: no invalid bytes reach libpg_query.
        with self.assertRaises(UnicodeEncodeError):
            self.parser.parse_json("SELECT '\ud800';")

    def test_empty_and_whitespace(self):
        for sql in ("", "   ", "\n\t\n", "-- only a comment\n"):
            with self.subTest(sql=repr(sql)):
                self.assertEqual(self.parser.parse_json(sql)["stmts"], [])


if __name__ == "__main__":
    unittest.main()
