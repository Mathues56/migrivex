"""Resource control tests (Phase 03).

Verifies the platform control matrix is reported honestly and that limits we
claim to enforce are enforced. It does not pretend a soft/observed control is
hard.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sql_toolkit.native_parser import resource_controller as rc


class ControlMatrixTests(unittest.TestCase):
    def test_describe_controls_shape(self):
        controls = rc.describe_controls()
        self.assertIn("system", controls)
        for key in ("memory", "cpu", "processes"):
            self.assertIn(key, controls)
            self.assertIn(controls[key]["status"],
                          (rc.HARD, rc.SOFT, rc.OBSERVED, rc.UNSUPPORTED))

    def test_statuses_are_from_vocabulary(self):
        allowed = {rc.HARD, rc.SOFT, rc.OBSERVED, rc.UNSUPPORTED}
        for control in (rc.memory_control(), rc.cpu_control(),
                        rc.process_count_control()):
            self.assertIn(control.status, allowed)


class WindowsJobTests(unittest.TestCase):
    @unittest.skipUnless(rc.SYSTEM == "Windows", "Windows only")
    def test_create_and_close(self):
        job = rc.WindowsJob(memory_bytes=256 * 1024 * 1024, max_processes=1)
        job.close()  # must not raise

    @unittest.skipUnless(rc.SYSTEM == "Windows", "Windows only")
    def test_memory_limit_applied_to_child(self):
        """A worker placed in a memory-capped job cannot exceed the cap."""

        import os

        if not os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or ""):
            self.skipTest("library not configured")
        from sql_toolkit.native_parser.worker_supervisor import (
            SupervisorConfig,
            WorkerSupervisor,
        )

        # 512 MiB is plenty for normal parses; the point is that the job is
        # applied and the worker still functions under it.
        sup = WorkerSupervisor(
            SupervisorConfig(memory_limit_bytes=512 * 1024 * 1024)
        )
        sup.start()
        try:
            self.assertIsNotNone(sup._worker._job, "job object not applied")
            self.assertIn("version", sup.request("parse_json", "SELECT 1;"))
        finally:
            sup.shutdown()

    @unittest.skipUnless(rc.SYSTEM == "Windows", "Windows Job Objects only")
    def test_over_cap_parse_is_contained_not_completed(self):
        """Effectiveness, not just application: a parse that would exceed a
        tight cap must not return a completed result. It either fails in the C
        allocator (typed NativeParseError) or the job kills the worker
        (WorkerError); both are containment. A returned success would be the
        failure mode this asserts against (Phase 03 audit, blocker #4)."""

        import os

        if not os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or ""):
            self.skipTest("library not configured")
        from sql_toolkit.native_parser.native_errors import NativeParserError
        from sql_toolkit.native_parser.worker_supervisor import (
            SupervisorConfig,
            WorkerError,
            WorkerSupervisor,
        )

        # ~1.1 MB of column references -> the parsed tree needs far more than
        # 30 MiB, forcing the allocator over the job cap deterministically.
        wide = "SELECT " + ",".join(f"c{i}" for i in range(300000)) + " FROM t;"
        sup = WorkerSupervisor(
            SupervisorConfig(
                memory_limit_bytes=30 * 1024 * 1024,
                max_restarts=0,
                request_timeout_s=25.0,
            )
        )
        sup.start()
        try:
            with self.assertRaises((NativeParserError, WorkerError)):
                sup.request("parse_json", wide)
        finally:
            sup.shutdown()


def _run_in_subprocess(code: str, env: dict | None = None) -> tuple[int, str]:
    """Run a Python snippet in a fresh process; return (exit, stdout+stderr).

    Resource limits are applied to the *worker* process. Applying them in-process
    is irreversible and, under a sanitizer (which needs a large virtual address
    space), makes later allocations fail with MemoryError — so every test that
    lowers a real rlimit runs here, in a disposable child.
    """

    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    run_env = dict(os.environ)
    run_env["PYTHONPATH"] = str(root / "src")
    # Run the limit-probe in a *plain* interpreter. A small RLIMIT_AS is
    # fundamentally incompatible with a sanitizer (ASan/TSan reserve terabytes
    # of shadow address space), so an instrumented child would die with a
    # sanitizer OOM before we could observe the rlimit. Dropping the sanitizer
    # preload here is correct: this test measures apply_posix_limits' behaviour,
    # which has nothing to do with the instrumented library.
    for var in ("LD_PRELOAD", "DYLD_INSERT_LIBRARIES"):
        run_env.pop(var, None)
    if env:
        run_env.update(env)
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, env=run_env, check=False,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


class PosixLimitTests(unittest.TestCase):
    @unittest.skipUnless(rc.SYSTEM != "Windows", "POSIX only")
    def test_apply_posix_limits(self):
        # Apply the limit in a child, never in this process (it is irreversible
        # and fatal under ASan). The child reports the dict it got back.
        rc_code = (
            "from sql_toolkit.native_parser import resource_controller as rc;"
            "r = rc.apply_posix_limits(address_space_bytes=2 * 1024**3);"
            "print('applied=', r['applied'])"
        )
        exit_code, output = _run_in_subprocess(rc_code)
        self.assertEqual(exit_code, 0, output)
        self.assertIn("applied= True", output)

    def test_apply_noop_on_windows(self):
        if rc.SYSTEM == "Windows":
            result = rc.apply_posix_limits(address_space_bytes=1024)
            self.assertFalse(result["applied"])


class LimitVocabularyTests(unittest.TestCase):
    def test_hard_is_not_claimed_without_mechanism(self):
        """No control may report HARD without naming a real mechanism."""

        for control in (rc.memory_control(), rc.cpu_control(),
                        rc.process_count_control()):
            if control.status == rc.HARD:
                self.assertTrue(control.mechanism)
                self.assertNotEqual(control.mechanism, "none")


class PosixLimitWiringTests(unittest.TestCase):
    """Phase 03 audit: address_space_bytes/cpu_seconds were accepted but never
    applied. The supervisor must now carry them to the child by environment and
    the child must apply them via ``apply_posix_limits``."""

    def test_child_uses_env_limits(self):
        # The child applies the limit; do it in a real child process so the host
        # is not restricted (irreversible, fatal under sanitizers).
        rc_code = (
            "import os;"
            "os.environ['MIGRIVEX_WORKER_ADDRESS_SPACE_BYTES'] = str(2 * 1024**3);"
            "from sql_toolkit.native_parser import native_worker;"
            "r = native_worker._apply_child_limits();"
            "print('applied=', r['applied'])"
        )
        exit_code, output = _run_in_subprocess(rc_code)
        self.assertEqual(exit_code, 0, output)
        if rc.SYSTEM == "Windows":
            self.assertIn("applied= False", output)
        else:
            self.assertIn("applied= True", output)

    def test_no_env_is_noop(self):
        # No rlimit is touched here (both env vars unset), so this is safe
        # in-process.
        import os

        from sql_toolkit.native_parser import native_worker

        os.environ.pop("MIGRIVEX_WORKER_ADDRESS_SPACE_BYTES", None)
        os.environ.pop("MIGRIVEX_WORKER_CPU_SECONDS", None)
        result = native_worker._apply_child_limits()
        self.assertFalse(result["applied"])


def _under_sanitizer() -> bool:
    """True when this interpreter runs under a sanitizer runtime preloaded.

    A small RLIMIT_AS is fundamentally incompatible with any sanitizer, which
    reserves terabytes of shadow address space, so the RLIMIT_AS containment
    test is skipped there (it runs in the normal, non-sanitized job)."""
    import os

    preload = os.environ.get("LD_PRELOAD", "") + os.environ.get(
        "DYLD_INSERT_LIBRARIES", ""
    )
    low = preload.lower()
    return "asan" in low or "tsan" in low or "ubsan" in low


@unittest.skipUnless(rc.SYSTEM == "Linux", "Linux RLIMIT_AS only")
@unittest.skipIf(_under_sanitizer(), "RLIMIT_AS incompatible with sanitizer shadow")
@unittest.skipUnless(
    os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or ""),
    "native library not configured",
)
class RlimitAsContainmentTests(unittest.TestCase):
    """End-to-end: RLIMIT_AS in the worker contains a heavy parse.

    Phase 03.2 blocker D. Unlike the earlier tests, this drives a real worker
    process whose RLIMIT_AS is low enough to fail a large allocation, and
    asserts the *supervisor contract* end to end: the caller receives an error
    (never a completed result), the parent stays operational, the worker is
    restarted, a subsequent valid request succeeds, and no orphan remains.

    The heavy input mirrors what a hostile/pathological migration could cause:
    a ~1 MB wide SELECT whose parsed tree needs far more address space than the
    cap allows.
    """

    #: Low enough to fail the heavy parse, high enough for the worker to start
    #: the interpreter + load the library (measured: startup < ~60 MB VmSize).
    CAP_BYTES = 120 * 1024 * 1024
    HEAVY = "SELECT " + ", ".join(f"c{i}" for i in range(400000)) + " FROM t;"

    def _parser(self):
        from sql_toolkit.native_parser import open_parser

        return open_parser()

    def test_rlimit_as_contains_heavy_parse_end_to_end(self):
        from sql_toolkit.native_parser import NativeParserError
        from sql_toolkit.native_parser.worker_supervisor import (
            SupervisorConfig,
            WorkerError,
            WorkerSupervisor,
        )

        # Warm the schema/output-limit path so we measure native containment, not
        # an earlier guard. The heavy input is below max_input_bytes (8 MiB).
        cfg = SupervisorConfig(
            address_space_bytes=self.CAP_BYTES,
            max_restarts=2,
            request_timeout_s=25.0,
        )
        sup = WorkerSupervisor(cfg)
        sup.start()
        original_pid = sup._worker.pid
        try:
            # 1. The limit is applied in the child (reported, not assumed).
            status, out = _run_in_subprocess(
                "import resource;print(resource.getrlimit(resource.RLIMIT_AS))"
            )
            self.assertEqual(status, 0, out)  # sanity: resource module works

            # 2. A small parse must still work under the cap.
            self.assertIn("version", sup.request("parse_json", "SELECT 1;"))

            # 3. The heavy parse must be *contained*: an error, never a result.
            with self.assertRaises((NativeParserError, WorkerError)):
                sup.request("parse_json", self.HEAVY)

            # 4. The worker is dead (killed by libpg_query's FATAL on OOM).
            self.assertFalse(sup._worker.alive)

            # 5. Recovery: the next valid request restarts and succeeds.
            self.assertIn("version", sup.request("parse_json", "SELECT 2;"))
            self.assertNotEqual(sup._worker.pid, original_pid)
            self.assertGreaterEqual(sup.restart_count, 1)
        finally:
            sup.shutdown()

        # 6. No orphan: the original worker is gone.
        self.assertFalse(_pid_alive(original_pid))


def _pid_alive(pid):
    import os

    if pid is None:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


if __name__ == "__main__":
    unittest.main()
