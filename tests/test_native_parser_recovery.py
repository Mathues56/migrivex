"""Failure recovery and injection tests (Phase 03).

Injects crashes, hangs, malformed replies, and missing libraries, and checks the
supervisor recovers within limits, never fabricates a result, and never leaves an
orphan.
"""

from __future__ import annotations

import os
import signal
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

HAVE_LIBRARY = os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or "")


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class CrashRecoveryTests(unittest.TestCase):
    def _supervisor(self, **kwargs):
        from sql_toolkit.native_parser.worker_supervisor import (
            SupervisorConfig,
            WorkerSupervisor,
        )

        kwargs.setdefault("max_restarts", 3)
        return WorkerSupervisor(SupervisorConfig(**kwargs))

    def test_recovers_after_kill(self):
        sup = self._supervisor()
        try:
            sup.start()
            pid1 = sup._worker.pid
            self.assertTrue(sup.request("parse_json", "SELECT 1;"))
            os.kill(pid1, signal.SIGTERM)
            time.sleep(0.2)
            self.assertFalse(sup._worker.alive)
            # Next request restarts the worker transparently.
            out = sup.request("parse_json", "SELECT 2;")
            self.assertIn("version", out)
            self.assertNotEqual(sup._worker.pid, pid1)
        finally:
            sup.shutdown()

    def test_no_orphan_after_kill_and_restart(self):
        sup = self._supervisor()
        try:
            sup.start()
            pid1 = sup._worker.pid
            os.kill(pid1, signal.SIGTERM)
            time.sleep(0.2)
            sup.request("parse_json", "SELECT 3;")  # triggers restart
            time.sleep(0.2)
            self.assertFalse(_pid_alive(pid1), f"old worker {pid1} orphaned")
        finally:
            sup.shutdown()


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class FailureInjectionTests(unittest.TestCase):
    def test_missing_library_fails_cleanly(self):
        from sql_toolkit.native_parser import (
            NativeLibraryNotFound,
            open_parser,
        )

        with self.assertRaises(NativeLibraryNotFound):
            open_parser("/no/such/pg_query.dll").parse_sql_json("SELECT 1;")

    def test_worker_start_failure_is_unavailable(self):
        from sql_toolkit.native_parser.worker_supervisor import (
            SupervisorConfig,
            WorkerSupervisor,
            WorkerUnavailable,
        )

        sup = WorkerSupervisor(
            SupervisorConfig(library_path="/no/such/lib.dll", max_restarts=0)
        )
        with self.assertRaises(WorkerUnavailable):
            sup.start()

    def test_malformed_reply_rejected(self):
        """A reply that is not framed JSON must raise, not be treated as data."""

        from sql_toolkit.native_parser import worker_protocol as proto

        with self.assertRaises(proto.ProtocolError):
            proto.decode_reply(b"garbage not json\n", "id")

    def test_supervisor_translates_malformed_reply_to_worker_error(self):
        """A malformed reply on the wire must surface as WorkerError, not a raw
        ProtocolError escaping the supervisor (Phase 03 audit defect #8)."""

        from sql_toolkit.native_parser.worker_supervisor import (
            SupervisorConfig,
            WorkerError,
            WorkerHandle,
        )

        handle = WorkerHandle(SupervisorConfig(max_restarts=0))

        class _FakeProc:
            def poll(self):
                return None

            @staticmethod
            def kill():
                return None

            @staticmethod
            def wait(timeout=None):
                return 0

            class stdin:
                @staticmethod
                def write(_b):
                    return None

                @staticmethod
                def flush():
                    return None

                @staticmethod
                def close():
                    return None

            class stdout:
                @staticmethod
                def readline():
                    return b"not framed json\n"  # -> decode_reply ProtocolError

                @staticmethod
                def close():
                    return None

        handle._process = _FakeProc()  # type: ignore[assignment]
        with self.assertRaises(WorkerError):
            handle.request("parse_json", "SELECT 1;")

    def test_wrong_id_rejected(self):
        from sql_toolkit.native_parser import worker_protocol as proto

        line = proto.encode_ok("other-id", {"x": 1})
        with self.assertRaises(proto.ProtocolError):
            proto.decode_reply(line, "my-id")

    def test_timeout_kills_hung_worker(self):
        """A per-request timeout that expires kills the worker and raises."""

        from sql_toolkit.native_parser.worker_supervisor import (
            SupervisorConfig,
            WorkerError,
            WorkerSupervisor,
        )

        sup = WorkerSupervisor(SupervisorConfig(max_restarts=0))
        sup.start()
        try:
            # Call the handle with a zero timeout on a normal parse so the
            # deadline is exceeded, exercising the kill path deterministically.
            with self.assertRaises(WorkerError):
                sup._worker.request("parse_json", "SELECT 1;", timeout=0.0)
            self.assertFalse(sup._worker.alive)
        finally:
            sup.shutdown()

    def test_restart_limit_is_honoured(self):
        """After the restart budget is spent, failures propagate (no fake result)."""

        from sql_toolkit.native_parser.worker_supervisor import (
            SupervisorConfig,
            WorkerError,
            WorkerSupervisor,
        )

        sup = WorkerSupervisor(SupervisorConfig(max_restarts=0))
        sup.start()
        try:
            pid = sup._worker.pid
            os.kill(pid, signal.SIGTERM)
            time.sleep(0.3)
            self.assertFalse(sup._worker.alive)
            with self.assertRaises(WorkerError):
                sup.request("parse_json", "SELECT 1;")
        finally:
            sup.shutdown()


def _pid_alive(pid):
    if os.name == "nt":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            return ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 0x102
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


if __name__ == "__main__":
    unittest.main()
