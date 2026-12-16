"""Run Bandit and accept only the reviewed findings.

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
    ("src/sql_toolkit/cli.py", "B404", 18, "LOW", "HIGH"): 1,
    ("src/sql_toolkit/cli.py", "B603", 147, "LOW", "HIGH"): 1,
    ("src/sql_toolkit/docker_doctor.py", "B404", 4, "LOW", "HIGH"): 1,
    ("src/sql_toolkit/docker_doctor.py", "B603", 63, "LOW", "HIGH"): 1,
    # B105: the literal "pass" in PredicateResult.PASS is an expression
    # classification keyword, not a credential. Reviewed false positive.
    ("src/sql_toolkit/security_v2/policy_composition.py",
     "B105", 12, "LOW", "MEDIUM"): 1,
    # B105: the JSON contract's "estimated"/"exact" count modes and a
    # "False" fallback value are compared against tokenizer modes, not
    # credentials. Reviewed false positives.
    ("src/sql_toolkit/context_v3/context_contract.py",
     "B105", 112, "LOW", "MEDIUM"): 1,
    ("src/sql_toolkit/context_v3/context_contract.py",
     "B105", 116, "LOW", "MEDIUM"): 1,
    ("src/sql_toolkit/context_v3/context_contract.py",
     "B105", 397, "LOW", "MEDIUM"): 1,
    # B105: CheckState.PASS = "pass" and the display glyph table use the
    # string "pass" as a state label, not a credential. Reviewed false
    # positives (same class as PredicateResult.PASS above).
    ("src/sql_toolkit/developer/model.py",
     "B105", 24, "LOW", "MEDIUM"): 1,
    ("src/sql_toolkit/developer/diagnostics.py",
     "B105", 29, "LOW", "MEDIUM"): 1,
    # B105: the doctor's state-glyph table uses "pass" as a display label,
    # not a credential. Reviewed false positive (same class as above).
    ("src/sql_toolkit/developer/mcp_commands.py",
     "B105", 298, "LOW", "MEDIUM"): 1,
    # B404/B603: the MCP doctor launches the packaged server with an explicit
    # argument list, shell=False, an inherited environment, a bounded timeout
    # and a controlled shutdown. The command comes from trusted literals, never
    # from a config file. Reviewed.
    ("src/sql_toolkit/developer/mcp_runtime.py",
     "B404", 20, "LOW", "HIGH"): 1,
    ("src/sql_toolkit/developer/mcp_runtime.py",
     "B603", 410, "LOW", "HIGH"): 1,
    # B404/B603/B607: the CI change detector runs Git with an explicit
    # argument list, shell=False, a minimal non-interactive environment and a
    # bounded timeout. Revisions are validated and no command is read from a
    # config file or interpolated into a shell; "git" is resolved from PATH
    # (B607) as in the existing Docker wrapper. Reviewed.
    ("src/sql_toolkit/ci/git.py", "B404", 19, "LOW", "HIGH"): 1,
    ("src/sql_toolkit/ci/git.py", "B603", 127, "LOW", "HIGH"): 1,
    ("src/sql_toolkit/ci/git.py", "B607", 183, "LOW", "HIGH"): 1,
    ("src/sql_toolkit/ci/git.py", "B603", 191, "LOW", "HIGH"): 1,
    # B105: "NO_KEYWORD" is the libpg_query proto enum value meaning a scan
    # token is not a keyword. It is compared against the token name, not a
    # credential. Reviewed false positive (same class as the "pass" labels).
    ("src/sql_toolkit/native_parser/scanner.py",
     "B105", 165, "LOW", "MEDIUM"): 1,
    # B404/B603: the worker supervisor launches the parser worker with an
    # explicit argument list, shell=False, a restricted environment allow-list
    # and bounded timeouts. The command is built from sys.executable and a fixed
    # module name; no shell and no interpolation. Reviewed.
    ("src/sql_toolkit/native_parser/worker_supervisor.py",
     "B404", 22, "LOW", "HIGH"): 1,
    ("src/sql_toolkit/native_parser/worker_supervisor.py",
     "B603", 133, "LOW", "HIGH"): 1,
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

    # bandit prints progress ("Working...") to stdout before the JSON
    # document, so the stream is not pure JSON. Skip to the first opening
    # brace and parse the remainder.
    start = process.stdout.find("{")

    report = None

    if start != -1:
        try:
            candidate = json.loads(process.stdout[start:])
        except ValueError:
            candidate = None

        if isinstance(candidate, dict):
            report = candidate

    if report is None:
        print("Bandit report could not be located", file=sys.stderr)
        return 1

    try:
        accepted, added, missing = review(report)
    except (ValueError, KeyError, TypeError):
        print("Bandit report could not be verified", file=sys.stderr)
        return 1

    if not accepted:
        print(f"Unexpected findings: {list(added.elements())}", file=sys.stderr)
        print(f"Reviewed findings changed: {list(missing.elements())}", file=sys.stderr)
        return 1

    print("Only the reviewed findings documented in SECURITY.md remain.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
