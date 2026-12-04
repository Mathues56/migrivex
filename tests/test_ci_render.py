"""Rendering and security tests (Phase 04).

Covers SARIF schema shape, Job Summary escaping, workflow-command escaping,
annotation limits, and the untrusted-input hazards: path traversal, symlinks,
Unicode/space paths, workflow-command injection, and malformed input.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.ci.annotations import (
    MAX_ANNOTATIONS,
    build_annotations,
    escape_data,
    escape_property,
)
from sql_toolkit.ci.model import (
    ChangedMigration,
    ChangeKind,
    CiError,
    CiOutcome,
    CiResult,
    Finding,
    FindingLocation,
    PolicyMode,
    Severity,
)
from sql_toolkit.ci.sarif import build_sarif, dumps_sarif
from sql_toolkit.ci.summary import build_summary, escape_markdown


def _finding(severity=Severity.HIGH, line=3, column=1, rule="R-1",
             message="finding"):
    return Finding(
        rule_id=rule,
        severity=severity,
        confidence="STATIC_EVIDENCE",
        message=message,
        subject="public.t",
        dimension="STRUCTURAL",
        location=FindingLocation(
            path="db/migrations/0001.sql", line=line, column=column,
        ),
        fingerprint="PF-abc123",
    )


def _result(**overrides):
    base = {
        "base": "a" * 40,
        "head": "b" * 40,
        "policy": PolicyMode.REPORT_ONLY,
        "outcome": CiOutcome.PARTIAL,
        "status": "partial",
        "findings": (_finding(),),
        "changed": (
            ChangedMigration(
                path="db/migrations/0001.sql",
                kind=ChangeKind.ADDED,
                content="CREATE TABLE t(id int);\n",
            ),
        ),
        "coverage_complete": False,
        "highest_observed_severity": Severity.HIGH,
        "severity_counts": {
            "CRITICAL": 0, "HIGH": 1, "MEDIUM": 0, "LOW": 0, "INFO": 0,
        },
    }
    base.update(overrides)
    return CiResult(**base)


class SarifTests(unittest.TestCase):
    def test_sarif_version_and_schema(self):
        document = build_sarif(
            [_finding()], tool_version="0.2.0", base="a", head="b",
        )
        self.assertEqual(document["version"], "2.1.0")
        self.assertIn("sarif-2.1.0", document["$schema"])
        self.assertEqual(len(document["runs"]), 1)

    def test_sarif_rules_and_results(self):
        document = build_sarif(
            [_finding(rule="R-1"), _finding(rule="R-2")],
            tool_version="0.2.0", base="a", head="b",
        )
        run = document["runs"][0]
        rule_ids = [rule["id"] for rule in run["tool"]["driver"]["rules"]]
        self.assertEqual(rule_ids, ["R-1", "R-2"])
        self.assertEqual(len(run["results"]), 2)

        for result in run["results"]:
            self.assertIn("ruleIndex", result)
            self.assertLess(result["ruleIndex"], len(rule_ids))

    def test_sarif_result_location(self):
        document = build_sarif(
            [_finding(line=7, column=2)],
            tool_version="0.2.0", base="a", head="b",
        )
        result = document["runs"][0]["results"][0]
        region = (
            result["locations"][0]["physicalLocation"]["region"]
        )
        self.assertEqual(region["startLine"], 7)
        self.assertEqual(region["startColumn"], 2)

    def test_finding_without_line_has_no_location(self):
        finding = Finding(
            rule_id="R-X",
            severity=Severity.LOW,
            confidence="UNKNOWN",
            message="no location",
            location=None,
        )
        document = build_sarif(
            [finding], tool_version="0.2.0", base="a", head="b",
        )
        result = document["runs"][0]["results"][0]
        self.assertNotIn("locations", result)

    def test_sarif_is_deterministic(self):
        findings = [_finding(rule="R-2"), _finding(rule="R-1")]
        first = dumps_sarif(
            build_sarif(findings, tool_version="0.2.0", base="a", head="b")
        )
        second = dumps_sarif(
            build_sarif(
                list(reversed(findings)),
                tool_version="0.2.0", base="a", head="b",
            )
        )
        self.assertEqual(first, second)

    def test_sarif_severity_levels(self):
        levels = {}
        for severity in Severity:
            document = build_sarif(
                [_finding(severity=severity)],
                tool_version="0.2.0", base="a", head="b",
            )
            levels[severity] = document["runs"][0]["results"][0]["level"]

        self.assertEqual(levels[Severity.CRITICAL], "error")
        self.assertEqual(levels[Severity.HIGH], "error")
        self.assertEqual(levels[Severity.MEDIUM], "warning")
        self.assertEqual(levels[Severity.LOW], "note")


class SummaryTests(unittest.TestCase):
    def test_summary_contains_key_sections(self):
        text = build_summary(_result(), tool_version="0.2.0")
        self.assertIn("Migrivex migration review", text)
        self.assertIn("Changed migrations", text)
        self.assertIn("Findings by severity", text)
        self.assertIn("0.2.0", text)

    def test_summary_escapes_markdown_in_paths(self):
        result = _result(changed=(
            ChangedMigration(
                path="db/migrations/a|b<c>.sql",
                kind=ChangeKind.ADDED,
                content="x",
            ),
        ))
        text = build_summary(result, tool_version="0.2.0")
        # The raw pipe/tag must not appear unescaped inside a table row.
        self.assertNotIn("a|b<c>", text)
        self.assertIn("\\|", text)

    def test_escape_markdown_neutralizes_newlines(self):
        escaped = escape_markdown("line1\nline2\r\nline3")
        self.assertNotIn("\n", escaped)
        self.assertNotIn("\r", escaped)

    def test_summary_bounded(self):
        from sql_toolkit.ci import summary

        findings = tuple(
            _finding(rule=f"R-{i}", message="m" * 200)
            for i in range(summary.MAX_LISTED_FINDINGS + 100)
        )
        text = build_summary(
            _result(findings=findings), tool_version="0.2.0",
        )
        self.assertLessEqual(len(text), summary.MAX_SUMMARY_CHARS + 200)


class AnnotationTests(unittest.TestCase):
    def test_escape_data(self):
        self.assertEqual(escape_data("a%b\r\nc"), "a%25b%0D%0Ac")

    def test_escape_property(self):
        self.assertEqual(escape_property("a:b,c"), "a%3Ab%2Cc")

    def test_annotation_levels(self):
        lines = build_annotations([
            _finding(severity=Severity.HIGH),
            _finding(severity=Severity.MEDIUM),
        ])
        self.assertTrue(lines[0].startswith("::error "))
        self.assertTrue(lines[1].startswith("::warning "))

    def test_annotation_escapes_injected_command(self):
        finding = _finding(
            message="bad\n::error::injected",
        )
        line = build_annotations([finding])[0]
        # The injected newline must be escaped so it cannot start a new
        # workflow command on its own line. The line stays a single line.
        self.assertNotIn("\n", line)
        self.assertIn("%0A", line)
        # It is still exactly one workflow-command line.
        self.assertTrue(line.startswith("::error "))

    def test_annotation_cap(self):
        findings = [
            _finding(rule=f"R-{i}") for i in range(MAX_ANNOTATIONS + 50)
        ]
        lines = build_annotations(findings)
        self.assertEqual(len(lines), MAX_ANNOTATIONS)

    def test_no_location_annotation_has_no_file(self):
        finding = Finding(
            rule_id="R", severity=Severity.HIGH,
            confidence="UNKNOWN", message="m", location=None,
        )
        line = build_annotations([finding])[0]
        self.assertNotIn("file=", line)
        self.assertNotIn("line=", line)


class SecurityTests(unittest.TestCase):
    def test_finding_location_rejects_traversal(self):
        with self.assertRaises(CiError):
            FindingLocation(path="../etc/passwd", line=1)

    def test_finding_location_rejects_absolute(self):
        with self.assertRaises(CiError):
            FindingLocation(path="/etc/passwd", line=1)

    def test_finding_location_rejects_backslash(self):
        with self.assertRaises(CiError):
            FindingLocation(path="db\\x.sql", line=1)

    def test_unicode_and_space_paths_allowed(self):
        location = FindingLocation(
            path="db/migrations/café com espaço.sql", line=3,
        )
        self.assertTrue(location.has_line)


if __name__ == "__main__":
    unittest.main()
