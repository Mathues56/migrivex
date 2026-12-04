"""CI engine orchestrator (Phase 04).

One call runs the whole pipeline over two revisions:

    change detection -> migration selection -> analysis -> policy -> result

It never executes SQL, never connects to a database and never runs code from
the analyzed repository. Operational problems (bad revision, missing
migration directory, Git failure) are turned into a ``blocked`` result with a
stable reason, never a traceback.
"""

from .analysis_adapter import analyze_changes
from .change_detection import detect_changes
from .model import (
    CiError,
    CiOutcome,
    CiResult,
    PolicyMode,
    Severity,
)
from .policy import evaluate


def _severity_counts(findings):
    counts = {str(item): 0 for item in Severity}

    for finding in findings:
        counts[str(finding.severity)] += 1

    return counts


def _highest(findings):
    best = None

    for finding in findings:
        if best is None or finding.severity.rank < best.rank:
            best = finding.severity

    return best


def _blocked(base, head, policy, reason, *, status="blocked"):
    return CiResult(
        base=str(base),
        head=str(head),
        policy=policy,
        outcome=CiOutcome.SETUP_ERROR,
        status=status,
        reason=reason,
    )


def run(root, base="HEAD~1", head="HEAD", *, policy=PolicyMode.REPORT_ONLY,
        fail_on_incomplete=False, max_findings=2000):
    """Run the CI pipeline and return a :class:`CiResult`.

    ``root`` is the project directory (a Git repository). ``base``/``head``
    are revision names. The default policy is conservative (``report-only``).
    """

    if not isinstance(policy, PolicyMode):
        raise CiError("policy must be a PolicyMode")

    try:
        change_set = detect_changes(root, base, head)
    except CiError as error:
        return _blocked(base, head, policy, str(error))

    try:
        findings, coverage_complete, analysis_reasons = analyze_changes(
            root, change_set, max_findings=max_findings,
        )
    except CiError as error:
        return _blocked(
            change_set.base, change_set.head, policy, str(error),
        )
    except (OSError, ValueError, RuntimeError) as error:
        return _blocked(
            change_set.base,
            change_set.head,
            policy,
            f"analysis_failed:{type(error).__name__}",
        )

    # A change set that could not be fully walked is not a complete analysis.
    coverage_complete = bool(coverage_complete and change_set.complete)

    outcome, reason, _violating = evaluate(
        findings, coverage_complete, policy, fail_on_incomplete,
    )

    reasons = tuple(
        dict.fromkeys((*change_set.reasons, *analysis_reasons))
    )

    limitations = (
        "static_analysis_of_declared_text_only",
        "no_sql_executed_and_no_database_contacted",
        "coverage_is_not_a_safety_guarantee",
    )

    return CiResult(
        base=change_set.base,
        head=change_set.head,
        policy=policy,
        outcome=outcome,
        status="ok" if coverage_complete else "partial",
        findings=findings,
        changed=change_set.changes,
        coverage_complete=coverage_complete,
        highest_observed_severity=_highest(findings),
        limitations=limitations,
        reasons=reasons,
        severity_counts=_severity_counts(findings),
        reason=reason,
    )


__all__ = ["run"]
