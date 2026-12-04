"""CI serialization and exit codes (Phase 04).

The JSON document is compact, sorted and ASCII-safe, and the exit codes are
stable and documented:

    0  analysis completed and the policy passed
    1  operational/setup error (bad revision, missing directory, Git failure)
    2  policy violation
    3  analysis completed but was partial (incomplete coverage)
    4  invalid request (bad arguments, unknown policy)

The distinction matters: a caller must be able to tell "passed" from
"partial" from "policy violation" without parsing free text. ``must_pass`` is
convenient for a shell ``if``; the numeric codes are the contract.
"""

import json

from .model import CiOutcome, CiResult

EXIT_OK = 0
EXIT_SETUP_ERROR = 1
EXIT_POLICY_VIOLATION = 2
EXIT_PARTIAL = 3
EXIT_USAGE = 4

#: Outcome -> exit code. Operational ``SETUP_ERROR``/``USAGE_ERROR`` are set
#: explicitly by the caller when they can tell the two apart.
_OUTCOME_EXIT = {
    CiOutcome.PASSED: EXIT_OK,
    CiOutcome.POLICY_VIOLATION: EXIT_POLICY_VIOLATION,
    CiOutcome.PARTIAL: EXIT_PARTIAL,
    CiOutcome.SETUP_ERROR: EXIT_SETUP_ERROR,
    CiOutcome.USAGE_ERROR: EXIT_USAGE,
}


def exit_code(result):
    if not isinstance(result, CiResult):
        raise TypeError("CiResult required")

    return _OUTCOME_EXIT[result.outcome]


def dumps(document):
    """Compact, sorted, ASCII-safe JSON for a CI document."""

    return json.dumps(
        document,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    )


def write_json(document, stream):
    stream.write(dumps(document))
    stream.write("\n")


def usage_error(command, reason):
    """The JSON document for a usage error, plus its exit code."""

    return (
        {
            "tool": "migrivex-ci",
            "command": command,
            "status": "blocked",
            "outcome": str(CiOutcome.USAGE_ERROR),
            "reason": reason,
            "sql_executed": False,
            "database_modified": False,
        },
        EXIT_USAGE,
    )


__all__ = [
    "EXIT_OK",
    "EXIT_PARTIAL",
    "EXIT_POLICY_VIOLATION",
    "EXIT_SETUP_ERROR",
    "EXIT_USAGE",
    "dumps",
    "exit_code",
    "usage_error",
    "write_json",
]
