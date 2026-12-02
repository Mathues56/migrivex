"""Security Intelligence V2 MCP integration tests."""

import json
import tempfile
import unittest
from pathlib import Path

from sql_toolkit.security_v2.mcp_adapter import (
    security_review_v2,
)


class SecurityMcpTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.directory = self.root / "migrations"
        self.directory.mkdir()

    def write(self, source):
        path = self.directory / "001.sql"
        path.write_text(source, encoding="utf-8")

    def review(self, **options):
        return security_review_v2(
            self.root, **options
        )

    def test_valid_analysis(self):
        self.write(
            "CREATE TABLE public.example (id bigint);"
        )

        result = self.review()

        self.assertEqual(
            result["tool"],
            "sql-toolkit-security-v2",
        )

        self.assertEqual(
            result["status"], "analyzed"
        )

    def test_findings_present(self):
        self.write(
            "CREATE TABLE public.example (id bigint);"
        )

        result = self.review()

        self.assertTrue(
            result["current_findings"]
        )

    def test_unknown_profile_default(self):
        self.write(
            "CREATE TABLE public.example (id bigint);"
        )

        self.assertEqual(
            self.review()["environment_profile"],
            "unknown",
        )

    def test_invalid_profile(self):
        result = self.review(
            profile="invalid"
        )

        self.assertEqual(
            result["status"], "blocked"
        )

    def test_invalid_limits(self):
        for value in (0, -1, 1001, True, "10"):
            with self.subTest(value=value):
                result = self.review(limit=value)

                self.assertEqual(
                    result["status"],
                    "blocked",
                )

    def test_ambiguous_directories(self):
        (self.root / "db" / "migrations").mkdir(
            parents=True
        )

        result = self.review()

        self.assertEqual(
            result["status"], "blocked"
        )

    def test_missing_directory(self):
        self.directory.rmdir()

        result = self.review()

        self.assertEqual(
            result["status"], "blocked"
        )

    def test_empty_directory(self):
        result = self.review()

        self.assertEqual(
            result["status"], "empty"
        )

        self.assertFalse(result["complete"])

    def test_invalid_sql_is_partial(self):
        self.write("CREATE TABLE")

        result = self.review()

        self.assertEqual(
            result["status"], "partial"
        )

        self.assertFalse(result["complete"])

    def test_symlink_directory_rejected(self):
        self.directory.rmdir()

        outside = self.root / "outside"
        outside.mkdir()

        try:
            self.directory.symlink_to(
                outside,
                target_is_directory=True,
            )
        except OSError:
            self.skipTest("Symlinks unavailable")

        result = self.review()

        self.assertEqual(
            result["status"], "blocked"
        )

    def test_response_limit(self):
        self.write(
            "CREATE TABLE public.example (id bigint);"
        )

        result = self.review()

        encoded = json.dumps(
            result,
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode("utf-8")

        self.assertLessEqual(
            len(encoded),
            200000,
        )

    def test_finding_limit(self):
        self.write(
            "CREATE TABLE public.first (id bigint);"
            "CREATE TABLE public.second (id bigint);"
        )

        result = self.review(limit=1)

        self.assertLessEqual(
            result["returned_findings"], 1
        )

        self.assertFalse(result["complete"])

    def test_no_execution_claim(self):
        self.write(
            "CREATE TABLE public.example (id bigint);"
        )

        result = self.review()

        for key in (
            "sql_executed",
            "database_modified",
            "live_database_verified",
            "effective_permissions_verified",
            "tenant_isolation_verified",
        ):
            self.assertFalse(result[key])

    def test_repeatability(self):
        self.write(
            "CREATE TABLE public.example (id bigint);"
        )

        self.assertEqual(
            self.review(),
            self.review(),
        )

    def test_supabase_without_api_configuration(self):
        self.write(
            "CREATE TABLE public.example (id bigint);"
        )

        result = self.review(
            profile="supabase_managed"
        )

        self.assertFalse(result["complete"])

        self.assertTrue(
            any(
                "api_state_unknown" in reason
                for reason in result["reasons"]
            )
        )


if __name__ == "__main__":
    unittest.main()
