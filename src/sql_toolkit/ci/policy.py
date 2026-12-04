"""Policy evaluation (Phase 04).

Turns findings plus coverage into a stable :class:`CiOutcome`. The policy is
intentionally conservative and explicit:

- ``report-only`` never fails on findings. It fails only when the run could
  not be performed (setup or usage error). It never treats a partial analysis
  as an approval — the result still states ``status: partial`` and
  ``coverage_complete: false``.
- ``fail-on-high`` fails when a HIGH or CRITICAL finding is observed.
- ``fail-on-critical`` fails when a CRITICAL finding is observed.

``fail-on-incomplete`` (orthogonal to the mode) escalates an incomplete
analysis to a policy violation, so a project that wants a strict gate can
refuse to pass on unknown coverage. It is off by default.

An incomplete analysis never becomes ``passed`` silently: with the default of
``fail-on-incomplete = False`` it reports ``partial``, and with it enabled it
reports a policy violation with the reason ``incomplete_analysis``.
"""

from .model import CiOutcome, PolicyMode, Severity

#: Findings at or above this severity fail a ``fail-on-high`` gate.
_HIGH_OR_ABOVE = frozenset({Severity.CRITICAL, Severity.HIGH})

#: Findings at or above this severity fail a ``fail-on-critical`` gate.
_CRITICAL_ONLY = frozenset({Severity.CRITICAL})


def _violating_findings(findings, threshold):
    return tuple(
        item for item in findings if item.severity in threshold
    )


def evaluate(findings, coverage_complete, policy, fail_on_incomplete=False):
    """Return ``(outcome, reason, violating_findings)``.

    ``policy`` must be a :class:`PolicyMode`. ``fail_on_incomplete`` only
    matters when the coverage is incomplete.
    """

    if not isinstance(policy, PolicyMode):
        raise TypeError("PolicyMode required")

    threshold = {
        PolicyMode.REPORT_ONLY: frozenset(),
        PolicyMode.FAIL_ON_HIGH: _HIGH_OR_ABOVE,
        PolicyMode.FAIL_ON_CRITICAL: _CRITICAL_ONLY,
    }[policy]

    violating = _violating_findings(findings, threshold)

    if violating:
        return (
            CiOutcome.POLICY_VIOLATION,
            f"{len(violating)} finding(s) at or above the {policy} threshold",
            violating,
        )

    if not coverage_complete:
        if fail_on_incomplete:
            return (
                CiOutcome.POLICY_VIOLATION,
                "incomplete_analysis",
                (),
            )
        return (
            CiOutcome.PARTIAL,
            "incomplete_analysis",
            (),
        )

    return (CiOutcome.PASSED, None, ())


__all__ = ["evaluate"]
