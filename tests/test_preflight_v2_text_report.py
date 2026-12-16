"""Tests for the readable Preflight V2 report and the safe-pattern hints."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit import cli
from sql_toolkit.preflight_v2 import cli as preflight_cli
from sql_toolkit.preflight_v2.safe_patterns import advise
from sql_toolkit.preflight_v2.text_report import render, statement_at

HISTORY = "create table users (id bigserial primary key, email text);\n"
CANDIDATE = (
    "alter table users alter column email type varchar(100);\n"
    "create index idx_users_email on users(email);\n"
    "drop table users cascade;\n"
)


def _project(candidate=CANDIDATE):
    root = tempfile.TemporaryDirectory()
    migrations = Path(root.name) / "supabase" / "migrations"
    migrations.mkdir(parents=True)
    (migrations / "0001_init.sql").write_text(HISTORY, encoding="utf-8")
    (migrations / "0002_change.sql").write_text(candidate, encoding="utf-8")

    return root


def _run(*arguments):
    buffer = io.StringIO()

    with contextlib.redirect_stdout(buffer):
        code = preflight_cli.main(list(arguments))

    return code, buffer.getvalue()


class SafePatternTests(unittest.TestCase):
    def keys(self, sql):
        return [item.key for item in advise(sql)]

    def test_create_index_suggests_concurrently(self):
        items = advise("CREATE INDEX idx ON t (a);")

        self.assertEqual(items[0].key, "create-index-concurrently")
        self.assertIn("CONCURRENTLY", items[0].example)

    def test_concurrent_index_needs_no_advice(self):
        self.assertEqual(
            advise("CREATE INDEX CONCURRENTLY idx ON t (a);"), [],
        )

    def test_unique_index_keeps_unique(self):
        example = advise("create unique index i on t(a);")[0].example

        self.assertIn("UNIQUE INDEX CONCURRENTLY", example.upper())

    def test_not_null_column_without_default(self):
        self.assertIn(
            "add-not-null-column",
            self.keys("alter table t add column c int not null;"),
        )

    def test_volatile_default(self):
        self.assertIn(
            "add-column-volatile-default",
            self.keys("alter table t add column c timestamptz default now();"),
        )

    def test_constant_default_is_not_volatile(self):
        keys = self.keys("alter table t add column c text default 'x';")

        self.assertIn("add-column-constant-default", keys)
        self.assertNotIn("add-column-volatile-default", keys)

    def test_alter_type(self):
        self.assertIn(
            "alter-column-type",
            self.keys("alter table t alter column c type bigint;"),
        )

    def test_foreign_key_not_valid(self):
        self.assertIn(
            "add-constraint-not-valid",
            self.keys(
                "alter table t add constraint fk foreign key (a) "
                "references u(id);"
            ),
        )

    def test_not_valid_constraint_needs_no_advice(self):
        self.assertNotIn(
            "add-constraint-not-valid",
            self.keys(
                "alter table t add constraint fk foreign key (a) "
                "references u(id) not valid;"
            ),
        )

    def test_drop_table_cascade(self):
        items = advise("drop table users cascade;")

        self.assertEqual(items[0].key, "drop-destructive")
        self.assertIn("CASCADE", items[0].detail)

    def test_drop_index_concurrently(self):
        self.assertIn("drop-index-concurrently", self.keys("drop index i;"))

    def test_lock_timeout_only_for_alter_table(self):
        self.assertIn(
            "lock-timeout",
            self.keys("alter table t alter column c type bigint;"),
        )
        self.assertNotIn(
            "lock-timeout", self.keys("create index i on t (a);"),
        )

    def test_empty_and_harmless_statements(self):
        self.assertEqual(advise(""), [])
        self.assertEqual(advise(None), [])
        self.assertEqual(advise("select 1;"), [])


class StatementExtractionTests(unittest.TestCase):
    def test_finds_statement_from_offset(self):
        source = "select 1;\nalter table t add column c int;\n"

        self.assertEqual(
            statement_at(source, 10), "alter table t add column c int;",
        )

    def test_semicolon_inside_string_is_ignored(self):
        source = "insert into t values ('a;b');\nselect 2;"

        self.assertEqual(
            statement_at(source, 0), "insert into t values ('a;b');",
        )

    def test_dollar_quoted_body_is_one_statement(self):
        source = "create function f() returns int as $$ select 1; $$;\nx;"

        self.assertTrue(statement_at(source, 0).endswith("$$;"))

    def test_comment_semicolon_is_ignored(self):
        source = "select 1 -- a;b\n, 2;"

        self.assertTrue(statement_at(source, 0).endswith(", 2;"))

    def test_bad_offsets(self):
        self.assertEqual(statement_at("abc", None), "")
        self.assertEqual(statement_at("abc", -1), "")
        self.assertEqual(statement_at("abc", 99), "")


class TextReportTests(unittest.TestCase):
    def setUp(self):
        self.project = _project()
        self.addCleanup(self.project.cleanup)

    def test_text_output_is_readable_ascii(self):
        code, output = _run(
            "--project", self.project.name, "--format", "text",
        )

        output.encode("ascii")
        self.assertEqual(code, 2)
        self.assertIn("Migrivex preflight - 0002_change.sql", output)
        self.assertIn("Risks", output)
        self.assertIn("drop table users cascade;", output)
        self.assertIn("CONCURRENTLY", output)
        self.assertIn("Analysis notes", output)
        self.assertNotIn('{"', output)

    def test_findings_are_grouped_per_statement(self):
        _code, output = _run(
            "--project", self.project.name, "--format", "text",
        )

        for line in (1, 2, 3):
            self.assertEqual(output.count(f"line {line}\n"), 1, output)

    def test_json_stays_the_default_and_unchanged(self):
        _code, output = _run("--project", self.project.name)
        report = json.loads(output)

        self.assertEqual(report["schema_version"], "1.0")
        self.assertIn("findings", report)

    def test_text_and_json_agree_on_exit_code(self):
        json_code, _ = _run("--project", self.project.name)
        text_code, _ = _run(
            "--project", self.project.name, "--format", "text",
        )

        self.assertEqual(json_code, text_code)

    def test_blocked_project_is_readable(self):
        with tempfile.TemporaryDirectory() as empty:
            code, output = _run("--project", empty, "--format", "text")

        self.assertEqual(code, 3)
        self.assertIn("could not analyze", output)
        self.assertIn("No SQL was executed", output)

    def test_render_blocked_report(self):
        text = render({"status": "blocked", "reason": "x", "detail": "y"})

        self.assertIn("x", text)
        self.assertIn("(y)", text)

    def test_render_without_findings(self):
        text = render({
            "status": "ok", "findings": [], "coverage_complete": True,
        })

        self.assertIn("no concrete risk found", text)
        self.assertIn("Coverage: complete", text)


class CliHelpTests(unittest.TestCase):
    def test_command_names_are_unique(self):
        names = cli._command_names()

        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(names.count("doctor"), 1)

    def test_every_command_has_a_description(self):
        for name in cli._command_names():
            self.assertTrue(cli.DESCRIPTIONS.get(name), name)

    def test_suggestion_for_typo(self):
        self.assertEqual(cli._suggest("grph"), "graph")
        self.assertEqual(cli._suggest("preflght"), "preflight")
        self.assertIsNone(cli._suggest("zzzzzzzz"))


if __name__ == "__main__":
    unittest.main()
