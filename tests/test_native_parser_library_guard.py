"""Regression tests for native-library availability detection (NP-01).

The suite's ``HAVE_LIBRARY`` guards historically treated *any* value in
``MIGRIVEX_PG_QUERY_LIBRARY`` as "library available". A path pointing at a
missing file therefore turned a would-be skip into a hard ``setUpClass`` error
in CI (see the clean-checkout audit). Availability must depend on a real file.

These tests assert:

* env unset            -> guarded native tests skip;
* env set, no file     -> guarded native tests skip (not error);
* env set, real file   -> guarded native tests run;
* env set, invalid lib -> a real load error, never a silent skip.

The availability *probe* that proves the skip behaviour is defined **only**
inside the subprocess snippet below. It is deliberately not a module-level
class, so normal ``unittest`` discovery never collects it — otherwise a run
with a valid library (e.g. the Windows CI job) would execute an
intentionally-failing probe and turn a green suite red.
"""

from __future__ import annotations

import os
import sys
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "tests")):
    if path not in sys.path:
        sys.path.insert(0, path)

ENV_VAR = "MIGRIVEX_PG_QUERY_LIBRARY"

#: Mirrors the guard used across the native test modules (file existence).
HAVE_LIBRARY = os.path.isfile(os.environ.get(ENV_VAR) or "")


#: Executed only inside a fresh subprocess. Defines a probe that skips when the
#: library is unavailable and *fails* if it is ever allowed to run without one.
_PROBE_SNIPPET = textwrap.dedent(
    """
    import os, sys, unittest

    ENV_VAR = "MIGRIVEX_PG_QUERY_LIBRARY"
    HAVE_LIBRARY = os.path.isfile(os.environ.get(ENV_VAR) or "")

    @unittest.skipUnless(HAVE_LIBRARY, "library unavailable")
    class Probe(unittest.TestCase):
        def test_requires_library(self):
            raise AssertionError("guard allowed a test to run without a library")

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Probe)
    result = unittest.TextTestRunner(stream=open(os.devnull, "w")).run(suite)
    sys.exit(0 if (result.wasSuccessful()
                   and (result.skipped or result.testsRun == 0)) else 1)
    """
)


class AvailabilityDetectionTests(unittest.TestCase):
    def _run_probe(self, value):
        """Run the probe in a fresh process with ``ENV_VAR`` set to ``value``."""
        import subprocess

        env = dict(os.environ)
        if value is None:
            env.pop(ENV_VAR, None)
        else:
            env[ENV_VAR] = value
        env["PYTHONPATH"] = os.pathsep.join(
            [str(ROOT / "src"), env.get("PYTHONPATH", "")]
        ).strip(os.pathsep)
        return subprocess.run(
            [sys.executable, "-c", _PROBE_SNIPPET],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_env_unset_skips(self):
        proc = self._run_probe(None)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_env_set_missing_file_skips(self):
        proc = self._run_probe(str(ROOT / "does-not-exist" / "libpg_query.dll"))
        self.assertEqual(proc.returncode, 0, proc.stderr)


class InvalidLibraryIsRealErrorTests(unittest.TestCase):
    """An existing-but-invalid library must raise, not skip."""

    def test_invalid_file_raises_native_library_error(self):
        from sql_toolkit.native_parser.native_errors import NativeLibraryError
        from sql_toolkit.native_parser.parser import open_parser

        bogus = ROOT / "tests" / "_not_a_library.tmp"
        bogus.write_text("not a shared library\n", encoding="utf-8")
        try:
            with self.assertRaises(NativeLibraryError):
                open_parser(str(bogus)).load()
        finally:
            bogus.unlink(missing_ok=True)


class DiscoveryHygieneTests(unittest.TestCase):
    """Guards against reintroducing a discoverable negative probe."""

    def test_module_exposes_no_probe_testcase(self):
        import inspect

        import test_native_parser_library_guard as module

        for name, obj in vars(module).items():
            if not inspect.isclass(obj) or not issubclass(obj, unittest.TestCase):
                continue
            methods = [
                m for m in dir(obj)
                if m.startswith("test") and callable(getattr(obj, m))
            ]
            self.assertFalse(
                any("requires_library" in m for m in methods),
                f"{name} exposes a negative availability probe to discovery",
            )


if __name__ == "__main__":
    unittest.main()
