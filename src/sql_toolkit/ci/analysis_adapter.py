"""Analysis adapter: run the existing engines over changed migrations.

This module is a thin, honest bridge between change detection and the
Migration Preflight V2 engine (Engine 04), which already consolidates AST,
structural state, operations, dependencies, compatibility, integrity, locks
and security impact. It does not rebuild any engine and does not add a
seventh one.

For each candidate migration it:

- builds the base history from the migration directory at the base commit
  (everything except the candidate), plus any candidates that precede it in
  the apply sequence;
- runs the preflight engine and validates its versioned JSON contract;
- maps the engine's findings to the CI :class:`Finding` model, preserving
  rule id, severity, confidence, subject, dimension and evidence location.

A candidate that the engine cannot analyze yields no findings and a recorded
reason; it is never silently dropped and never counted as clean.
"""

import json

from . import git
from .migration_selection import filename_of, select_candidates
from .model import (
    CiError,
    Finding,
    FindingLocation,
    Severity,
)

#: Engine severity vocabulary, mapped to the CI severity enum. The mapping is
#: one-to-one on purpose: the CI layer never reclassifies an engine finding.
_SEVERITY = {
    "CRITICAL": Severity.CRITICAL,
    "HIGH": Severity.HIGH,
    "MEDIUM": Severity.MEDIUM,
    "LOW": Severity.LOW,
    "INFO": Severity.INFO,
}


def _location(path, evidence):
    """Pick the first evidence entry that has a real line, else ``None``."""

    for item in evidence:
        if not isinstance(item, dict):
            continue

        file = item.get("file")
        line = item.get("line")
        column = item.get("column")

        if not isinstance(file, str) or not file:
            continue

        if type(line) is not int or line < 1:
            continue

        if type(column) is not int or column < 1:
            continue

        try:
            return FindingLocation(
                path=path, line=line, column=column,
            )
        except CiError:
            continue

    return None


def _fingerprint(report):
    value = report.get("finding_id")

    if isinstance(value, str):
        return value

    return ""


def _map_findings(payload, path):
    findings = []

    for report in payload.get("findings") or ():
        if not isinstance(report, dict):
            continue

        severity = _SEVERITY.get(str(report.get("severity")))

        if severity is None:
            # An unknown severity is not silently dropped: it is surfaced at
            # the most conservative level with its rule id intact.
            severity = Severity.HIGH

        evidence = report.get("evidence") or ()

        findings.append(Finding(
            rule_id=str(report.get("rule_id") or "unknown"),
            severity=severity,
            confidence=str(report.get("confidence") or "UNKNOWN"),
            message=str(report.get("message") or "preflight finding"),
            subject=str(report.get("subject") or ""),
            dimension=str(report.get("dimension") or ""),
            location=_location(path, evidence),
            fingerprint=_fingerprint(report),
        ))

    return tuple(findings)


def _history_from_directory(root, commit, directory_relative, exclude):
    """Return ``[(filename, source)]`` for the history at ``commit``."""

    names = git.ls_tree(root, commit, directory_relative)
    history = []

    for name in names:
        if name in exclude:
            continue

        source = git.cat_blob(root, commit, f"{directory_relative}/{name}")

        if source is None:
            continue

        history.append((name, source))

    return tuple(history)


def analyze_changes(root, change_set, *, max_findings=2000):
    """Analyze every candidate in ``change_set`` and return CI findings.

    Returns ``(findings, coverage_complete, reasons)``. A candidate that fails
    the engine or its contract contributes a reason and no findings; it never
    converts into a pass.
    """

    from sql_toolkit.preflight_v2.diagnostic_contract import validate_response
    from sql_toolkit.preflight_v2.diagnostic_serialization import (
        serialize_result,
    )
    from sql_toolkit.preflight_v2.preflight_engine import (
        MigrationPreflightEngine,
    )
    from sql_toolkit.preflight_v2.risk_model import DiagnosticLimits

    limits = DiagnosticLimits(
        max_findings=max(1, min(int(max_findings), 20000)),
        max_response_bytes=200000,
    )

    candidates = select_candidates(change_set.changes)

    if not candidates:
        return (), True, ()

    base_history = _history_from_directory(
        root,
        change_set.base,
        change_set.migration_directory,
        exclude={filename_of(item) for item in candidates},
    )

    collected = []
    reasons = []
    coverage_complete = True

    applied = []

    for change in candidates:
        if change.content is None:
            reasons.append(f"{filename_of(change)}:missing_head_content")
            coverage_complete = False
            continue

        filename = filename_of(change)

        # History = base history plus candidates applied before this one.
        history = list(base_history)
        existing = {name for name, _ in history}

        for prior in applied:
            prior_name = filename_of(prior)

            if prior_name in existing or prior.content is None:
                continue

            history.append((prior_name, prior.content))
            existing.add(prior_name)

        history = tuple(history)

        try:
            result = MigrationPreflightEngine(limits).analyze(
                history,
                (filename, change.content),
                context={},
            )
            raw = serialize_result(result, limits)
            violations = validate_response(raw, limits.max_response_bytes)

            if violations:
                reasons.append(f"{filename}:contract_violation")
                coverage_complete = False
                continue

            payload = json.loads(raw)

        except (OSError, ValueError, RuntimeError):
            reasons.append(f"{filename}:analysis_failed")
            coverage_complete = False
            applied.append(change)
            continue

        findings = _map_findings(payload, change.path)
        collected.extend(findings)

        # The engine's own ``coverage_complete`` is authoritative. Its global
        # ``limitations`` are informational and already surface in the result's
        # limitation list, so they are not re-recorded as per-file reasons.
        if not payload.get("coverage_complete", False):
            coverage_complete = False

        applied.append(change)

    # Deterministic order: severity, then rule id, then location.
    collected.sort(
        key=lambda item: (
            item.severity.rank,
            item.rule_id,
            item.location.path if item.location else "",
            item.location.line if item.location else 0,
            item.fingerprint,
        )
    )

    return tuple(collected), coverage_complete, tuple(dict.fromkeys(reasons))


__all__ = ["analyze_changes"]
