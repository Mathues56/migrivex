"""Run Bandit and accept only the reviewed subprocess findings.

The complete Bandit JSON is printed so findings remain visible in CI.
Any added, removed, moved, or reclassified finding fails the gate.
"""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

REVIEWED = Counter({
    ("src/sql_toolkit/cli.py", "B404", 17, "LOW", "HIGH"): 1,
    ("src/sql_toolkit/cli.py", "B603", 94, "LOW", "HIGH"): 1,
    ("src/sql_toolkit/docker_doctor.py", "B404", 4, "LOW", "HIGH"): 1,
    ("src/sql_toolkit/docker_doctor.py", "B603", 63, "LOW", "HIGH"): 1,
})


def findings(report):
    results = report.get("results")
    if not isinstance(results, list):
        raise ValueError("Bandit results missing")
    if report.get("errors"):
        raise ValueError("Bandit reported scan errors")
    totals = report.get("metrics", {}).get("_totals", {})
    if totals.get("nosec") != 0 or totals.get("skipped_tests") != 0:
        raise ValueError("Bandit checks were suppressed")

    return Counter(
        (
            item["filename"].replace("\\", "/").removeprefix("./"),
            item["test_id"],
            item["line_number"],
            item["issue_severity"],
            item["issue_confidence"],
        )
        for item in results
    )


def review(report):
    actual = findings(report)
    return actual == REVIEWED, actual - REVIEWED, REVIEWED - actual


def main():
    process = subprocess.run(
        [sys.executable, "-m", "bandit", "-r", "src", "-f", "json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        check=False,
        timeout=180,
    )

    print(process.stdout, end="")
    print(process.stderr, end="", file=sys.stderr)

    if process.returncode not in (0, 1):
        print("Bandit execution failed", file=sys.stderr)
        return 1

    try:
        accepted, added, missing = review(json.loads(process.stdout))
    except (ValueError, KeyError, TypeError):
        print("Bandit report could not be verified", file=sys.stderr)
        return 1

    if not accepted:
        print(f"Unexpected findings: {list(added.elements())}", file=sys.stderr)
        print(f"Reviewed findings changed: {list(missing.elements())}", file=sys.stderr)
        return 1

    print("Only the four findings reviewed in SECURITY.md remain.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
