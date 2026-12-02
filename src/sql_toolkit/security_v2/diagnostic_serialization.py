"""Size-limited JSON export for security diagnostic reports."""

import json
from collections import Counter

from .diagnostic_catalog import get_rule
from .diagnostic_model import (
    DiagnosticLimits,
    DiagnosticSource,
    UnifiedDiagnosticReport,
)


class DiagnosticResponseLimitError(ValueError):
    """The report metadata cannot fit the response budget."""


def evidence_payload(evidence):
    return {
        "file": evidence.file,
        "line": evidence.line,
        "column": evidence.column,
        "offset": evidence.offset,
        "statement_type": evidence.statement_type,
    }


def entry_payload(entry):
    finding = entry.finding
    identity = finding.identity
    rule = get_rule(finding.rule_id)

    return {
        "source": str(entry.source),
        "rule_id": finding.rule_id,
        "category": (
            rule.category if rule else "unknown"
        ),
        "identity": {
            "kind": identity.kind,
            "schema": identity.schema,
            "name": identity.name,
            "signature": identity.signature,
            "generation": identity.generation,
        },
        "kind": str(finding.kind),
        "severity": str(finding.severity),
        "confidence": str(finding.confidence),
        "message": finding.message,
        "direction": (
            str(entry.direction)
            if entry.direction is not None
            else None
        ),
        "evidence": [
            evidence_payload(item)
            for item in finding.evidence
        ],
        "limitations": finding.limitations,
    }


def encode(payload):
    return json.dumps(
        payload,
        ensure_ascii=True,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def serialize_report(report, limits=None):
    if not isinstance(
        report, UnifiedDiagnosticReport
    ):
        raise TypeError("UnifiedDiagnosticReport required")

    if limits is None:
        limits = DiagnosticLimits()

    if not isinstance(limits, DiagnosticLimits):
        raise TypeError("DiagnosticLimits required")

    reasons = set(report.reasons)

    entries = report.entries[
        :limits.max_findings
    ]

    if len(entries) != len(report.entries):
        reasons.add("serialization_finding_limit")

    counts = Counter(
        str(item.finding.severity)
        for item in report.entries
    )

    metadata = {
        "schema_version": "1.0",
        "scope": "historical_migrations",
        "sources": report.sources,
        "examined": report.examined,
        "duplicates": report.duplicates,
        "total_findings": len(report.entries),
        "severity_counts_before_serialization": dict(
            sorted(counts.items())
        ),
        "effective_permissions_verified": False,
        "tenant_isolation_verified": False,
        "live_database_verified": False,
        "sql_executed": False,
        "database_modified": False,
    }

    def assemble(selected, truncated):
        final_reasons = set(reasons)

        if truncated:
            final_reasons.add(
                "response_bytes_limit"
            )

        current = []
        historical = []

        for entry, encoded in selected:
            target = (
                historical
                if entry.source == DiagnosticSource.CHANGE
                else current
            )

            target.append(encoded)

        envelope = dict(metadata)

        envelope.update({
            "complete": (
                report.complete
                and not final_reasons
            ),
            "reasons": sorted(final_reasons),
            "returned_findings": len(selected),
            "omitted_findings": (
                len(report.entries) - len(selected)
            ),
            "current_findings": [],
            "historical_changes": [],
        })

        # Assemble explicit JSON fields without
        # searching or replacing serialized content.
        fields = []

        for key, value in sorted(envelope.items()):
            if key == "current_findings":
                encoded_value = (
                    b"[" + b",".join(current) + b"]"
                )
            elif key == "historical_changes":
                encoded_value = (
                    b"[" + b",".join(historical) + b"]"
                )
            else:
                encoded_value = encode(value)

            fields.append(
                encode(key) + b":" + encoded_value
            )

        return b"{" + b",".join(fields) + b"}"

    selected = []
    entry_bytes = 0

    # Reserve a conservative metadata margin before
    # serializing entries into the bounded output.
    base = assemble([], bool(entries))

    if len(base) > limits.max_response_bytes:
        raise DiagnosticResponseLimitError(
            "Response metadata exceeds byte budget"
        )

    margin = 64
    truncated = False

    for entry in entries:
        encoded = encode(entry_payload(entry))

        projected = (
            len(base)
            + entry_bytes
            + len(encoded)
            + margin
            + 1
        )

        if projected > limits.max_response_bytes:
            truncated = True
            break

        selected.append((entry, encoded))
        entry_bytes += len(encoded) + 1

    raw = assemble(selected, truncated)

    if len(raw) > limits.max_response_bytes:
        raise DiagnosticResponseLimitError(
            "Response exceeds byte budget"
        )

    return raw.decode("utf-8")
