"""Supervisor for native parser worker subprocesses.

Responsibilities:

- Spawn the worker with **no shell** and a minimal, explicit environment.
- Enforce a startup timeout and a per-request timeout.
- Detect crashes (process exit) and unexpected EOF; restart within a bounded
  count.
- Reject replies that violate the protocol (wrong id, malformed JSON).
- Shut down gracefully, then force-kill on timeout. Never leave an orphan.

A worker crash is contained: the supervisor returns an error to the caller and
restarts the worker up to :attr:`SupervisorConfig.max_restarts` times. It never
silently substitutes a result (no pglast fallback).
"""

from __future__ import annotations

import contextlib
import os
import queue
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import worker_protocol as proto
from .native_errors import NativeParserError

#: Environment variables the worker is allowed to see. Everything else is
#: dropped, so credentials or unrelated secrets in the parent environment do not
#: leak into the child. The sanitizer-runtime variables are included so a worker
#: that loads an *instrumented* library can find its ASan/UBSan/TSan runtime
#: (Linux uses LD_PRELOAD; macOS uses DYLD_INSERT_LIBRARIES). They carry library
#: paths only, never secrets, and are inert when unset.
_PASS_ENV = (
    "PATH", "SYSTEMROOT", "SYSTEMDRIVE", "TEMP", "TMP", "PYTHONPATH",
    "MIGRIVEX_PG_QUERY_LIBRARY", "PYTHONHOME", "LD_LIBRARY_PATH",
    "PYTHONIOENCODING",
    # Sanitizer runtimes for instrumented (Phase 03.1) test builds.
    "LD_PRELOAD", "DYLD_INSERT_LIBRARIES",
    "ASAN_OPTIONS", "UBSAN_OPTIONS", "TSAN_OPTIONS",
)


class WorkerError(NativeParserError):
    """A worker could not satisfy a request (crash, timeout, protocol)."""


class WorkerUnavailable(WorkerError):
    """The worker could not be started or restarted within the limit."""


@dataclass(frozen=True)
class SupervisorConfig:
    startup_timeout_s: float = 30.0
    request_timeout_s: float = 15.0
    shutdown_timeout_s: float = 5.0
    max_restarts: int = 3
    library_path: str | None = None
    #: When set on Windows, the worker is placed in a Job Object capped at this
    #: many bytes of committed memory (a hard OS limit).
    memory_limit_bytes: int | None = None
    #: When set on POSIX, RLIMIT_AS is lowered to this value in the child.
    address_space_bytes: int | None = None
    #: When set on POSIX, RLIMIT_CPU is lowered to this many seconds.
    cpu_seconds: int | None = None


def _worker_command() -> list[str]:
    # Launch the module by name so no path is interpolated into a shell.
    # ``-u`` keeps pipes unbuffered; the environment is restricted explicitly in
    # ``_worker_env`` (stronger than ``-I``, which would also drop PYTHONPATH and
    # break importing the package from a source checkout).
    return [sys.executable, "-u", "-m", "sql_toolkit.native_parser.native_worker"]


def _worker_env(library_path: str | None) -> dict[str, str]:
    env = {key: os.environ[key] for key in _PASS_ENV if key in os.environ}
    if library_path is not None:
        env["MIGRIVEX_PG_QUERY_LIBRARY"] = library_path
    # Guarantee the child can import this package even when the parent ran from
    # a source checkout without PYTHONPATH. Prepend the tree that contains
    # ``sql_toolkit`` to whatever PYTHONPATH is inherited.
    import sql_toolkit

    package_root = str(Path(sql_toolkit.__file__).resolve().parent.parent)
    existing = env.get("PYTHONPATH", "")
    parts = [package_root]
    if existing:
        parts.extend(part for part in existing.split(os.pathsep) if part)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    return env


#: Environment variables that carry a resource limit to the child on POSIX. The
#: child applies them at startup (see ``native_worker._apply_child_limits``)
#: rather than via ``preexec_fn``, which is unsafe in a threaded parent.
ENV_ADDRESS_SPACE = "MIGRIVEX_WORKER_ADDRESS_SPACE_BYTES"
ENV_CPU_SECONDS = "MIGRIVEX_WORKER_CPU_SECONDS"


class WorkerHandle:
    """One supervised worker process."""

    def __init__(self, config: SupervisorConfig, cwd: str | None = None):
        self._config = config
        self._cwd = cwd
        self._process: subprocess.Popen | None = None
        self._restarts = 0
        self._job = None

    # -- lifecycle -------------------------------------------------------
    def start(self) -> None:
        env = _worker_env(self._config.library_path)
        # POSIX resource limits are carried to the child by environment (the
        # child applies them before it parses). This is Phase 03's fix for the
        # previously-dead ``address_space_bytes``/``cpu_seconds`` config: they
        # were accepted but never applied anywhere.
        if os.name != "nt":
            if self._config.address_space_bytes is not None:
                env[ENV_ADDRESS_SPACE] = str(self._config.address_space_bytes)
            if self._config.cpu_seconds is not None:
                env[ENV_CPU_SECONDS] = str(self._config.cpu_seconds)
        try:
            self._process = subprocess.Popen(
                _worker_command(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,  # worker diagnostics are discarded
                shell=False,
                env=env,
                cwd=self._cwd,
                bufsize=0,
            )
        except OSError as error:
            raise WorkerUnavailable(f"could not start worker: {error}") from error

        self._job = self._apply_os_limits()

        # Startup handshake: a ping must round-trip within the timeout.
        try:
            self.request("ping", "", timeout=self._config.startup_timeout_s)
        except WorkerError as error:
            self._kill()
            raise WorkerUnavailable(f"worker failed to start: {error}") from error

    def _apply_os_limits(self):
        """Apply a real OS memory/process cap to the child, where supported."""

        if self._process is None:
            return None
        from . import resource_controller as rc

        if rc.SYSTEM == "Windows" and (
            self._config.memory_limit_bytes or self._config.cpu_seconds
        ):
            try:
                # No ActiveProcessLimit here: the worker is a single Python
                # process, and a limit of 1 races with job assignment (the
                # assignment can be charged against the running child). The
                # memory cap plus KILL_ON_JOB_CLOSE are the meaningful controls;
                # orphans are still impossible because closing the job kills it.
                job = rc.WindowsJob(
                    memory_bytes=self._config.memory_limit_bytes,
                    max_processes=0,
                )
                # AssignProcessToJobObject needs a process handle with rights.
                import ctypes

                handle = ctypes.windll.kernel32.OpenProcess(
                    0x1F0FFF, False, self._process.pid
                )
                if handle:
                    try:
                        job.assign(handle)
                    finally:
                        ctypes.windll.kernel32.CloseHandle(handle)
                return job
            except OSError:
                # The cap could not be applied; report it is absent, do not lie.
                return None
        return None

    @property
    def pid(self) -> int | None:
        return self._process.pid if self._process else None

    @property
    def alive(self) -> bool:
        return self._process is not None and self._process.poll() is None

    # -- request/response ------------------------------------------------
    def request(self, operation: str, sql: str, timeout: float | None = None) -> object:
        if self._process is None or self._process.poll() is not None:
            raise WorkerError("worker is not running")

        request_id = uuid.uuid4().hex
        deadline = self._config.request_timeout_s if timeout is None else timeout
        line = proto.encode_request(request_id, operation, sql)

        try:
            self._process.stdin.write(line)
            self._process.stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise WorkerError(f"worker write failed: {error}") from error

        reply = self._read_reply(deadline)
        try:
            payload = proto.decode_reply(reply, request_id)
        except proto.ProtocolError as error:
            # A malformed/empty/mismatched reply is a worker fault. Translate it
            # into WorkerError so callers catching WorkerError see every worker
            # failure; the raw ProtocolError used to escape the supervisor.
            self._kill()
            raise WorkerError(f"worker reply rejected: {error}") from error
        if payload["ok"]:
            return payload["result"]
        error = payload["error"]
        kind = error.get("kind")
        if kind == "parse":
            from .native_errors import NativeParseError

            raise NativeParseError(
                error.get("message", "parse error"),
                int(error.get("cursorpos", 0)),
            )
        raise WorkerError(f"{kind}: {error.get('message', '')}")

    def _read_reply(self, timeout_s: float) -> bytes:
        """Read one framed line with a deadline, without blocking forever.

        Pipes are used without a reader thread here; a blocking readline on a
        hung worker would ignore the timeout. We therefore use a short-lived
        thread and a queue to bound the wait.
        """

        result: queue.Queue = queue.Queue(maxsize=1)

        def read():
            try:
                result.put(self._process.stdout.readline())
            except Exception as error:
                result.put(error)

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            item = result.get(timeout=timeout_s)
        except queue.Empty:
            self._kill()
            raise WorkerError(f"worker timed out after {timeout_s:.1f}s") from None

        if isinstance(item, Exception):
            raise WorkerError(f"worker read failed: {item}") from item
        if not item:
            self._kill()
            raise WorkerError("worker closed the connection (unexpected EOF)")
        return item

    # -- teardown --------------------------------------------------------
    def shutdown(self) -> None:
        if self._process is None:
            return
        try:
            if self._process.poll() is None:
                self.request("shutdown", "", timeout=self._config.shutdown_timeout_s)
        except WorkerError:
            pass
        try:
            self._process.wait(timeout=self._config.shutdown_timeout_s)
        except subprocess.TimeoutExpired:
            self._kill()
        finally:
            self._close_pipes()
            if self._job is not None:
                with contextlib.suppress(OSError):
                    self._job.close()
                self._job = None

    def _kill(self) -> None:
        if self._process is None:
            return
        if self._process.poll() is None:
            with contextlib.suppress(OSError):
                self._process.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            self._process.wait(timeout=5)
        self._close_pipes()
        if self._job is not None:
            with contextlib.suppress(OSError):
                self._job.close()  # kill-on-close reaps the child
            self._job = None

    def _close_pipes(self) -> None:
        if self._process is None:
            return
        for stream in (self._process.stdin, self._process.stdout):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass


class WorkerSupervisor:
    """A supervisor that keeps at most one worker alive and restarts on failure."""

    def __init__(self, config: SupervisorConfig | None = None, cwd: str | None = None):
        self._config = config or SupervisorConfig()
        self._cwd = cwd
        self._worker = WorkerHandle(self._config, cwd=cwd)
        self._lock = threading.Lock()
        self._restarts = 0

    def start(self) -> None:
        self._worker.start()

    def request(self, operation: str, sql: str) -> object:
        """Run one request; restart a dead worker within the restart budget."""

        with self._lock:
            if not self._worker.alive:
                # Restarting counts against the budget, except for the very
                # first start (which ``start()`` performs explicitly). A restart
                # beyond max_restarts must fail honestly, not loop.
                if self._restarts >= self._config.max_restarts:
                    raise WorkerError(
                        "worker is down and restart budget "
                        f"({self._config.max_restarts}) is exhausted"
                    )
                self._restarts += 1
                self._restart()
            try:
                return self._worker.request(operation, sql)
            except WorkerError as error:
                # A crash/EOF/timeout may have killed the worker; try one
                # controlled restart, then give up honestly.
                if not self._worker.alive and self._restarts < self._config.max_restarts:
                    self._restarts += 1
                    self._restart()
                    return self._worker.request(operation, sql)
                raise WorkerError(str(error)) from error

    def _restart(self) -> None:
        if self._worker.alive:
            self._worker.shutdown()
        self._worker = WorkerHandle(self._config, cwd=self._cwd)
        self._worker.start()

    def shutdown(self) -> None:
        with self._lock:
            self._worker.shutdown()

    @property
    def restart_count(self) -> int:
        return self._restarts

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.shutdown()


__all__ = [
    "SupervisorConfig",
    "WorkerError",
    "WorkerHandle",
    "WorkerSupervisor",
    "WorkerUnavailable",
]
