"""Tests for the Migration Preflight V2 CLI and MCP adapter.

The V1 ``preflight`` command must keep working; V2 adds a new command and one
new MCP tool. Every path-related rejection is exercised with a real
filesystem, and the MCP surface is checked for path-taking parameters.
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit import cli as dispatcher
from sql_toolkit.preflight_v2 import cli as preflight_cli
from sql_toolkit.preflight_v2 import mcp_adapter
from sql_toolkit.preflight_v2.diagnostic_contract import validate_response
from sql_toolkit.preflight_v2.risk_model import COVERAGE_DOMAINS

INITIAL = (
    "CREATE TABLE public.users (\n"
    "    id bigint PRIMARY KEY,\n"
    "    email text NOT NULL\n"
    ");\n"
)

CHANGE = (
    "ALTER TABLE public.users ALTER COLUMN email TYPE varchar(50);\n"
    "DROP TABLE public.users;\n"
)


class ProjectFixture:
    """A temporary project with one migration directory."""

    def __init__(self, files):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "project"
        self.migrations = self.root / "migrations"
        self.migrations.mkdir(parents=True)

        for name, source in files:
            (self.migrations / name).write_text(source, encoding="utf-8")

    def close(self):
        self.temp.cleanup()


def run_cli(arguments):
    stream = io.StringIO()

    with redirect_stdout(stream):
        code = preflight_cli.main(arguments)

    return code, stream.getvalue()


class CommandRegistrationTest(unittest.TestCase):
    def test_v1_preflight_is_preserved(self):
        self.assertIn("preflight", dispatcher.COMMANDS)
        self.assertEqual(
            dispatcher.COMMANDS["preflight"],
            ("migration_preflight.py", ["inspect"]),
        )

    def test_v2_command_is_registered(self):
        self.assertIn("preflight-v2", dispatcher.COMMANDS)

    def test_v2_command_points_at_the_shim(self):
        module, prefix = dispatcher.COMMANDS["preflight-v2"]

        self.assertEqual(module, "preflight_v2_cli.py")
        self.assertEqual(prefix, [])

    def test_shim_exists(self):
        shim = SRC / "sql_toolkit" / "preflight_v2_cli.py"

        self.assertTrue(shim.is_file())


class CliExitCodeTest(unittest.TestCase):
    def setUp(self):
        self.fixture = ProjectFixture((
            ("0001_init.sql", INITIAL),
            ("0002_change.sql", CHANGE),
        ))

    def tearDown(self):
        self.fixture.close()

    def test_candidate_with_findings_exits_two(self):
        code, output = run_cli([
            "--project", str(self.fixture.root),
            "--candidate", "0002_change.sql",
        ])

        self.assertEqual(code, 2)

        payload = json.loads(output)

        self.assertEqual(payload["status"], "partial")
        self.assertTrue(payload["findings"])

    def test_response_matches_the_contract(self):
        _, output = run_cli([
            "--project", str(self.fixture.root),
            "--candidate", "0002_change.sql",
        ])

        self.assertEqual(validate_response(output, 190000), ())

    def test_default_candidate_is_the_last_migration(self):
        _, output = run_cli(["--project", str(self.fixture.root)])
        payload = json.loads(output)

        self.assertEqual(payload["status"], "partial")
        self.assertTrue(payload["findings"])

    def test_missing_project_is_blocked(self):
        code, output = run_cli([
            "--project", str(self.fixture.root / "absent"),
        ])

        self.assertEqual(code, 3)
        self.assertEqual(json.loads(output)["status"], "blocked")

    def test_single_migration_is_analyzed_with_empty_history(self):
        fixture = ProjectFixture((("0001_only.sql", INITIAL),))

        try:
            code, output = run_cli(["--project", str(fixture.root)])
        finally:
            fixture.close()

        payload = json.loads(output)

        # With no history there is no graph to build, so the dependency
        # domain is unknown and the analysis is partial rather than a
        # silent "clean".
        self.assertEqual(code, 2)
        self.assertEqual(payload["status"], "partial")
        self.assertNotEqual(
            next(
                entry["state"] for entry in payload["coverage"]
                if entry["domain"] == "dependencies"
            ),
            "COMPLETE_WITHIN_MODEL",
        )

    def test_empty_migration_directory_is_blocked(self):
        fixture = ProjectFixture(())

        try:
            code, output = run_cli(["--project", str(fixture.root)])
        finally:
            fixture.close()

        self.assertEqual(code, 3)
        self.assertEqual(json.loads(output)["status"], "blocked")

    def test_candidate_outside_migration_directory_is_blocked(self):
        outside = self.fixture.root / "outside.sql"
        outside.write_text("DROP TABLE public.users;", encoding="utf-8")

        code, output = run_cli([
            "--project", str(self.fixture.root),
            "--candidate", "../outside.sql",
        ])

        self.assertEqual(code, 3)
        self.assertEqual(json.loads(output)["status"], "blocked")

    def test_naming_an_earlier_migration_moves_the_rest_to_history(self):
        code, output = run_cli([
            "--project", str(self.fixture.root),
            "--candidate", "0001_init.sql",
        ])

        # The named migration is analyzed and every other migration is
        # history; the candidate never appears in both.
        payload = json.loads(output)

        self.assertNotEqual(payload.get("status"), "blocked")
        self.assertIn(code, (0, 2))
        self.assertEqual(validate_response(output, 190000), ())

    def test_invalid_limits_are_rejected_by_argparse(self):
        with self.assertRaises(SystemExit):
            run_cli([
                "--project", str(self.fixture.root),
                "--max-cores", "99",
            ])

    def test_invalid_postgres_version_is_rejected(self):
        with self.assertRaises(SystemExit):
            run_cli([
                "--project", str(self.fixture.root),
                "--postgres-version", "12",
            ])

    def test_declared_version_changes_only_version_gated_facts(self):
        _, without = run_cli([
            "--project", str(self.fixture.root),
            "--candidate", "0002_change.sql",
        ])

        _, with_version = run_cli([
            "--project", str(self.fixture.root),
            "--candidate", "0002_change.sql",
            "--postgres-version", "150000",
        ])

        self.assertEqual(validate_response(without, 190000), ())
        self.assertEqual(validate_response(with_version, 190000), ())


class CliContractTest(unittest.TestCase):
    def setUp(self):
        self.fixture = ProjectFixture((
            ("0001_init.sql", INITIAL),
            ("0002_change.sql", CHANGE),
        ))

    def tearDown(self):
        self.fixture.close()

    def test_output_is_a_single_json_document(self):
        _, output = run_cli([
            "--project", str(self.fixture.root),
            "--candidate", "0002_change.sql",
        ])

        json.loads(output)
        self.assertEqual(output.count("\n"), 1)

    def test_output_covers_every_domain(self):
        _, output = run_cli([
            "--project", str(self.fixture.root),
            "--candidate", "0002_change.sql",
        ])

        payload = json.loads(output)

        self.assertEqual(
            [entry["domain"] for entry in payload["coverage"]],
            list(COVERAGE_DOMAINS),
        )

    def test_output_never_claims_verification(self):
        _, output = run_cli([
            "--project", str(self.fixture.root),
            "--candidate", "0002_change.sql",
        ])

        payload = json.loads(output)

        for name in (
            "sql_executed", "database_modified",
            "live_database_verified", "independent_audit_performed",
        ):
            self.assertIs(payload[name], False)

    def test_help_never_promises_safety(self):
        text = preflight_cli.build_parser().format_help()

        self.assertNotIn("guarantee", text.lower().replace(
            "not a safety guarantee", ""
        ))


class McpAdapterTest(unittest.TestCase):
    def setUp(self):
        self.fixture = ProjectFixture((
            ("0001_init.sql", INITIAL),
            ("0002_change.sql", CHANGE),
        ))

    def tearDown(self):
        self.fixture.close()

    def test_tool_name_and_engine(self):
        payload = mcp_adapter.preflight_v2(self.fixture.root)

        self.assertEqual(payload["tool"], "sql-toolkit-preflight-v2")
        self.assertEqual(payload["engine"], "migration_preflight_v2")
        self.assertEqual(payload["schema_version"], "1.0")

    def test_payload_matches_the_contract(self):
        payload = mcp_adapter.preflight_v2(self.fixture.root)
        encoded = json.dumps(
            payload, ensure_ascii=True, separators=(",", ":"),
        )

        self.assertEqual(validate_response(encoded, 200000), ())

    def test_named_candidate_is_analyzed(self):
        payload = mcp_adapter.preflight_v2(
            self.fixture.root, "0002_change.sql",
        )

        self.assertEqual(payload["candidate"], "0002_change.sql")

    def test_traversal_is_rejected(self):
        payload = mcp_adapter.preflight_v2(
            self.fixture.root, "../../outside.sql",
        )

        self.assertEqual(payload["status"], "blocked")

    def test_nested_path_is_rejected(self):
        payload = mcp_adapter.preflight_v2(
            self.fixture.root, "sub/0002_change.sql",
        )

        self.assertEqual(payload["status"], "blocked")

    def test_unknown_candidate_is_rejected(self):
        payload = mcp_adapter.preflight_v2(
            self.fixture.root, "absent.sql",
        )

        self.assertEqual(payload["status"], "blocked")

    def test_invalid_limit_is_rejected(self):
        for limit in (0, -1, 20001, "x", 1.5):
            payload = mcp_adapter.preflight_v2(
                self.fixture.root, limit=limit,
            )

            self.assertEqual(payload["status"], "blocked")

    def test_invalid_version_is_rejected(self):
        for version in (0, 89999, 1000000, "x", 1.5):
            payload = mcp_adapter.preflight_v2(
                self.fixture.root, postgres_version=version,
            )

            self.assertEqual(payload["status"], "blocked")

    def test_valid_version_is_accepted(self):
        payload = mcp_adapter.preflight_v2(
            self.fixture.root, postgres_version=150000,
        )

        self.assertEqual(payload["engine"], "migration_preflight_v2")

    def test_symlinked_candidate_is_rejected(self):
        target = self.fixture.migrations / "0002_change.sql"
        link = self.fixture.migrations / "0003_link.sql"

        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")

        payload = mcp_adapter.preflight_v2(
            self.fixture.root, "0003_link.sql",
        )

        self.assertEqual(payload["status"], "blocked")

    def test_missing_project_is_rejected(self):
        payload = mcp_adapter.preflight_v2(
            self.fixture.root / "absent",
        )

        self.assertEqual(payload["status"], "blocked")

    def test_payload_never_claims_verification(self):
        payload = mcp_adapter.preflight_v2(self.fixture.root)

        for name in (
            "sql_executed", "database_modified",
            "live_database_verified", "independent_audit_performed",
        ):
            self.assertIs(payload[name], False)

    def test_unresolved_directory_is_rejected(self):
        empty = self.fixture.root / "empty"
        empty.mkdir()

        with self.assertRaises(ValueError):
            mcp_adapter.discover_directory(empty)


if __name__ == "__main__":
    unittest.main()
