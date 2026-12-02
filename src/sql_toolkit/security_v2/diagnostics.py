"""Deterministic consolidation of security diagnostics."""

from .diagnostic_catalog import (
    expected_rule_source,
    get_rule,
)
from .diagnostic_model import (
    DiagnosticBatch,
    DiagnosticEntry,
    DiagnosticLimits,
    DiagnosticSource,
    UnifiedDiagnosticReport,
)
from .model import Severity

SEVERITY_ORDER = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}


def batch_from_report(source, report):
    if not isinstance(source, DiagnosticSource):
        raise TypeError("DiagnosticSource required")

    if source == DiagnosticSource.CHANGE:
        entries = tuple(
            DiagnosticEntry(
                source=source,
                finding=item.finding,
                direction=item.direction,
            )
            for item in report.changes
        )

    else:
        entries = tuple(
            DiagnosticEntry(
                source=source,
                finding=item,
            )
            for item in report.findings
        )

    return DiagnosticBatch(
        source=source,
        entries=entries,
        complete=report.complete,
        reasons=report.reasons,
    )


def identity_key(identity):
    return (
        identity.kind,
        identity.schema or "",
        identity.name,
        identity.signature is not None,
        identity.signature or (),
        identity.generation or 0,
    )


def evidence_key(evidence):
    return (
        evidence.file,
        evidence.line,
        evidence.column,
        evidence.offset,
        evidence.statement_type,
    )


def diagnostic_key(entry):
    finding = entry.finding

    return (
        str(entry.source),
        finding.rule_id,
        identity_key(finding.identity),
        str(finding.kind),
        str(finding.severity),
        str(finding.confidence),
        finding.message,
        tuple(
            sorted(
                evidence_key(item)
                for item in finding.evidence
            )
        ),
        tuple(sorted(finding.limitations)),
        str(entry.direction or ""),
    )


def diagnostic_sort_key(entry):
    return (
        SEVERITY_ORDER[entry.finding.severity],
        diagnostic_key(entry),
    )


class DiagnosticCollector:
    """Merge reports without consuming ingestion resources."""

    def __init__(self, limits=None):
        self.limits = (
            DiagnosticLimits()
            if limits is None
            else limits
        )

        if not isinstance(
            self.limits, DiagnosticLimits
        ):
            raise TypeError("DiagnosticLimits required")

    def collect(self, batches, required_sources=()):
        if not isinstance(batches, tuple):
            raise TypeError("Immutable batches required")

        if not isinstance(required_sources, tuple):
            raise TypeError("Immutable sources required")

        if not all(
            isinstance(source, DiagnosticSource)
            for source in required_sources
        ):
            raise ValueError("Invalid required source")

        if not all(
            isinstance(batch, DiagnosticBatch)
            for batch in batches
        ):
            raise TypeError("DiagnosticBatch required")

        entries = []
        seen = set()
        sources = set()
        reasons = set()

        examined = 0
        duplicates = 0
        stopped = False

        for batch in batches:
            sources.add(str(batch.source))

            if not batch.complete:
                reasons.add(
                    f"{batch.source}:incomplete"
                )

            reasons.update(
                f"{batch.source}:{reason}"
                for reason in batch.reasons
            )

        for source in required_sources:
            if str(source) not in sources:
                reasons.add(
                    f"{source}:source_missing"
                )

        for batch in batches:
            for entry in batch.entries:
                if examined >= self.limits.max_examined:
                    reasons.add(
                        "diagnostic_examination_limit"
                    )

                    stopped = True
                    break

                examined += 1

                rule = get_rule(entry.finding.rule_id)

                if rule is None:
                    reasons.add(
                        "unregistered_rule"
                    )
                    continue

                if expected_rule_source(rule) != str(
                    entry.source
                ):
                    reasons.add(
                        "rule_source_mismatch"
                    )
                    continue

                key = diagnostic_key(entry)

                if key in seen:
                    duplicates += 1
                    continue

                seen.add(key)
                entries.append(entry)

            if stopped:
                break

        entries.sort(key=diagnostic_sort_key)

        if len(entries) > self.limits.max_findings:
            reasons.add("diagnostic_finding_limit")

            entries = entries[
                :self.limits.max_findings
            ]

        return UnifiedDiagnosticReport(
            entries=tuple(entries),
            examined=examined,
            duplicates=duplicates,
            complete=not reasons,
            reasons=tuple(sorted(reasons)),
            sources=tuple(sorted(sources)),
        )
