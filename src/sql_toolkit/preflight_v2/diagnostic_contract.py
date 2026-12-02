"""Structural validation of a serialized preflight V2 response.

The validator deliberately re-derives nothing: it reads the payload the
serializer emitted and checks that it obeys the documented contract — the
versioned envelope, the enumerations, the required identifiers, the evidence
shape, the counts, the coverage statements and the mandatory security flags.
It returns the set of violated rules so a caller can decide whether to reject
the response instead of guessing.
"""

import json

from .risk_catalog import get_rule
from .risk_model import (
    CORE_NAMES,
    COVERAGE_DOMAINS,
    DiagnosticState,
    RiskConfidence,
    RiskDimension,
    RiskSeverity,
)

SCHEMA_VERSION = "1.0"
ENGINE_NAME = "migration_preflight_v2"
SCOPE_NAME = "historical_migrations"

MANDATORY_FLAGS = (
    "sql_executed",
    "database_modified",
    "live_database_verified",
    "independent_audit_performed",
)

REQUIRED_FIELDS = (
    "schema_version",
    "engine",
    "scope",
    "status",
    "highest_observed_severity",
    "highest_observed_severity_is_upper_bound",
    "coverage_complete",
    "coverage",
    "sources",
    "summary",
    "findings",
    "resource_usage",
    "limitations",
    *MANDATORY_FLAGS,
)

_STATUS_VALUES = ("ok", "partial")

_SUMMARY_FIELDS = (
    "findings", "critical", "high", "medium", "low", "info",
    "coverage_complete", "domains_reported",
)

_ORIGINS = ("historical", "candidate")


def unique_object(pairs):
    result = {}

    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")

        result[key] = value

    return result


def reject_constant(value):
    raise ValueError("Non-finite JSON constant")


def nonempty_text(value):
    return isinstance(value, str) and bool(value)


def _is_count(value):
    return type(value) is int and value >= 0


def validate_response(raw, max_bytes):
    """Return the tuple of violated contract rules for ``raw``."""

    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError("Invalid response byte limit")

    if not isinstance(raw, str):
        return ("response_not_text",)

    try:
        encoded = raw.encode("utf-8")
    except UnicodeError:
        return ("invalid_response_encoding",)

    if len(encoded) > max_bytes:
        return ("response_bytes_exceeded",)

    try:
        payload = json.loads(
            raw,
            object_pairs_hook=unique_object,
            parse_constant=reject_constant,
        )
    except (ValueError, RecursionError):
        return ("invalid_json",)

    if not isinstance(payload, dict):
        return ("invalid_report_structure",)

    reasons = set()

    for name in REQUIRED_FIELDS:
        if name not in payload:
            reasons.add("missing_required_field")

    if payload.get("schema_version") != SCHEMA_VERSION:
        reasons.add("invalid_schema_version")

    if payload.get("engine") != ENGINE_NAME:
        reasons.add("invalid_engine")

    if payload.get("scope") != SCOPE_NAME:
        reasons.add("invalid_scope")

    status = payload.get("status")

    if status not in _STATUS_VALUES:
        reasons.add("invalid_status")

    for name in MANDATORY_FLAGS:
        if payload.get(name) is not False:
            reasons.add("invalid_verification_claim")

    if payload.get("highest_observed_severity_is_upper_bound") is not False:
        reasons.add("upper_bound_claim")

    highest = payload.get("highest_observed_severity")

    if highest is not None and (
        not isinstance(highest, str)
        or highest not in tuple(str(item) for item in RiskSeverity)
    ):
        reasons.add("invalid_highest_severity")

    findings = payload.get("findings")

    if not isinstance(findings, list):
        reasons.add("invalid_findings")
        findings = []

    summary = payload.get("summary")

    if not isinstance(summary, dict):
        reasons.add("invalid_summary")
        summary = {}

    for name in _SUMMARY_FIELDS:
        if name not in summary:
            reasons.add("invalid_summary")

    for name in ("findings", "critical", "high", "medium", "low", "info"):
        if not _is_count(summary.get(name)):
            reasons.add("invalid_summary_counts")

    if (
        _is_count(summary.get("findings"))
        and summary.get("findings") != len(findings)
    ):
        reasons.add("inconsistent_summary_findings")

    if type(summary.get("coverage_complete")) is not bool:
        reasons.add("invalid_summary")

    coverage = payload.get("coverage")

    if not isinstance(coverage, list):
        reasons.add("invalid_coverage")
        coverage = []

    reported = []

    for entry in coverage:
        if not isinstance(entry, dict):
            reasons.add("invalid_coverage")
            continue

        domain = entry.get("domain")

        if domain not in COVERAGE_DOMAINS:
            reasons.add("invalid_coverage_domain")
            continue

        reported.append(domain)

        state = entry.get("state")
        entry_reasons = entry.get("reasons")

        if (
            not isinstance(state, str)
            or state not in tuple(str(item) for item in DiagnosticState)
        ):
            reasons.add("invalid_coverage_state")
            continue

        if not isinstance(entry_reasons, list) or not all(
            nonempty_text(item) for item in entry_reasons
        ):
            reasons.add("invalid_coverage_reasons")
            continue

        if state in (
            str(DiagnosticState.COMPLETE_WITHIN_MODEL),
            str(DiagnosticState.NOT_APPLICABLE),
        ) and entry_reasons:
            reasons.add("conflicting_coverage_state")

        if state in (
            str(DiagnosticState.PARTIAL),
            str(DiagnosticState.UNKNOWN),
            str(DiagnosticState.UNSUPPORTED),
            str(DiagnosticState.NOT_RUN),
        ) and not entry_reasons:
            reasons.add("incomplete_coverage_without_reason")

        if not _is_count(entry.get("findings")):
            reasons.add("invalid_coverage_findings")

    if len(set(reported)) != len(reported):
        reasons.add("duplicate_coverage_domain")

    if set(reported) != set(COVERAGE_DOMAINS):
        reasons.add("incomplete_coverage_domains")

    complete = payload.get("coverage_complete")
    coverage_complete = all(
        isinstance(entry, dict)
        and entry.get("state") in (
            str(DiagnosticState.COMPLETE_WITHIN_MODEL),
            str(DiagnosticState.NOT_APPLICABLE),
        )
        for entry in coverage
    )

    if type(complete) is not bool:
        reasons.add("invalid_coverage_state")
    elif bool(complete) is not coverage_complete:
        reasons.add("inconsistent_coverage_flag")

    if (
        (status == "ok" and complete is not True)
        or (status == "partial" and complete is True)
    ):
        reasons.add("inconsistent_status")

    if summary.get("coverage_complete") != complete:
        reasons.add("inconsistent_summary_coverage")

    if summary.get("domains_reported") != len(coverage):
        reasons.add("inconsistent_summary_coverage")

    sources = payload.get("sources")

    if not isinstance(sources, list):
        reasons.add("invalid_sources")
        sources = []

    seen_cores = []

    for entry in sources:
        if not isinstance(entry, dict):
            reasons.add("invalid_source")
            continue

        core = entry.get("core")

        if core not in CORE_NAMES:
            reasons.add("invalid_source_core")
            continue

        seen_cores.append(core)

        ran = entry.get("ran")
        source_complete = entry.get("complete")
        reasons_field = entry.get("reasons")

        if type(ran) is not bool or type(source_complete) is not bool:
            reasons.add("invalid_source_flags")
            continue

        if not isinstance(reasons_field, list) or not all(
            nonempty_text(item) for item in reasons_field
        ):
            reasons.add("invalid_source_reasons")
            continue

        if ran and not source_complete and not reasons_field:
            reasons.add("incomplete_source_without_reason")

        if not ran and (source_complete or reasons_field):
            reasons.add("invalid_source_flags")

        if not _is_count(entry.get("duration_ms")):
            reasons.add("invalid_source_duration")

    if set(seen_cores) != set(CORE_NAMES):
        reasons.add("incomplete_source_set")

    severity_counts = {str(item): 0 for item in RiskSeverity}

    for entry in findings:
        if not isinstance(entry, dict):
            reasons.add("invalid_finding")
            continue

        if not nonempty_text(entry.get("finding_id")):
            reasons.add("invalid_finding_id")

        rule_id = entry.get("rule_id")

        if not nonempty_text(rule_id) or not rule_id.startswith(
            "PREFLIGHT-"
        ):
            reasons.add("invalid_rule_id")
            rule = None
        else:
            rule = get_rule(rule_id)

            if rule is None:
                reasons.add("unknown_rule")

        severity = entry.get("severity")

        if (
            not isinstance(severity, str)
            or severity not in tuple(str(item) for item in RiskSeverity)
        ):
            reasons.add("invalid_severity")
        else:
            severity_counts[severity] += 1

        if (
            not isinstance(entry.get("confidence"), str)
            or entry["confidence"]
            not in tuple(str(item) for item in RiskConfidence)
        ):
            reasons.add("invalid_confidence")

        dimension = entry.get("dimension")

        if (
            not isinstance(dimension, str)
            or dimension not in tuple(str(item) for item in RiskDimension)
        ):
            reasons.add("invalid_dimension")
        elif rule is not None and dimension != str(rule.dimension):
            reasons.add("rule_dimension_mismatch")

        for name in ("subject", "message", "consequence"):
            if not nonempty_text(entry.get(name)):
                reasons.add("invalid_finding_content")

        if type(entry.get("statement_index")) is not int:
            reasons.add("invalid_statement_index")

        for name in (
            "origin_rules", "origin_cores", "conditions", "unknowns",
            "limitations",
        ):
            value = entry.get(name)

            if not isinstance(value, list) or not all(
                nonempty_text(item) for item in value
            ):
                reasons.add("invalid_finding_metadata")

        cores = entry.get("origin_cores")

        if isinstance(cores, list) and any(
            core not in CORE_NAMES for core in cores
        ):
            reasons.add("invalid_origin_core")

        recommendations = entry.get("recommendations")

        if not isinstance(recommendations, list):
            reasons.add("invalid_recommendations")
        else:
            for item in recommendations:
                if not isinstance(item, dict):
                    reasons.add("invalid_recommendations")
                    continue

                for name in ("action", "rationale", "verification"):
                    if not nonempty_text(item.get(name)):
                        reasons.add("invalid_recommendations")

        evidence = entry.get("evidence")

        if not isinstance(evidence, list) or not evidence:
            reasons.add("missing_evidence")
            continue

        for item in evidence:
            if not isinstance(item, dict):
                reasons.add("invalid_evidence")
                continue

            if not nonempty_text(item.get("file")):
                reasons.add("invalid_evidence")

            for name, minimum in (("line", 1), ("column", 1)):
                value = item.get(name)

                if type(value) is not int or value < minimum:
                    reasons.add("invalid_evidence")

            if not nonempty_text(item.get("origin_rule")):
                reasons.add("invalid_evidence")

            if item.get("origin_core") not in CORE_NAMES:
                reasons.add("invalid_evidence")

            if item.get("origin") not in _ORIGINS:
                reasons.add("invalid_evidence")

            generation = item.get("generation")

            if generation is not None and (
                type(generation) is not int or generation < 1
            ):
                reasons.add("invalid_evidence")

            target = item.get("target")

            if target is not None and not nonempty_text(target):
                reasons.add("invalid_evidence")

    for name in ("critical", "high", "medium", "low", "info"):
        expected = severity_counts[name.upper()]

        if _is_count(summary.get(name)) and summary.get(name) != expected:
            reasons.add("inconsistent_summary_findings")

    if findings and highest is None:
        reasons.add("missing_highest_severity")

    if not findings and highest is not None:
        reasons.add("inconsistent_highest_severity")

    if findings:
        order = [str(value) for value in RiskSeverity]
        observed = [
            name for name in order if severity_counts[name]
        ]

        if observed and observed[0] != highest:
            reasons.add("inconsistent_highest_severity")

    if (
        isinstance(severity_counts[str(RiskSeverity.CRITICAL)], int)
        and severity_counts[str(RiskSeverity.CRITICAL)] > 0
        and not any(
            isinstance(entry, dict)
            and entry.get("rule_id") == "PREFLIGHT-DATA-001"
            for entry in findings
        )
    ):
        # CRITICAL is reserved for a declared data-destroying consequence and
        # may never be produced by another rule.
        reasons.add("unfounded_critical_severity")

    if not isinstance(payload.get("resource_usage"), dict):
        reasons.add("invalid_resource_usage")

    limitations = payload.get("limitations")

    if not isinstance(limitations, list) or not all(
        nonempty_text(item) for item in limitations
    ):
        reasons.add("invalid_limitations")

    if complete is not True and (
        payload.get("highest_observed_severity_is_upper_bound") is not False
    ):
        reasons.add("upper_bound_claim")

    return tuple(sorted(reasons))


__all__ = [
    "ENGINE_NAME",
    "MANDATORY_FLAGS",
    "REQUIRED_FIELDS",
    "SCHEMA_VERSION",
    "SCOPE_NAME",
    "nonempty_text",
    "reject_constant",
    "unique_object",
    "validate_response",
]
