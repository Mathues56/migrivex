"""Select, analyze, policy and engine tests (Phase 04).

Offline, synthetic repositories only. Covers migration selection and ordering,
the analysis adapter over the existing preflight engine, policy modes and exit
codes, partial results, and the engine's blocked paths.
"""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from tests.ci_fixtures import BASE_SQL, TempRepository

from sql_toolkit.ci import engine
from sql_toolkit.ci.commands import ci_main
from sql_toolkit.ci.migration_selection import (
    build_apply_sequence,
    select_candidates,
    select_history,
)
from sql_toolkit.ci.model import (
    ChangedMigration,
    ChangeKind,
    CiOutcome,
    Finding,
    PolicyMode,
    Severity,
)
from sql_toolkit.ci.policy import evaluate


def _finding(severity):
    return Finding(
        rule_id="PREFLIGHT-TEST-001",
        severity=severity,
        confidence="STATIC_EVIDENCE",
        message="test finding",
    )


class SelectionTests(unittest.TestCase):
    def _change(self, name, kind, content="x", base=None):
        return ChangedMigration(
            path=f"db/migrations/{name}",
            kind=kind,
            content=content,
            base_content=base,
        )

    def test_removed_is_not_a_candidate(self):
        changes = (
            self._change("0001.sql", ChangeKind.REMOVED, content=None,
                         base="old"),
            self._change("0002.sql", ChangeKind.ADDED),
        )
        candidates = select_candidates(changes)
        self.assertEqual([c.path for c in candidates],
                         ["db/migrations/0002.sql"])

    def test_history_includes_modified_and_removed(self):
        changes = (
            self._change("0001.sql", ChangeKind.MODIFIED, base="old"),
            self._change("0002.sql", ChangeKind.REMOVED, content=None,
                         base="old"),
            self._change("0003.sql", ChangeKind.ADDED),
        )
        history = select_history(changes)
        self.assertEqual(
            [c.path for c in history],
            ["db/migrations/0001.sql", "db/migrations/0002.sql"],
        )

    def test_candidates_ordered_by_filename(self):
        changes = tuple(
            self._change(name, ChangeKind.ADDED)
            for name in ("0003.sql", "0001.sql", "0002.sql")
        )
        ordered = [c.path for c in select_candidates(changes)]
        self.assertEqual(ordered, [
            "db/migrations/0001.sql",
            "db/migrations/0002.sql",
            "db/migrations/0003.sql",
        ])

    def test_apply_sequence_prefix(self):
        changes = (
            self._change("0001.sql", ChangeKind.ADDED),
            self._change("0002.sql", ChangeKind.ADDED),
        )
        sequence = build_apply_sequence(changes)
        self.assertEqual(sequence[0][1], ())
        self.assertEqual(sequence[1][1], ("0001.sql",))


class PolicyTests(unittest.TestCase):
    def test_report_only_passes_with_high_findings(self):
        outcome, _reason, _violating = evaluate(
            [_finding(Severity.HIGH)], True, PolicyMode.REPORT_ONLY,
        )
        self.assertEqual(outcome, CiOutcome.PASSED)

    def test_fail_on_high_violates_on_high(self):
        outcome, _reason, violating = evaluate(
            [_finding(Severity.HIGH)], True, PolicyMode.FAIL_ON_HIGH,
        )
        self.assertEqual(outcome, CiOutcome.POLICY_VIOLATION)
        self.assertEqual(len(violating), 1)

    def test_fail_on_high_passes_on_medium(self):
        outcome, _reason, _violating = evaluate(
            [_finding(Severity.MEDIUM)], True, PolicyMode.FAIL_ON_HIGH,
        )
        self.assertEqual(outcome, CiOutcome.PASSED)

    def test_fail_on_critical_passes_on_high(self):
        outcome, _reason, _violating = evaluate(
            [_finding(Severity.HIGH)], True, PolicyMode.FAIL_ON_CRITICAL,
        )
        self.assertEqual(outcome, CiOutcome.PASSED)

    def test_partial_without_fail_on_incomplete(self):
        outcome, reason, _violating = evaluate(
            [], False, PolicyMode.REPORT_ONLY, fail_on_incomplete=False,
        )
        self.assertEqual(outcome, CiOutcome.PARTIAL)
        self.assertEqual(reason, "incomplete_analysis")

    def test_partial_becomes_violation_when_required(self):
        outcome, reason, _violating = evaluate(
            [], False, PolicyMode.REPORT_ONLY, fail_on_incomplete=True,
        )
        self.assertEqual(outcome, CiOutcome.POLICY_VIOLATION)
        self.assertEqual(reason, "incomplete_analysis")

    def test_clean_complete_passes(self):
        outcome, _reason, _violating = evaluate(
            [], True, PolicyMode.FAIL_ON_HIGH,
        )
        self.assertEqual(outcome, CiOutcome.PASSED)


class EngineTests(unittest.TestCase):
    def test_no_changes_passes(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            result = engine.run(repo.root, base, base)

        self.assertEqual(result.outcome, CiOutcome.PASSED)
        self.assertEqual(result.status, "ok")
        self.assertEqual(len(result.findings), 0)

    def test_added_migration_produces_findings(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            head = repo.commit_migrations({
                "0001_init.sql": BASE_SQL,
                "0002_orders.sql":
                    "CREATE TABLE public.orders (id serial primary key);\n",
            })
            result = engine.run(
                repo.root, base, head, policy=PolicyMode.REPORT_ONLY,
            )

        self.assertEqual(len(result.changed), 1)
        self.assertGreater(len(result.findings), 0)
        # Findings carry a real location inside the changed file.
        located = [f for f in result.findings if f.location is not None]
        self.assertGreater(len(located), 0)

    def test_policy_violation_on_high(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            head = repo.commit_migrations({
                "0001_init.sql": BASE_SQL,
                "0002_drop.sql": "DROP TABLE public.users;\n",
            })
            result = engine.run(
                repo.root, base, head, policy=PolicyMode.FAIL_ON_HIGH,
            )

        self.assertEqual(result.outcome, CiOutcome.POLICY_VIOLATION)

    def test_bad_revision_is_setup_error(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            result = engine.run(repo.root, "deadbeef", base)

        self.assertEqual(result.outcome, CiOutcome.SETUP_ERROR)
        self.assertEqual(result.status, "blocked")

    def test_missing_migration_directory_is_setup_error(self):
        with TempRepository() as repo:
            import shutil

            shutil.rmtree(repo.root / repo.migrations_dir)
            repo.write("README.md", "hello\n")
            base = repo.commit("no migrations")
            result = engine.run(repo.root, base, base)

        self.assertEqual(result.outcome, CiOutcome.SETUP_ERROR)

    def test_result_flags_no_database(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            result = engine.run(repo.root, base, base)

        report = result.as_report()
        self.assertIs(report["sql_executed"], False)
        self.assertIs(report["database_modified"], False)
        self.assertIs(report["database_connected"], False)


class CliTests(unittest.TestCase):
    def _run(self, argv):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            try:
                code = ci_main(argv)
            except SystemExit as exit_error:
                # argparse-level usage errors raise SystemExit with our
                # EXIT_USAGE code; treat it as the command's exit code.
                code = exit_error.code
        return code, buffer.getvalue()

    def test_json_clean(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            code, output = self._run([
                "--project", str(repo.root), "--base", base, "--head", base,
                "--json",
            ])

        self.assertEqual(code, 0)
        self.assertNotIn("\x1b", output)
        document = json.loads(output)
        self.assertEqual(document["outcome"], "passed")
        self.assertEqual(document["tool"], "migrivex-ci")

    def test_policy_violation_exit_code(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            head = repo.commit_migrations({
                "0001_init.sql": BASE_SQL,
                "0002_drop.sql": "DROP TABLE public.users;\n",
            })
            code, _output = self._run([
                "--project", str(repo.root), "--base", base, "--head", head,
                "--policy", "fail-on-high", "--json",
            ])

        self.assertEqual(code, 2)

    def test_partial_exit_code(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            head = repo.commit_migrations({
                "0001_init.sql": BASE_SQL,
                "0002_more.sql": "CREATE TABLE public.m (id int);\n",
            })
            code, output = self._run([
                "--project", str(repo.root), "--base", base, "--head", head,
                "--policy", "report-only", "--json",
            ])

        self.assertEqual(code, 3)
        self.assertEqual(json.loads(output)["outcome"], "partial")

    def test_invalid_policy_usage_exit(self):
        code, output = self._run([
            "--policy", "bogus", "--json",
        ])
        self.assertEqual(code, 4)
        self.assertEqual(json.loads(output)["outcome"], "usage-error")

    def test_bad_project_usage_exit(self):
        code, _output = self._run([
            "--project", "/definitely/not/here", "--json",
        ])
        self.assertEqual(code, 4)

    def test_migrations_outside_project_rejected(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            code, _output = self._run([
                "--project", str(repo.root), "--migrations", "../../escape",
                "--base", base, "--head", base, "--json",
            ])
        self.assertEqual(code, 4)

    def test_annotations_do_not_pollute_json_stdout(self):
        """Annotations go to stderr so stdout stays a clean JSON document."""

        from contextlib import redirect_stderr

        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            head = repo.commit_migrations({
                "0001_init.sql": BASE_SQL,
                "0002_drop.sql": "DROP TABLE public.users;\n",
            })

            out = io.StringIO()
            err = io.StringIO()

            with redirect_stdout(out), redirect_stderr(err):
                ci_main([
                    "--project", str(repo.root), "--base", base,
                    "--head", head, "--annotations", "--json",
                ])

        # stdout is still parseable JSON, not mixed with workflow commands.
        document = json.loads(out.getvalue())
        self.assertEqual(document["tool"], "migrivex-ci")
        self.assertNotIn("::", out.getvalue())
        # The annotations landed on stderr.
        self.assertIn("::", err.getvalue())

    def test_output_file_written(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            out = repo.root / "report.json"
            code, _output = self._run([
                "--project", str(repo.root), "--base", base, "--head", base,
                "--format", "json", "--output", str(out),
            ])
            self.assertEqual(code, 0)
            self.assertTrue(out.is_file())
            json.loads(out.read_text(encoding="utf-8"))


class DispatchTests(unittest.TestCase):
    def test_cli_routes_ci_to_handler(self):
        from sql_toolkit.ci import commands as ci_commands

        handler = mock.Mock(return_value=0)

        with mock.patch.dict(ci_commands.HANDLERS, {"ci": handler}):
            code = _dispatch(["ci", "--json"])

        self.assertEqual(code, 0)
        handler.assert_called_once()


def _dispatch(argv):
    """Call the main CLI with ``argv`` without exiting the process."""

    from sql_toolkit import cli

    buffer = io.StringIO()
    original = sys.argv
    sys.argv = ["migrivex", *argv]
    try:
        with redirect_stdout(buffer):
            return cli.main()
    finally:
        sys.argv = original


if __name__ == "__main__":
    unittest.main()
