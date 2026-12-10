"""Execution model: choose in-process or isolated parsing.

Phase 03 architecture decision (see ``docs/native-parser/SAFETY_ARCHITECTURE.md``):

- **In-process** (:class:`InProcessExecutor`) — fastest, no isolation. A native
  crash kills the caller. Appropriate for batch tools and tests, where the
  process is disposable.
- **Isolated** (:class:`IsolatedExecutor`) — a supervised worker subprocess.
  A native crash is contained; the supervisor restarts the worker. This is the
  default for a long-lived host such as the MCP server.

The class names and the decision are documented; the benchmarks that justify it
are in ``docs/native-parser/BENCHMARK_RESULTS.json`` (extended in Phase 03).

Neither executor falls back to pglast. A failure is reported as a failure.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from .native_errors import NativeParserError
from .worker_supervisor import SupervisorConfig, WorkerSupervisor


@dataclass
class ExecutorStats:
    requests: int = 0
    failures: int = 0
    total_ms: float = 0.0
    max_ms: float = 0.0
    restarts: int = 0

    def observe(self, elapsed_ms: float, ok: bool) -> None:
        self.requests += 1
        self.total_ms += elapsed_ms
        self.max_ms = max(self.max_ms, elapsed_ms)
        if not ok:
            self.failures += 1

    @property
    def mean_ms(self) -> float:
        return self.total_ms / self.requests if self.requests else 0.0


class InProcessExecutor:
    """Direct native calls in the caller's process. No isolation."""

    name = "in-process"

    def __init__(self, parser=None):
        if parser is None:
            from .parser import open_parser

            parser = open_parser()
        self._parser = parser
        self.stats = ExecutorStats()

    @property
    def parser(self):
        return self._parser

    def request(self, operation: str, sql: str):
        start = time.perf_counter()
        ok = False
        try:
            result = _run_in_process(self._parser, operation, sql)
            ok = True
            return result
        finally:
            self.stats.observe((time.perf_counter() - start) * 1000.0, ok)

    def alive(self) -> bool:
        return True

    def shutdown(self) -> None:
        pass


class IsolatedExecutor:
    """Parsing in a supervised worker subprocess. Crash-contained."""

    name = "isolated"

    def __init__(self, config: SupervisorConfig | None = None, cwd: str | None = None):
        self._supervisor = WorkerSupervisor(config, cwd=cwd)
        self.stats = ExecutorStats()
        self._started = False

    def start(self) -> None:
        if not self._started:
            self._supervisor.start()
            self._started = True

    def request(self, operation: str, sql: str):
        if not self._started:
            self.start()
        start = time.perf_counter()
        ok = False
        try:
            result = self._supervisor.request(operation, sql)
            ok = True
            return result
        finally:
            self.stats.restarts = self._supervisor.restart_count
            self.stats.observe((time.perf_counter() - start) * 1000.0, ok)

    def alive(self) -> bool:
        return self._supervisor._worker.alive

    def shutdown(self) -> None:
        if self._started:
            self._supervisor.shutdown()
            self._started = False

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.shutdown()
        return False


def _run_in_process(parser, operation: str, sql: str):
    if operation == "parse_json":
        return parser.parse_sql_json(sql)
    if operation == "parse_ast":
        tree = parser.parse_sql(sql)
        from .native_worker import _summarise_ast

        return _summarise_ast(tree)
    if operation == "scan":
        from .native_worker import _token_dict

        return [_token_dict(t) for t in parser.scan(sql)]
    if operation == "split":
        return list(parser.split(sql))
    if operation == "fingerprint":
        return parser.fingerprint(sql)
    if operation == "is_utility":
        return parser.is_utility_stmt(sql)
    if operation == "ping":
        return {"pong": True}
    raise NativeParserError(f"operation {operation!r} not supported")


__all__ = [
    "ExecutorStats",
    "InProcessExecutor",
    "IsolatedExecutor",
]
