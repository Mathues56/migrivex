"""Regression tests for the POSIX instrumented-build shell script.

These prove the output-path handling of ``scripts/native-parser/
build_instrumented.sh``: the script ``cd``s into a throwaway copy of the source
tree, so a *relative* ``OUTDIR`` used to stop resolving for the build log and
the final artifact. That surfaced in CI as
``tee: .../build.<variant>.log: No such file or directory`` followed by exit 1.

The script is POSIX-only (Linux/macOS), so these tests skip elsewhere. They do
not need a real compiler, sanitizer runtime or prebuilt library: a fake
``make``/``clang``/``python3`` on PATH stands in for the toolchain, so the tests
exercise the script's own path logic rather than a native build.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "native-parser" / "build_instrumented.sh"

POSIX = sys.platform in ("linux", "darwin") and shutil.which("bash") is not None


def _write_stub(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@unittest.skipUnless(POSIX, "POSIX build script (Linux/macOS + bash) only")
class BuildScriptOutputPathTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.cwd = self.base / "run"
        self.cwd.mkdir()
        # Fake toolchain. clang mimics the flags the script passes and writes an
        # (empty) shared object; make "compiles" one object; python3 stands in
        # for verify_library.py and succeeds.
        _write_stub(self.bin / "clang", _CLANG_OK)
        _write_stub(self.bin / "make", _MAKE_OK)
        _write_stub(self.bin / "python3", _PY_OK)

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, outdir: str, extra: dict | None = None) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["PATH"] = str(self.bin) + os.pathsep + env.get("PATH", "")
        env.pop("CC", None)
        if extra:
            env.update(extra)
        return subprocess.run(
            ["bash", str(SCRIPT), "plain", outdir],
            cwd=str(self.cwd),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def _artifacts(self, directory: Path) -> list[Path]:
        return sorted(directory.glob("libpg_query.plain.*"))

    def test_relative_outdir_builds_and_writes_log(self):
        proc = self._run("rel/out")
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        out = self.cwd / "rel" / "out"
        self.assertEqual(len(self._artifacts(out)), 1)
        log = out / "build.plain.log"
        self.assertTrue(log.is_file())
        self.assertGreater(log.stat().st_size, 0)
        self.assertNotIn("No such file", proc.stdout + proc.stderr)

    def test_nested_relative_outdir_builds(self):
        proc = self._run("a/b/c/out")
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        out = self.cwd / "a" / "b" / "c" / "out"
        self.assertEqual(len(self._artifacts(out)), 1)
        self.assertTrue((out / "build.plain.log").is_file())

    def test_absolute_outdir_builds(self):
        out = self.base / "abs"
        proc = self._run(str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertEqual(len(self._artifacts(out)), 1)
        self.assertTrue((out / "build.plain.log").is_file())

    def test_outdir_with_spaces_builds(self):
        proc = self._run("dir with spaces/out here")
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        out = self.cwd / "dir with spaces" / "out here"
        self.assertEqual(len(self._artifacts(out)), 1)
        self.assertTrue((out / "build.plain.log").is_file())

    def test_compile_failure_returns_nonzero(self):
        _write_stub(self.bin / "make", _MAKE_FAIL)
        proc = self._run("failbuild")
        self.assertNotEqual(proc.returncode, 0, proc.stdout)

    def test_verify_failure_returns_nonzero(self):
        _write_stub(self.bin / "python3", _PY_FAIL)
        proc = self._run("failverify")
        self.assertNotEqual(proc.returncode, 0, proc.stdout)


_CLANG_OK = """#!/usr/bin/env bash
case "$1" in
  --version) echo "clang stub"; exit 0 ;;
  -print-file-name=*) echo "libstub.so"; exit 0 ;;
esac
out=""; prev=""
for a in "$@"; do [ "$prev" = "-o" ] && out="$a"; prev="$a"; done
[ -n "$out" ] && : > "$out"
exit 0
"""

_MAKE_OK = """#!/usr/bin/env bash
: > obj_stub.o
exit 0
"""

_MAKE_FAIL = """#!/usr/bin/env bash
echo "compile error" >&2
exit 1
"""

_PY_OK = """#!/usr/bin/env bash
exit 0
"""

_PY_FAIL = """#!/usr/bin/env bash
echo "FAIL: verify" >&2
exit 1
"""


if __name__ == "__main__":
    unittest.main()
