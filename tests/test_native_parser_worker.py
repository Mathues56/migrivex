"""Worker lifecycle and protocol-over-the-wire tests (Phase 03).

Spawns real worker subprocesses. Skips when the native library is unavailable.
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


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class WorkerTests(unittest.TestCase):
    def _supervisor(self, **kwargs):
        from sql_toolkit.native_parser.worker_supervisor import (
            SupervisorConfig,
            WorkerSupervisor,
        )

        return WorkerSupervisor(SupervisorConfig(**kwargs))

    def test_start_and_operations(self):
        sup = self._supervisor()
        try:
            sup.start()
            self.assertTrue(sup._worker.alive)
            self.assertIn("version", sup.request("parse_json", "SELECT 1;"))
            self.assertIsInstance(sup.request("fingerprint", "SELECT 1;"), str)
            self.assertEqual(
                sup.request("split", "SELECT 1; SELECT 2;"),
                ["SELECT 1", "SELECT 2"],
            )
            self.assertTrue(sup.request("is_utility", "CREATE TABLE t(id int);"))
            ast = sup.request("parse_ast", "SELECT 1;")
            self.assertEqual(ast[0]["type"], "SelectStmt")
        finally:
            sup.shutdown()

    def test_shutdown_stops_process(self):
        sup = self._supervisor()
        sup.start()
        pid = sup._worker.pid
        sup.shutdown()
        self.assertFalse(sup._worker.alive)
        # No orphan: the child pid is gone (wait a moment for the OS to reap).
        time.sleep(0.2)
        self.assertFalse(_pid_alive(pid), f"worker {pid} still alive after shutdown")

    def test_parse_error_is_structured(self):
        from sql_toolkit.native_parser import NativeParseError

        sup = self._supervisor()
        try:
            sup.start()
            with self.assertRaises(NativeParseError) as ctx:
                sup.request("parse_json", "THIS IS NOT SQL;")
            self.assertGreater(ctx.exception.cursorpos, 0)
        finally:
            sup.shutdown()

    def test_sql_not_logged_on_error(self):
        """A parse error must not echo the input SQL back in the message."""

        from sql_toolkit.native_parser import NativeParseError

        secret = "SELECT secret_token_zzz FROM t WHERE FROM;"
        sup = self._supervisor()
        try:
            sup.start()
            with self.assertRaises(NativeParseError) as ctx:
                sup.request("parse_json", secret)
            # libpg_query reports the offending token, not the whole query, and
            # never our secret literal as a standalone echo.
            self.assertNotIn("secret_token_zzz", ctx.exception.message)
        finally:
            sup.shutdown()

    def test_multiple_sequential_requests(self):
        sup = self._supervisor()
        try:
            sup.start()
            for i in range(50):
                out = sup.request("parse_json", f"SELECT {i};")
                self.assertIn("version", out)
        finally:
            sup.shutdown()

    def test_startup_timeout_enforced(self):
        """A worker that never answers ping fails to start within the timeout."""

        # Point the supervisor at a bogus library so the worker exits at once;
        # startup must surface as WorkerUnavailable, not hang.
        from sql_toolkit.native_parser.worker_supervisor import (
            SupervisorConfig,
            WorkerSupervisor,
            WorkerUnavailable,
        )

        cfg = SupervisorConfig(
            library_path="/nonexistent/libpg_query.dll",
            startup_timeout_s=5.0,
            max_restarts=0,
        )
        sup = WorkerSupervisor(cfg)
        with self.assertRaises(WorkerUnavailable):
            sup.start()


def _pid_alive(pid):
    """Return True if the pid still refers to a live process (best effort)."""

    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFO
        if not handle:
            return False
        try:
            # WAIT_TIMEOUT (0x102) means still running.
            return kernel32.WaitForSingleObject(handle, 0) == 0x00000102
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


if __name__ == "__main__":
    unittest.main()
