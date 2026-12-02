"""Local migration loading and CLI integration tests."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from sql_toolkit.security_v2.cli import main
from sql_toolkit.security_v2.limits import SecurityLimits
from sql_toolkit.security_v2.project_loader import load_migrations

TABLE = "CREATE TABLE public.example (id bigint);"


class ProjectLoaderTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, source=TABLE):
        path = self.root / name
        path.write_text(source, encoding="utf-8")
        return path

    def test_empty_directory(self):
        result = load_migrations(self.root)
        self.assertTrue(result.complete)
        self.assertEqual(result.files_loaded, 0)

    def test_single_migration(self):
        self.write("001.sql")
        result = load_migrations(self.root)

        self.assertTrue(result.complete)
        self.assertEqual(result.files_loaded, 1)
        self.assertEqual(result.migrations[0].source, TABLE)

    def test_order_is_deterministic(self):
        self.write("003.sql")
        self.write("001.sql")
        self.write("002.sql")

        result = load_migrations(self.root)

        self.assertEqual(
            tuple(item.filename for item in result.migrations),
            ("001.sql", "002.sql", "003.sql"),
        )

    def test_ignore_non_sql(self):
        self.write("notes.txt")

        result = load_migrations(self.root)

        self.assertEqual(result.files_loaded, 0)

    def test_missing_directory(self):
        result = load_migrations(
            self.root / "missing"
        )

        self.assertFalse(result.complete)

    def test_file_is_not_directory(self):
        path = self.write("001.sql")

        self.assertFalse(
            load_migrations(path).complete
        )

    def test_file_limit(self):
        self.write("001.sql")
        self.write("002.sql")

        result = load_migrations(
            self.root,
            SecurityLimits(max_files=1),
        )

        self.assertFalse(result.complete)

        self.assertIn(
            "migration_file_limit",
            result.reasons,
        )

    def test_byte_limit(self):
        self.write("001.sql")

        result = load_migrations(
            self.root,
            SecurityLimits(max_bytes=1),
        )

        self.assertFalse(result.complete)

        self.assertIn(
            "migration_byte_limit",
            result.reasons,
        )

    def test_cumulative_byte_limit(self):
        self.write("001.sql")
        self.write("002.sql")

        result = load_migrations(
            self.root,
            SecurityLimits(max_bytes=len(TABLE)),
        )

        self.assertFalse(result.complete)
        self.assertEqual(result.files_loaded, 1)

    def test_invalid_utf8(self):
        (self.root / "001.sql").write_bytes(
            bytes([255, 254, 253])
        )

        result = load_migrations(self.root)

        self.assertIn(
            "migration_encoding_invalid",
            result.reasons,
        )

    def test_directory_named_sql_rejected(self):
        (self.root / "example.sql").mkdir()

        result = load_migrations(self.root)

        self.assertFalse(result.complete)

    def test_symlink_rejected_when_supported(self):
        target = self.write("source.txt")
        link = self.root / "001.sql"

        try:
            link.symlink_to(target)
        except OSError:
            self.skipTest("Symlinks unavailable")

        result = load_migrations(self.root)

        self.assertIn(
            "migration_symlink_rejected",
            result.reasons,
        )

    def test_bytes_read(self):
        self.write("001.sql")

        result = load_migrations(self.root)

        self.assertEqual(
            result.bytes_read,
            len(TABLE.encode("utf-8")),
        )


class CliTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, source):
        (self.root / "001.sql").write_text(
            source,
            encoding="utf-8",
        )

    def invoke(self, *options):
        stdout = io.StringIO()
        stderr = io.StringIO()

        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main([
                "--migrations",
                str(self.root),
                *options,
            ])

        return code, stdout.getvalue()

    def test_no_finding_exit_code(self):
        self.write(
            "CREATE FUNCTION public.example() "
            "RETURNS integer LANGUAGE sql "
            "AS 'SELECT 1';"
        )

        code, raw = self.invoke()

        self.assertEqual(code, 0)

        self.assertTrue(
            json.loads(raw)["complete"]
        )

    def test_findings_exit_code(self):
        self.write(TABLE)
        code, raw = self.invoke()

        self.assertEqual(code, 2)

        self.assertTrue(
            json.loads(raw)["current_findings"]
        )

    def test_empty_directory_exit_code(self):
        code, raw = self.invoke()

        self.assertEqual(code, 2)

        self.assertFalse(
            json.loads(raw)["complete"]
        )

    def test_incomplete_sql(self):
        self.write("CREATE TABLE")

        code, raw = self.invoke()

        self.assertEqual(code, 2)

        self.assertFalse(
            json.loads(raw)["complete"]
        )

    def test_bounded_response(self):
        self.write(TABLE)

        code, raw = self.invoke(
            "--max-response-bytes",
            "1200",
        )

        self.assertEqual(code, 2)

        self.assertLessEqual(
            len(raw.encode("utf-8")),
            1200,
        )

    def test_loader_failure_is_partial(self):
        self.write(TABLE)

        code, raw = self.invoke(
            "--max-bytes", "1"
        )

        payload = json.loads(raw)

        self.assertEqual(code, 2)
        self.assertFalse(payload["complete"])

        self.assertIn(
            "migration_byte_limit",
            payload["reasons"],
        )

    def test_no_sql_execution_claim(self):
        self.write(TABLE)

        _, raw = self.invoke()

        payload = json.loads(raw)

        for key in (
            "sql_executed",
            "database_modified",
            "live_database_verified",
            "effective_permissions_verified",
        ):
            self.assertFalse(payload[key])

    def test_repeatable_cli(self):
        self.write(TABLE)

        self.assertEqual(
            self.invoke(),
            self.invoke(),
        )


if __name__ == "__main__":
    unittest.main()
