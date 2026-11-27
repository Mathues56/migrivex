"""Packaging, path isolation and runtime-directory tests."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit import paths, project


class RuntimeDirectoryTests(unittest.TestCase):
    """Cache and memory must never resolve inside the package tree."""

    def test_default_root_is_not_package_dir(self):

        package_root = Path(paths.__file__).resolve().parent
        root = paths.data_root().resolve()

        self.assertFalse(
            str(root).startswith(str(package_root)),
            "runtime data must not live inside the installed package",
        )

    def test_override_is_honoured(self):

        with tempfile.TemporaryDirectory() as directory:

            previous = os.environ.get("MIGRIVEX_DATA_DIR")
            os.environ["MIGRIVEX_DATA_DIR"] = directory
            try:
                self.assertEqual(
                    paths.data_root(),
                    Path(directory),
                )
                self.assertEqual(
                    paths.cache_directory(),
                    Path(directory) / "cache",
                )
                self.assertEqual(
                    paths.memory_path(),
                    Path(directory) / "memory" / "error-memory.sqlite3",
                )
            finally:
                if previous is None:
                    os.environ.pop("MIGRIVEX_DATA_DIR", None)
                else:
                    os.environ["MIGRIVEX_DATA_DIR"] = previous

    def test_root_ends_with_application(self):

        self.assertEqual(paths.data_root().name, "migrivex")


class ProjectIsolationTests(unittest.TestCase):
    """Paths outside the project must be refused, including via symlinks."""

    def setUp(self):

        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.base = base
        (base / "proj" / "migrations").mkdir(parents=True)
        (base / "outside").mkdir()
        (base / "proj" / "migrations" / "0001.sql").write_text(
            "CREATE TABLE public.t (id int);\n", encoding="utf-8"
        )
        self.outside_file = base / "outside" / "evil.sql"
        self.outside_file.write_text(
            "DROP TABLE public.secret;\n", encoding="utf-8"
        )
        self.project = base / "proj"

    def tearDown(self):
        self._tmp.cleanup()

    def test_traversal_is_rejected(self):

        with self.assertRaises(ValueError):
            project.resolve_project(
                self.project, "../outside/evil.sql"
            )

    def test_absolute_outside_rejected(self):

        with self.assertRaises(ValueError):
            project.resolve_project(
                self.project, str(self.outside_file)
            )

    def test_symlink_escape_is_skipped(self):

        link = self.project / "migrations" / "link.sql"

        try:
            os.symlink(self.outside_file, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation not permitted")

        _, _, files, _, skipped = project.resolve_project(self.project)

        names = {f.name for f in files}
        self.assertNotIn("link.sql", names)
        self.assertIn("0001.sql", names)
        self.assertGreaterEqual(skipped, 1)


class CliPackageInvocationTests(unittest.TestCase):
    """The unified CLI must delegate through the installed package."""

    def test_selftest_runs_from_source(self):

        root = Path(__file__).resolve().parents[1]
        process = subprocess.run(
            [sys.executable, "-m", "sql_toolkit", "selftest"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=300,
            env={**os.environ, "PYTHONPATH": str(root / "src")},
            check=False,
        )

        self.assertEqual(process.returncode, 0)
        self.assertIn('"tests_passed"', process.stdout)


if __name__ == "__main__":
    unittest.main()
