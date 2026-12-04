"""Tests for configuration consumption (Developer CLI, Phase 02).

Covers ``migrivex config`` (validation reporting, exit codes, JSON), the
``--project``/``--migrations`` defaulting that makes ``migrivex.json`` real,
and the safety rules: an explicit flag always wins, a config is only read from
the current directory, and an invalid config is reported, never trusted.

Every test runs offline against temporary directories.
"""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.developer.commands import (
    EXIT_FAIL,
    EXIT_OK,
    EXIT_WARNING,
    config_main,
)
from sql_toolkit.developer.config_resolution import (
    MIGRATIONS_COMMANDS,
    PROJECT_COMMANDS,
    apply_project_defaults,
    config_note,
    inspect_config,
)
from sql_toolkit.developer.configuration import CONFIG_NAME
from sql_toolkit.developer.model import DevError


def write_config(root, *, directories=("migrations",), kind="postgres",
                 version=1, raw=None):
    text = raw if raw is not None else json.dumps({
        "schema_version": version,
        "project_kind": kind,
        "migration_directories": list(directories),
    })

    (Path(root) / CONFIG_NAME).write_text(text, encoding="utf-8")


class ProjectDir:
    """A throwaway project with a migration directory."""

    def __enter__(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "migrations").mkdir()
        (self.root / "migrations" / "0001.sql").write_text(
            "CREATE TABLE public.t (id int);\n", encoding="utf-8",
        )
        return self.root

    def __exit__(self, *exc):
        import shutil

        shutil.rmtree(self.root, ignore_errors=True)


class InspectConfigTests(unittest.TestCase):
    def test_missing_config_is_not_found(self):
        with tempfile.TemporaryDirectory() as root:
            report = inspect_config(root)

        self.assertFalse(report.found)
        self.assertFalse(report.valid)
        self.assertIn("No migrivex.json", report.reason)

    def test_missing_directory_reported(self):
        report = inspect_config("/definitely/not/here")
        self.assertFalse(report.found)
        self.assertFalse(report.valid)

    def test_valid_config_reports_fields(self):
        with ProjectDir() as root:
            write_config(root, directories=("migrations",))
            report = inspect_config(root)

        self.assertTrue(report.found)
        self.assertTrue(report.valid)
        self.assertEqual(report.project_kind, "postgres")
        self.assertEqual(report.schema_version, 1)
        self.assertEqual(report.migration_directories, (("migrations", True),))

    def test_missing_migration_directory_flagged(self):
        with ProjectDir() as root:
            write_config(root, directories=("gone",))
            report = inspect_config(root)

        self.assertTrue(report.valid)
        self.assertEqual(report.migration_directories, (("gone", False),))

    def test_invalid_json_reported_not_repaired(self):
        with ProjectDir() as root:
            write_config(root, raw="{not json")
            before = (root / CONFIG_NAME).read_text(encoding="utf-8")
            report = inspect_config(root)
            after = (root / CONFIG_NAME).read_text(encoding="utf-8")

        self.assertTrue(report.found)
        self.assertFalse(report.valid)
        self.assertTrue(report.reason)
        self.assertEqual(before, after)

    def test_non_object_config_invalid(self):
        with ProjectDir() as root:
            write_config(root, raw="[]")
            report = inspect_config(root)

        self.assertFalse(report.valid)

    def test_json_envelope_flags_false(self):
        with ProjectDir() as root:
            write_config(root)
            document = inspect_config(root).as_report()

        for flag in ("network_accessed", "credentials_collected",
                     "telemetry_sent", "sql_executed", "database_modified"):
            self.assertIs(document[flag], False)

    def test_report_is_deterministic_json(self):
        from sql_toolkit.developer.serialization import dumps

        with ProjectDir() as root:
            write_config(root)
            first = dumps(inspect_config(root).as_report())
            second = dumps(inspect_config(root).as_report())

        self.assertEqual(first, second)

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks unavailable")
    def test_symlinked_config_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            real = Path(root) / "real.json"
            real.write_text("{}", encoding="utf-8")

            try:
                os.symlink(real, Path(root) / CONFIG_NAME)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")

            report = inspect_config(root)

        self.assertTrue(report.found)
        self.assertFalse(report.valid)
        self.assertIn("symlink", report.reason)


class DefaultingTests(unittest.TestCase):
    def test_project_injected_from_config(self):
        with ProjectDir() as root:
            write_config(root, directories=("migrations", "db/migrations"))
            (root / "db" / "migrations").mkdir(parents=True)
            arguments, applied = apply_project_defaults("graph", [], cwd=root)

        self.assertEqual(arguments[:2], ["--project", str(root)])
        # Two directories: --migrations is ambiguous and must be omitted.
        self.assertNotIn("--migrations", arguments)
        self.assertIn("--project", applied)

    def test_single_directory_adds_migrations(self):
        with ProjectDir() as root:
            write_config(root, directories=("migrations",))
            arguments, applied = apply_project_defaults("ast", [], cwd=root)

        self.assertIn("--migrations", arguments)
        self.assertIn("migrations", arguments)
        self.assertIn("--migrations", applied)

    def test_explicit_project_wins(self):
        with ProjectDir() as root:
            write_config(root)
            self.assertEqual(
                apply_project_defaults(
                    "ast", ["--project", "/elsewhere"], cwd=root,
                ),
                (["--project", "/elsewhere"], None),
            )

    def test_explicit_equals_form_recognized(self):
        with ProjectDir() as root:
            write_config(root)
            arguments, applied = apply_project_defaults(
                "ast", ["--project=/x"], cwd=root,
            )

        self.assertEqual(arguments, ["--project=/x"])
        self.assertIsNone(applied)

    def test_explicit_migrations_wins(self):
        with ProjectDir() as root:
            write_config(root, directories=("migrations",))
            arguments, applied = apply_project_defaults(
                "ast", ["--migrations", "custom"], cwd=root,
            )

        self.assertIn("--migrations", arguments)
        self.assertNotIn("migrations", applied)
        self.assertIn("--project", applied)

    def test_dev_command_not_touched(self):
        with ProjectDir() as root:
            write_config(root)

            for command in ("info", "cache", "config", "mcp-setup",
                            "doctor", "init"):
                arguments, applied = apply_project_defaults(
                    command, ["--json"], cwd=root,
                )
                self.assertEqual(arguments, ["--json"], command)
                self.assertIsNone(applied, command)

    def test_non_project_command_untouched(self):
        with ProjectDir() as root:
            write_config(root)
            arguments, applied = apply_project_defaults(
                "selftest", [], cwd=root,
            )

        self.assertEqual(arguments, [])
        self.assertIsNone(applied)

    def test_no_config_leaves_arguments(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(
                apply_project_defaults("ast", ["--limit", "3"], cwd=root),
                (["--limit", "3"], None),
            )

    def test_invalid_config_raises(self):
        with ProjectDir() as root:
            write_config(root, raw="{broken")

            with self.assertRaises(DevError):
                apply_project_defaults("ast", [], cwd=root)

    def test_command_sets(self):
        for command in ("ast", "graph", "preflight-v2", "context-v3", "mcp"):
            self.assertIn(command, PROJECT_COMMANDS)

        for command in ("info", "cache", "config", "mcp-setup", "doctor",
                        "init"):
            self.assertNotIn(command, PROJECT_COMMANDS)

        for command in ("ast", "graph", "inspect", "memory"):
            self.assertIn(command, MIGRATIONS_COMMANDS)

        # preflight-v2 takes no --migrations flag.
        self.assertNotIn("preflight-v2", MIGRATIONS_COMMANDS)

    def test_note_is_empty_without_defaults(self):
        self.assertEqual(config_note(None), "")
        self.assertEqual(config_note({}), "")

    def test_note_names_injected_values(self):
        note = config_note({"--project": "/x", "--migrations": "migrations"})
        self.assertIn("migrivex.json", note)
        self.assertIn("--project /x", note)


class ConfigCommandTests(unittest.TestCase):
    def _run(self, *argv):
        buffer = io.StringIO()

        with redirect_stdout(buffer):
            code = config_main(list(argv))

        return code, buffer.getvalue()

    def test_valid_config_exits_ok(self):
        with ProjectDir() as root:
            write_config(root)
            code, output = self._run("--project", str(root))

        self.assertEqual(code, EXIT_OK)
        self.assertIn("valid: true", output)

    def test_missing_config_is_warning(self):
        with tempfile.TemporaryDirectory() as root:
            code, output = self._run("--project", root, "--json")

        self.assertEqual(code, EXIT_WARNING)
        self.assertFalse(json.loads(output)["found"])

    def test_invalid_config_is_failure(self):
        with ProjectDir() as root:
            write_config(root, raw="{broken")
            code, output = self._run("--project", str(root), "--json")

        self.assertEqual(code, EXIT_FAIL)
        document = json.loads(output)
        self.assertTrue(document["found"])
        self.assertFalse(document["valid"])

    def test_json_output_is_clean(self):
        with ProjectDir() as root:
            write_config(root)
            code, output = self._run("--project", str(root), "--json")

        self.assertEqual(code, EXIT_OK)
        self.assertNotIn("\x1b", output)
        json.loads(output)

    def test_human_output_mentions_missing_directory(self):
        with ProjectDir() as root:
            write_config(root, directories=("gone",))
            code, output = self._run("--project", str(root))

        self.assertEqual(code, EXIT_OK)
        self.assertIn("MISSING", output)


class CliDispatchTests(unittest.TestCase):
    def test_config_registered_as_developer_command(self):
        from sql_toolkit.cli import DEVELOPER_COMMANDS

        self.assertIn("config", DEVELOPER_COMMANDS)

    def test_config_reachable_from_main(self):
        """The unified CLI reaches the in-process config handler."""

        with ProjectDir() as root:
            write_config(root)
            argv = ["migrivex", "config", "--project", str(root), "--json"]

            buffer = io.StringIO()

            with mock.patch("sys.argv", argv), redirect_stdout(buffer):
                from sql_toolkit.cli import main

                code = main()

        self.assertEqual(code, EXIT_OK)
        self.assertTrue(json.loads(buffer.getvalue())["valid"])

    def test_cli_reports_invalid_config_and_stops(self):
        """Engine commands refuse to run on an invalid config."""

        from sql_toolkit import cli

        with ProjectDir() as root:
            write_config(root, raw="{broken")

            buffer = io.StringIO()
            previous = os.getcwd()
            os.chdir(root)

            try:
                with redirect_stdout(buffer), \
                        mock.patch.object(cli, "invoke") as invoke:
                    _arguments, ok = cli._apply_config_defaults("ast", [])
            finally:
                os.chdir(previous)

        self.assertFalse(ok)
        invoke.assert_not_called()
        self.assertEqual(json.loads(buffer.getvalue())["reason"],
                         "invalid_config")

    def test_cli_injects_project_for_engine_command(self):
        from sql_toolkit import cli

        with ProjectDir() as root:
            write_config(root)

            previous = os.getcwd()
            os.chdir(root)

            try:
                arguments, ok = cli._apply_config_defaults(
                    "graph", ["--limit", "2"],
                )
            finally:
                os.chdir(previous)

        self.assertTrue(ok)
        self.assertIn("--project", arguments)
        self.assertIn("migrations", arguments)


if __name__ == "__main__":
    unittest.main()
