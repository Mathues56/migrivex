"""Platform resource controls for worker subprocesses.

This module implements *real* enforcement where the OS provides it, and says so
honestly where it does not. It distinguishes:

- **Hard limit** — enforced by the OS; exceeding it fails/kills.
- **Soft limit** — advisory or best-effort.
- **Observed usage** — measured, not enforced.
- **Unsupported** — not available on this platform.

Platform reality (verified, not assumed):

- **Windows:** a Job Object can cap committed memory and active processes and
  guarantees children die with the job. This is a *hard* limit when the job is
  assigned before the child does heavy work.
- **Linux:** ``RLIMIT_AS`` (address space), ``RLIMIT_CPU`` (CPU seconds) are hard
  when lowered below the current usage. cgroups are *not* used here (they need
  privileges/authorization).
- **macOS:** ``RLIMIT_AS``/``RLIMIT_CPU`` exist but their effect differs from
  Linux; treated as best-effort.

None of this makes an in-process parse safe; it bounds a *worker process*. The
supervisor still handles crashes.
"""

from __future__ import annotations

import platform
import sys
from dataclasses import dataclass

SYSTEM = platform.system()

#: Status vocabulary for a control on this platform.
HARD = "hard"
SOFT = "soft"
OBSERVED = "observed"
UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class MemoryControl:
    """What memory control is available, and whether it is hard."""

    available: bool
    status: str
    mechanism: str
    detail: str = ""


def memory_control() -> MemoryControl:
    if SYSTEM == "Windows":
        return MemoryControl(
            available=True,
            status=HARD,
            mechanism="Job Object (JOB_OBJECT_LIMIT_PROCESS_MEMORY)",
            detail="Caps committed process memory; children die with the job.",
        )
    if SYSTEM == "Linux":
        return MemoryControl(
            available=True,
            status=HARD,
            mechanism="RLIMIT_AS",
            detail="Caps address space; hard once lowered.",
        )
    if SYSTEM == "Darwin":
        return MemoryControl(
            available=True,
            status=SOFT,
            mechanism="RLIMIT_AS",
            detail="Exists, but macOS does not enforce it as strictly as Linux.",
        )
    return MemoryControl(
        available=False, status=UNSUPPORTED, mechanism="none",
        detail=f"no known memory control on {SYSTEM}",
    )


def cpu_control() -> MemoryControl:
    if SYSTEM == "Linux":
        return MemoryControl(True, HARD, "RLIMIT_CPU", "CPU seconds limit.")
    if SYSTEM == "Darwin":
        return MemoryControl(True, SOFT, "RLIMIT_CPU", "Best-effort.")
    if SYSTEM == "Windows":
        return MemoryControl(
            True, SOFT, "Job Object CPU rate control",
            "CPU rate limiting exists but is coarse; not a wall-clock cap.",
        )
    return MemoryControl(False, UNSUPPORTED, "none", "")


def process_count_control() -> MemoryControl:
    if SYSTEM == "Windows":
        return MemoryControl(
            True, HARD, "JOBOBJECT_BASIC_LIMIT_INFORMATION.ActiveProcessLimit",
            "Caps child processes; job kill-on-close prevents orphans.",
        )
    if SYSTEM == "Linux":
        return MemoryControl(
            True, SOFT, "RLIMIT_NPROC",
            "Caps processes per real user; not per-tree. Best-effort."
        )
    return MemoryControl(False, UNSUPPORTED, "none", "")


def apply_posix_limits(
    address_space_bytes: int | None = None, cpu_seconds: int | None = None
) -> dict:
    """Lower RLIMIT_AS / RLIMIT_CPU in the *current* process (called in the child).

    Returns a dict of what was applied. Only meaningful on POSIX; a no-op on
    Windows (returns ``{"applied": False}``).
    """

    if SYSTEM == "Windows":
        return {"applied": False, "reason": "POSIX limits not applicable"}
    try:
        import resource
    except ImportError:
        return {"applied": False, "reason": "resource module unavailable"}

    applied = {}
    if address_space_bytes is not None:
        try:
            resource.setrlimit(
                resource.RLIMIT_AS, (address_space_bytes, address_space_bytes)
            )
            applied["RLIMIT_AS"] = address_space_bytes
        except (ValueError, OSError) as error:
            applied["RLIMIT_AS"] = f"failed: {error}"
    if cpu_seconds is not None:
        try:
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
            applied["RLIMIT_CPU"] = cpu_seconds
        except (ValueError, OSError) as error:
            applied["RLIMIT_CPU"] = f"failed: {error}"
    return {"applied": True, "limits": applied}


class WindowsJob:
    """A Windows Job Object that hard-caps memory/processes and kills on close.

    Only constructed on Windows. Growth is deliberately conservative: if any
    Win32 call fails we raise, so the caller knows the cap was not applied rather
    than assuming it was.
    """

    def __init__(self, memory_bytes: int | None = None, max_processes: int = 0):
        if SYSTEM != "Windows":
            raise OSError("WindowsJob is only available on Windows")
        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._handle = self._kernel32.CreateJobObjectW(None, None)
        if not self._handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
        JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
        JobObjectExtendedLimitInformation = 9

        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if memory_bytes:
            info.ProcessMemoryLimit = memory_bytes
            info.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_PROCESS_MEMORY
        if max_processes:
            info.BasicLimitInformation.ActiveProcessLimit = max_processes
            info.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_ACTIVE_PROCESS

        ok = self._kernel32.SetInformationJobObject(
            self._handle,
            JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            ctypes.set_last_error(0)
            raise OSError("SetInformationJobObject failed")

    def assign(self, process_handle: int) -> None:
        if not self._kernel32.AssignProcessToJobObject(self._handle, process_handle):
            raise OSError("AssignProcessToJobObject failed")

    def close(self) -> None:
        if self._handle:
            self._kernel32.CloseHandle(self._handle)
            self._handle = None


def describe_controls() -> dict:
    """Return the platform control matrix for documentation and tests."""

    mem = memory_control()
    cpu = cpu_control()
    procs = process_count_control()
    return {
        "system": SYSTEM,
        "memory": {"status": mem.status, "mechanism": mem.mechanism,
                   "detail": mem.detail},
        "cpu": {"status": cpu.status, "mechanism": cpu.mechanism},
        "processes": {"status": procs.status, "mechanism": procs.mechanism},
        "python": sys.version.split()[0],
    }


__all__ = [
    "HARD",
    "OBSERVED",
    "SOFT",
    "SYSTEM",
    "UNSUPPORTED",
    "MemoryControl",
    "WindowsJob",
    "apply_posix_limits",
    "cpu_control",
    "describe_controls",
    "memory_control",
    "process_count_control",
]
