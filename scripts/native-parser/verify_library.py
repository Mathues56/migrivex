"""Verify the identity and instrumentation of a libpg_query build.

Standard library only. Used by the Phase 03.1 CI matrix to prove that the library
the tests actually load is (a) the expected libpg_query/PostgreSQL version and
(b) compiled with the sanitizer the job claims. It never trusts a filename.

Usage:
    python scripts/native-parser/verify_library.py <path-to-lib> [--expect asan|ubsan|tsan|plain]

Exit code 0 on success, 1 on any mismatch, 2 on usage error.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import platform
import struct
import sys
from pathlib import Path


def _load_version_direct(lib_path: Path) -> int:
    """Load in this process. Works for plain/static libs; raises OSError for an
    instrumented lib with no runtime preloaded (caller falls back)."""

    class PgQueryError(ctypes.Structure):
        _fields_ = [
            ("message", ctypes.c_char_p),
            ("funcname", ctypes.c_char_p),
            ("filename", ctypes.c_char_p),
            ("lineno", ctypes.c_int),
            ("cursorpos", ctypes.c_int),
            ("context", ctypes.c_char_p),
        ]

    class PgQueryParseResult(ctypes.Structure):
        _fields_ = [
            ("parse_tree", ctypes.c_char_p),
            ("stderr_buffer", ctypes.c_char_p),
            ("error", ctypes.POINTER(PgQueryError)),
        ]

    lib = ctypes.CDLL(str(lib_path))
    lib.pg_query_parse.argtypes = [ctypes.c_char_p]
    lib.pg_query_parse.restype = PgQueryParseResult
    lib.pg_query_free_parse_result.argtypes = [PgQueryParseResult]
    lib.pg_query_free_parse_result.restype = None
    result = lib.pg_query_parse(b"")
    try:
        if result.error:
            return -1
        text = (result.parse_tree or b"{}").decode("utf-8")
    finally:
        lib.pg_query_free_parse_result(result)
    return int(json.loads(text).get("version", -1))


def _version_via_runtime(lib_path: Path, sanitizer: str) -> int | None:
    """Run the version probe in a subprocess that preloads the sanitizer runtime.

    Returns the version, -1, or ``None`` if the runtime could not be located.
    """

    import os
    import shutil
    import subprocess
    import tempfile

    cc = os.environ.get("CC", "clang")
    if not shutil.which(cc):
        cc = "cc"
    if not shutil.which(cc):
        return None
    name = {
        "asan": "libclang_rt.asan",
        "ubsan": "libclang_rt.ubsan_standalone",
        "tsan": "libclang_rt.tsan",
    }.get(sanitizer)
    if not name:
        return None

    runtime = ""
    for suffix in ("-x86_64.so", "-aarch64.so", ".so"):
        # Use the '=' form: clang rejects the two-token '-print-file-name X'.
        out = subprocess.run(
            [cc, f"-print-file-name={name}{suffix}"],
            capture_output=True, text=True, check=False,
        ).stdout.strip()
        if out and Path(out).is_file():
            runtime = out
            break
    if not runtime:
        return None

    here = str(Path(__file__).resolve().parent)
    target = str(lib_path)
    code = (
        f"import sys; from pathlib import Path; "
        f"sys.path.insert(0, {here!r}); "
        f"import verify_library as v; "
        f"print(v._load_version_direct(Path({target!r})))"
    )
    env = dict(os.environ)
    env["LD_PRELOAD"] = runtime
    env["ASAN_OPTIONS"] = env.get("ASAN_OPTIONS", "detect_leaks=0")
    env["UBSAN_OPTIONS"] = env.get("UBSAN_OPTIONS", "halt_on_error=1")
    with tempfile.NamedTemporaryFile("w", suffix=".out", delete=False) as handle:
        out_path = handle.name
    try:
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True, text=True, env=env, check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return int(proc.stdout.strip().splitlines()[-1])
        return None
    finally:
        Path(out_path).unlink(missing_ok=True)



def _sanitizer_runtime(lib_path: Path) -> list[str]:
    """Return the dynamic sanitizer dependencies the loader reports.

    Uses ``ldd`` on Linux and ``otool -L`` on macOS; returns [] if unavailable.
    This reads the *loader's* view, which is what actually decides whether the
    sanitizer is active at runtime.
    """

    import shutil
    import subprocess

    names: list[str] = []
    system = platform.system()
    if system == "Linux" and shutil.which("ldd"):
        out = subprocess.run(
            ["ldd", str(lib_path)], capture_output=True, text=True, check=False
        ).stdout
        for line in out.splitlines():
            low = line.lower()
            if "asan" in low or "ubsan" in low or "tsan" in low:
                names.append(line.strip())
    elif system == "Darwin" and shutil.which("otool"):
        out = subprocess.run(
            ["otool", "-L", str(lib_path)], capture_output=True, text=True, check=False
        ).stdout
        for line in out.splitlines()[1:]:
            low = line.lower()
            if "asan" in low or "ubsan" in low or "tsan" in low:
                names.append(line.strip())
    return names


def _symbol_scan(lib_path: Path) -> dict[str, int]:
    """Count sanitizer instrumentation symbols present in the binary."""

    import shutil
    import subprocess

    counts = {"asan": 0, "ubsan": 0, "tsan": 0}
    if not shutil.which("nm"):
        return counts
    out = subprocess.run(
        ["nm", "-D", str(lib_path)], capture_output=True, text=True, check=False
    )
    text = out.stdout or ""
    if not text.strip():
        # static/macOS: plain nm
        out = subprocess.run(
            ["nm", str(lib_path)], capture_output=True, text=True, check=False
        )
        text = out.stdout or ""
    counts["asan"] = text.count("__asan_")
    counts["ubsan"] = text.count("__ubsan_")
    counts["tsan"] = text.count("__tsan_")
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("library", type=Path)
    parser.add_argument(
        "--expect", default=None, choices=["asan", "ubsan", "tsan", "plain"]
    )
    args = parser.parse_args(argv)

    lib_path: Path = args.library
    problems: list[str] = []
    if not lib_path.is_file():
        print(f"FAIL: library not found at {lib_path}")
        return 1

    report: dict[str, object] = {
        "library": str(lib_path),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "pointer_size": struct.calcsize("P"),
        "size_bytes": lib_path.stat().st_size,
    }

    version_num = None
    try:
        version_num = _load_version_direct(lib_path)
    except OSError:
        # Instrumented lib without a preloaded runtime: retry in a subprocess
        # that preloads it. This keeps verification working for sanitizer builds.
        expected = args.expect if args.expect and args.expect != "plain" else "asan"
        version_num = _version_via_runtime(lib_path, expected)
        if version_num is None and args.expect == "tsan":
            # TSan does not support dlopen'ing a TSan-instrumented library into a
            # non-TSan process (it aborts). For TSan the version is verified by
            # the C harness build instead, so a dlopen failure here is expected;
            # the symbol check below still proves instrumentation is present.
            report["version_probe"] = "skipped (TSan dlopen unsupported)"
        elif version_num is None:
            problems.append(
                "could not load the library to read its grammar version "
                "(instrumented build requires its sanitizer runtime)"
            )
    report["pg_version_num"] = version_num
    if version_num is not None and version_num != 170007:
        problems.append(
            f"grammar version {version_num} != expected 170007 (PostgreSQL 17.7)"
        )

    symbols = _symbol_scan(lib_path)
    runtime = _sanitizer_runtime(lib_path)
    report["sanitizer_symbols"] = symbols
    report["sanitizer_runtime"] = runtime

    if args.expect and args.expect != "plain":
        instrumented = symbols.get(args.expect, 0) > 0 or any(
            args.expect in line.lower() for line in runtime
        )
        report["expected_sanitizer"] = args.expect
        report["instrumented"] = instrumented
        if not instrumented:
            problems.append(
                f"expected {args.expect} instrumentation, found none "
                f"(symbols={symbols}, runtime={runtime})"
            )

    print(json.dumps(report, indent=2))
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}", file=sys.stderr)
        return 1
    print("OK: library identity verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
