"""Regression tests for the Ruff/semantics hardening pass.

Run with:
    python -m unittest discover -s tests -v

Covers:
- B023: per-statement loop binding of line/number in AST engines.
- SIM102: argument validation still rejects incomplete commands.
- PIE810: local endpoint detection accepts both socket prefixes.
- PLW1510: subprocess helpers return exit codes instead of raising.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit import (
    dependency_graph,
    docker_doctor,
    migration_preflight,
    postgres_ast,
    security_engine,
)

MULTI_STATEMENT = """CREATE TABLE public.a (id int);
CREATE TABLE public.b (id int);
CREATE INDEX a_idx ON public.a(id);
ALTER TABLE public.b ENABLE ROW LEVEL SECURITY;
CREATE TRIGGER t AFTER INSERT ON public.a
    FOR EACH ROW EXECUTE FUNCTION public.f();
"""


def expected_line(source, stmt_location):
    """The pre-V2 line formula, kept only to prove the V2 improvement.

    pglast reports ``stmt_location`` at the whitespace or terminator
    preceding a statement, so this derivation drifts by one or more
    lines. The engines no longer use it (see ``source_location``).
    """

    return source.count("\n", 0, max(0, stmt_location)) + 1


def statement_locations(source):
    """Pre-V2 lines derived for each statement, in document order."""

    from pglast import parse_sql

    return [
        expected_line(source, raw.stmt_location)
        for raw in parse_sql(source)
    ]


class LoopLineBindingTests(unittest.TestCase):
    """B023: every object must keep the line of its own statement."""

    def test_postgres_ast_lines_are_per_statement(self):

        result = postgres_ast.extract(MULTI_STATEMENT, "fixture.sql")

        tables = [
            item for item in result["objects"]
            if item["kind"] == "table"
        ]
        index = next(
            item for item in result["objects"]
            if item["kind"] == "index"
        )
        alter = next(
            item for item in result["objects"]
            if item["kind"] == "alter_table"
        )
        trigger = next(
            item for item in result["objects"]
            if item["kind"] == "trigger"
        )

        # V2 resolves the true statement start from lexer tokens.
        self.assertEqual(tables[0]["line"], 1)
        self.assertEqual(tables[1]["line"], 2)
        self.assertEqual(index["line"], 3)
        self.assertEqual(alter["line"], 4)
        self.assertEqual(trigger["line"], 5)

        # Distinct statements must not collapse to one shared line.
        self.assertEqual(
            len({item["line"] for item in result["objects"]}), 5
        )

    def test_v2_lines_are_not_the_drifting_formula(self):

        result = postgres_ast.extract(MULTI_STATEMENT, "fixture.sql")
        old = statement_locations(MULTI_STATEMENT)

        table = next(
            item for item in result["objects"]
            if item["kind"] == "table"
        )

        # The V1 formula put the second table on line 1; V2 puts it on 2.
        self.assertNotEqual(old[1], 2)
        self.assertEqual(table["line"], 1)
        self.assertEqual(
            next(
                item["line"] for item in result["objects"]
                if item["kind"] == "index"
            ),
            3
        )

    def test_security_engine_lines_are_per_statement(self):

        events = security_engine.extract_security(
            MULTI_STATEMENT, "fixture.sql"
        )

        created = [
            event for event in events
            if event["kind"] == "table_created"
        ]

        self.assertEqual(len(created), 2)
        self.assertEqual(created[0]["line"], 1)
        self.assertEqual(created[1]["line"], 2)

        rls = [
            event
            for event in events
            if event["kind"] == "rls_enabled"
        ]

        self.assertEqual(len(rls), 1)
        self.assertEqual(rls[0]["line"], 4)

    def test_dependency_graph_lines_are_per_statement(self):

        edges = dependency_graph.extract_relationships(
            MULTI_STATEMENT, "fixture.sql"
        )

        index_edges = [
            edge for edge in edges if edge["relation"] == "index_on"
        ]

        self.assertEqual(len(index_edges), 1)
        self.assertEqual(index_edges[0]["statement_start_line"], 3)

    def test_preflight_statement_number_is_per_statement(self):

        result = migration_preflight.inspect_sql(
            "DELETE FROM public.a;\n"
            "UPDATE public.b SET x = 1;\n"
            "DROP TABLE public.c;\n"
        )

        numbers = [item["statement"] for item in result["findings"]]
        rules = [item["rule"] for item in result["findings"]]

        self.assertEqual(numbers, [1, 2, 3])
        self.assertEqual(
            rules,
            ["delete_without_where", "update_without_where", "drop_object"]
        )


class ArgumentValidationTests(unittest.TestCase):
    """SIM102: collapsed conditionals must keep validation behavior."""

    def _run(self, argv):
        from sql_toolkit import error_memory

        original = sys.argv
        sys.argv = ["error_memory.py", *argv]
        try:
            return error_memory.main()
        finally:
            sys.argv = original

    def test_find_requires_sqlstate_and_target(self):

        with self.assertRaises(SystemExit) as caught:
            self._run(["find", "--project", "."])

        self.assertEqual(caught.exception.code, 2)

    def test_remember_requires_diagnosis_and_resolution(self):

        with self.assertRaises(SystemExit) as caught:
            self._run([
                "remember", "--project", ".",
                "--sqlstate", "42P01", "--target", "orders",
            ])

        self.assertEqual(caught.exception.code, 2)

    def test_review_requires_positive_id(self):

        with self.assertRaises(SystemExit) as caught:
            self._run(["review", "--project", ".", "--id", "0"])

        self.assertEqual(caught.exception.code, 2)


class EndpointTests(unittest.TestCase):
    """PIE810: both socket prefixes still detected, others rejected."""

    def test_unix_endpoint(self):

        self.assertTrue(
            docker_doctor.is_local_endpoint("unix:///var/run/docker.sock")
        )

    def test_npipe_endpoint(self):

        self.assertTrue(
            docker_doctor.is_local_endpoint("npipe:////./pipe/docker_engine")
        )

    def test_remote_endpoint_rejected(self):

        self.assertFalse(
            docker_doctor.is_local_endpoint("tcp://10.0.0.5:2375")
        )
        self.assertFalse(docker_doctor.is_local_endpoint(""))


class SubprocessExitCodeTests(unittest.TestCase):
    """PLW1510: explicit check=False preserves returncode handling."""

    def test_cli_invoke_returns_nonzero_without_raising(self):

        from sql_toolkit import cli

        process = cli.invoke(
            "project.py", ["--project", "does-not-exist"], capture=True
        )

        self.assertNotEqual(process.returncode, 0)

    def test_cli_invoke_success_returns_zero(self):

        from sql_toolkit import cli

        process = cli.invoke("postgres_ast.py", ["selftest"], capture=True)

        self.assertEqual(process.returncode, 0)

    def test_docker_disallowed_action_still_raises(self):

        with self.assertRaises(ValueError):
            docker_doctor.run_command("rm -rf /")


if __name__ == "__main__":
    unittest.main()
