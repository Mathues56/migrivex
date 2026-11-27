"""Regression tests for the reviewed Bandit findings gate."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.check_bandit import REVIEWED, review


def report_for(items):
    return {
        "errors": [],
        "metrics": {"_totals": {"nosec": 0, "skipped_tests": 0}},
        "results": [
            {
                "filename": name,
                "test_id": rule,
                "line_number": line,
                "issue_severity": severity,
                "issue_confidence": confidence,
            }
            for name, rule, line, severity, confidence in items
        ],
    }


class BanditGateTests(unittest.TestCase):
    def test_only_reviewed_findings_pass(self):
        accepted, added, missing = review(report_for(REVIEWED.elements()))
        self.assertTrue(accepted)
        self.assertFalse(added)
        self.assertFalse(missing)

    def test_windows_paths_match_reviewed_findings(self):
        report = report_for(REVIEWED.elements())
        for item in report["results"]:
            item["filename"] = item["filename"].replace("/", "\\")
        accepted, _, _ = review(report)
        self.assertTrue(accepted)

    def test_new_finding_fails(self):
        items = list(REVIEWED.elements())
        items.append(("src/sql_toolkit/project.py", "B602", 42, "HIGH", "HIGH"))
        accepted, added, missing = review(report_for(items))
        self.assertFalse(accepted)
        self.assertEqual(sum(added.values()), 1)
        self.assertFalse(missing)

    def test_changed_finding_requires_review(self):
        items = list(REVIEWED.elements())
        name, rule, line, _, confidence = items[0]
        items[0] = (name, rule, line, "MEDIUM", confidence)
        accepted, added, missing = review(report_for(items))
        self.assertFalse(accepted)
        self.assertEqual(sum(added.values()), 1)
        self.assertEqual(sum(missing.values()), 1)

    def test_suppressed_checks_fail(self):
        report = report_for(REVIEWED.elements())
        report["metrics"]["_totals"]["nosec"] = 1
        with self.assertRaises(ValueError):
            review(report)

    def test_scan_errors_fail(self):
        report = report_for(REVIEWED.elements())
        report["errors"] = ["unreadable file"]
        with self.assertRaises(ValueError):
            review(report)


if __name__ == "__main__":
    unittest.main()
