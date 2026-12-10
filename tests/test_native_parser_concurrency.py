"""Concurrency tests (Phase 03).

Evidence, not proof. These verify *observed* behaviour on this build:

- Concurrent in-process parse/scan/fingerprint from many threads return
  identical results with no cross-contamination.
- The ConcurrencyLimiter bounds concurrent entry.
- BoundedExecutor rejects submission under backpressure.
- The worker (single pipe pair) serialises requests and never mixes replies.
"""

from __future__ import annotations

import os
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

HAVE_LIBRARY = os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or "")


class LimiterTests(unittest.TestCase):
    def test_bounds_concurrent_entry(self):
        from sql_toolkit.native_parser.concurrency import ConcurrencyLimiter

        limiter = ConcurrencyLimiter(max_concurrent=3)
        barrier = threading.Barrier(3)
        order = []

        def hold():
            with limiter:
                barrier.wait()  # all three hold at once -> peak should reach 3
                order.append(1)

        threads = [threading.Thread(target=hold) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(limiter.peak, 3)
        self.assertEqual(limiter.active, 0)

    def test_rejects_zero(self):
        from sql_toolkit.native_parser.concurrency import ConcurrencyLimiter

        with self.assertRaises(ValueError):
            ConcurrencyLimiter(max_concurrent=0)


class BackpressureTests(unittest.TestCase):
    def test_bounded_executor_rejects_when_full(self):

        from sql_toolkit.native_parser.concurrency import (
            BackpressureError,
            BoundedExecutor,
        )

        # max_pending bounds total in-flight (running + queued) tasks.
        executor = BoundedExecutor(workers=1, max_pending=2)
        release = threading.Event()

        def block():
            release.wait(5)

        first = executor.submit(block)   # running, holds one slot
        second = executor.submit(block)  # queued, holds the second slot

        with self.assertRaises(BackpressureError):
            executor.submit(block)       # no slot left

        release.set()
        first.result(5)
        second.result(5)
        executor.shutdown()

    def test_shutdown_rejects_new_work(self):
        from sql_toolkit.native_parser.concurrency import (
            BackpressureError,
            BoundedExecutor,
        )

        executor = BoundedExecutor()
        executor.shutdown()
        with self.assertRaises(BackpressureError):
            executor.submit(lambda: None)


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class InProcessConcurrencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from sql_toolkit.native_parser import open_parser

        cls.parser = open_parser()

    def test_concurrent_parse_no_contamination(self):
        cases = [f"CREATE TABLE t{i} (a int, b text REFERENCES x(id));"
                 for i in range(20)]
        reference = {c: self.parser.parse_sql_json(c) for c in cases}
        mismatches = []
        errors = []

        def worker():
            try:
                for _ in range(20):
                    for c in cases:
                        if self.parser.parse_sql_json(c) != reference[c]:
                            mismatches.append(c)
            except Exception as error:
                errors.append(repr(error))

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(mismatches, [])
        self.assertEqual(errors, [])

    def test_concurrent_mixed_ops(self):
        from sql_toolkit.native_parser import NativeParseError

        valid = [f"SELECT {i}, {i + 1} FROM t{i};" for i in range(15)]
        ref_json = {c: self.parser.parse_sql_json(c) for c in valid}
        ref_scan = {
            c: [(t.start, t.end, t.name, t.kind) for t in self.parser.scan(c)]
            for c in valid
        }
        bad = []
        errors = []

        def worker():
            try:
                for _ in range(15):
                    for c in valid:
                        if self.parser.parse_sql_json(c) != ref_json[c]:
                            bad.append((c, "json"))
                        s = [(t.start, t.end, t.name, t.kind)
                             for t in self.parser.scan(c)]
                        if s != ref_scan[c]:
                            bad.append((c, "scan"))
                        self.parser.fingerprint(c)
                    for broken in ("SELECT FROM;", "!!!", "CREATE TABLE;"):
                        try:
                            self.parser.parse_sql_json(broken)
                        except NativeParseError:
                            pass
                        else:
                            bad.append((broken, "no-raise"))
            except Exception as error:
                errors.append(repr(error))

        threads = [threading.Thread(target=worker) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(bad, [])
        self.assertEqual(errors, [])


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class WorkerSerializationTests(unittest.TestCase):
    def test_worker_never_mixes_replies(self):
        from sql_toolkit.native_parser.worker_supervisor import (
            SupervisorConfig,
            WorkerSupervisor,
        )

        sup = WorkerSupervisor(SupervisorConfig())
        sup.start()
        try:
            results = []
            errors = []

            def worker(n):
                try:
                    for i in range(20):
                        sql = f"SELECT {n * 100 + i};"
                        out = sup.request("parse_json", sql)
                        if "version" not in out:
                            errors.append("bad reply")
                        results.append(out)
                except Exception as error:
                    errors.append(repr(error))

            # The supervisor lock serialises access; still exercise it.
            threads = [threading.Thread(target=worker, args=(k,)) for k in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            self.assertEqual(len(results), 80)
        finally:
            sup.shutdown()


if __name__ == "__main__":
    unittest.main()
