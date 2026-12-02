"""Bounded, deterministic JSON serialization for a preflight V2 result.

The encoder reuses the discipline established by Motor 03's diagnostic
serialization: compact ASCII JSON, sorted keys, no NaN or Infinity, a
reserved metadata margin, explicit truncation recorded in the response
itself, and a hard :class:`DiagnosticResponseLimitError` when even the
minimal response cannot fit the configured byte budget.

Nothing sensitive is serialized: no SQL text, no credentials, no function
bodies and no absolute filesystem paths beyond the migration filenames the
caller supplied.
"""

import hashlib
import json

from .risk_model import PreflightResult


class DiagnosticResponseLimitError(ValueError):
    """The minimal response cannot fit the configured byte budget."""


def encode(payload):
    return json.dumps(
        payload,
        ensure_ascii=True,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _payload_without_findings(result, extra_limitations=()):
    payload = result.to_payload()

    payload["findings"] = []
    payload["summary"] = {
        **result.summary(),
        "findings": 0,
        "critical": 0,
        "high": 0,
        "medium": 0,
        "low": 0,
        "info": 0,
    }
    payload["highest_observed_severity"] = None
    payload["resource_usage"] = {
        **payload["resource_usage"],
        "findings_returned": 0,
        "findings_omitted": len(result.findings),
    }
    payload["limitations"] = list(dict.fromkeys(
        (*payload["limitations"], *extra_limitations)
    ))

    if result.findings:
        payload["status"] = "partial"
        payload["coverage_complete"] = False

    return payload


def _assemble(result, selected, omitted, extra_limitations):
    payload = result.to_payload()

    payload["findings"] = [item.as_report() for item in selected]

    counts = {str(item): 0 for item in _severity_values()}

    for finding in selected:
        counts[str(finding.severity)] += 1

    summary = payload["summary"]
    summary["findings"] = len(selected)
    summary["critical"] = counts["CRITICAL"]
    summary["high"] = counts["HIGH"]
    summary["medium"] = counts["MEDIUM"]
    summary["low"] = counts["LOW"]
    summary["info"] = counts["INFO"]

    if selected:
        payload["highest_observed_severity"] = str(
            _highest(selected)
        )
    else:
        payload["highest_observed_severity"] = None

    payload["resource_usage"] = {
        **payload["resource_usage"],
        "findings_returned": len(selected),
        "findings_omitted": omitted,
    }

    payload["limitations"] = list(dict.fromkeys(
        (*payload["limitations"], *extra_limitations)
    ))

    # The serializer is the last component to run, so it reports its own
    # outcome in the payload: complete when every finding was carried, and
    # explicitly partial when the byte budget forced an omission.
    coverage = payload["coverage"]

    for entry in coverage:
        if entry["domain"] == "diagnostics" and omitted:
            entry["state"] = "PARTIAL"
            entry["reasons"] = list(dict.fromkeys(
                (*entry["reasons"], "response_truncated")
            ))
        elif entry["domain"] == "serialization":
            if omitted:
                entry["state"] = "PARTIAL"
                entry["reasons"] = list(dict.fromkeys(
                    (
                        *entry["reasons"],
                        "findings_omitted_from_response",
                    )
                ))
            else:
                entry["state"] = "COMPLETE_WITHIN_MODEL"
                entry["reasons"] = []

    if omitted:
        payload["status"] = "partial"
        payload["coverage_complete"] = False
        summary["coverage_complete"] = False
    else:
        # Recomputed from the final coverage entries so the flag and the
        # per-domain statements never disagree in the emitted payload.
        complete = all(
            entry["state"] in ("COMPLETE_WITHIN_MODEL", "NOT_APPLICABLE")
            for entry in coverage
        )

        payload["coverage_complete"] = complete
        payload["status"] = "ok" if complete else "partial"
        summary["coverage_complete"] = complete

    return payload


def _severity_values():
    from .risk_model import RiskSeverity

    return RiskSeverity


def _highest(selected):
    order = {value: index for index, value in enumerate(_severity_values())}

    return min(
        (item.severity for item in selected),
        key=lambda item: order[item],
    )


def serialize_result(result, limits):
    """Serialize ``result`` within ``limits.max_response_bytes``.

    Findings are appended in the result's deterministic order until the next
    one would exceed the budget. Omission is never hidden: the response says
    how many findings were omitted and the diagnostics domain is reported as
    partial. When even the response without findings cannot fit, the call
    raises rather than returning a truncated envelope.
    """

    if not isinstance(result, PreflightResult):
        raise TypeError("PreflightResult required")

    if limits is None:
        from .risk_model import DiagnosticLimits

        limits = DiagnosticLimits()

    budget = limits.max_response_bytes

    metadata_limitations = ("response_carries_metadata_only",)

    minimal = _payload_without_findings(result, metadata_limitations)
    raw = encode(minimal)

    if len(raw) > budget:
        raise DiagnosticResponseLimitError(
            "Response metadata exceeds the byte budget"
        )

    truncated_limitations = (
        "response_truncated_to_fit_byte_budget",
        "observed_classification_is_not_an_upper_bound",
    )

    margin = 64
    selected = []
    used = len(raw)

    for finding in result.findings:
        encoded = encode(finding.as_report())

        projected = used + len(encoded) + margin + 1

        if projected > budget:
            break

        selected.append(finding)
        used += len(encoded) + 1

    while True:
        omitted = len(result.findings) - len(selected)

        payload = _assemble(
            result,
            selected,
            omitted,
            () if not omitted else truncated_limitations,
        )

        assembled = encode(payload)

        if len(assembled) <= budget:
            return assembled.decode("utf-8")

        if not selected:
            raise DiagnosticResponseLimitError(
                "Response exceeds the byte budget"
            )

        # The envelope grows once omission must be recorded, so drop the
        # last finding and re-measure instead of returning an oversized
        # body.
        selected.pop()


def determinism_signature(result):
    """Return a digest of everything except measured durations.

    Two runs over identical input must produce identical findings, coverage
    and source states. Wall-clock durations are instrumentation and are
    excluded so the signature stays comparable across runs.
    """

    payload = result.to_payload()

    payload["sources"] = [
        {key: (0 if key == "duration_ms" else value)
         for key, value in entry.items()}
        for entry in payload["sources"]
    ]

    usage = dict(payload["resource_usage"])

    for key in ("durations_ms", "elapsed_ms"):
        usage.pop(key, None)

    payload["resource_usage"] = usage

    return hashlib.sha256(encode(payload)).hexdigest()


__all__ = [
    "DiagnosticResponseLimitError",
    "determinism_signature",
    "encode",
    "serialize_result",
]
