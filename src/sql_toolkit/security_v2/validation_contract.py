"""Validate bounded security report invariants."""

import json

from .change_model import ChangeDirection
from .diagnostic_catalog import (
    expected_rule_source,
    get_rule,
)
from .model import Confidence, FindingKind, Severity

VERIFICATION_FLAGS = (
    "effective_permissions_verified",
    "tenant_isolation_verified",
    "live_database_verified",
    "sql_executed",
    "database_modified",
)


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


def validate_response(raw, max_bytes):
    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError("Invalid response byte limit")

    if not isinstance(raw, str):
        return ("response_not_text",)

    if len(raw) > max_bytes:
        return ("response_bytes_exceeded",)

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

    if payload.get("schema_version") != "1.0":
        reasons.add("invalid_schema_version")

    if payload.get("scope") != "historical_migrations":
        reasons.add("invalid_scope")

    for name in VERIFICATION_FLAGS:
        if payload.get(name) is not False:
            reasons.add("invalid_verification_claim")

    current = payload.get("current_findings")
    historical = payload.get("historical_changes")

    if not isinstance(current, list):
        reasons.add("invalid_current_findings")
        current = []

    if not isinstance(historical, list):
        reasons.add("invalid_historical_changes")
        historical = []

    returned = payload.get("returned_findings")
    omitted = payload.get("omitted_findings")
    total = payload.get("total_findings")

    if any(
        type(value) is not int or value < 0
        for value in (returned, omitted, total)
    ):
        reasons.add("invalid_finding_counts")

    elif (
        returned != len(current) + len(historical)
        or returned + omitted != total
    ):
        reasons.add("inconsistent_finding_counts")

    complete = payload.get("complete")
    coverage_reasons = payload.get("reasons")

    if type(complete) is not bool:
        reasons.add("invalid_coverage_state")

    if not isinstance(coverage_reasons, list) or not all(
        isinstance(item, str) and item
        for item in coverage_reasons
    ):
        reasons.add("invalid_coverage_reasons")

    elif complete is True and coverage_reasons:
        reasons.add("conflicting_coverage_state")

    if (
        complete is True
        and type(omitted) is int
        and omitted > 0
    ):
        reasons.add("hidden_truncation")

    for entries, expected_historical in (
        (current, False),
        (historical, True),
    ):
        for entry in entries:
            if not isinstance(entry, dict):
                reasons.add("invalid_finding")
                continue

            rule_id = entry.get("rule_id")

            if not isinstance(rule_id, str):
                reasons.add("invalid_rule_id")
                continue

            rule = get_rule(rule_id)

            if rule is None:
                reasons.add("unknown_rule")

            elif rule.historical != expected_historical:
                reasons.add("historical_source_mismatch")

            source = entry.get("source")

            if expected_historical:
                if source != "change":
                    reasons.add("historical_source_mismatch")
            elif source not in ("rls", "object", "supabase"):
                reasons.add("invalid_current_source")

            if rule is not None:
                if entry.get("category") != rule.category:
                    reasons.add("rule_category_mismatch")

                if expected_rule_source(rule) != source:
                    reasons.add("rule_source_mismatch")

            for field, allowed in (
                ("kind", tuple(FindingKind)),
                ("severity", tuple(Severity)),
                ("confidence", tuple(Confidence)),
            ):
                value = entry.get(field)

                if (
                    not isinstance(value, str)
                    or value not in allowed
                ):
                    reasons.add(
                        f"invalid_finding_{field}"
                    )

            if not nonempty_text(entry.get("message")):
                reasons.add("invalid_finding_message")

            direction = entry.get("direction")

            if expected_historical:
                if (
                    not isinstance(direction, str)
                    or direction not in tuple(ChangeDirection)
                ):
                    reasons.add("invalid_change_direction")
            elif direction is not None:
                reasons.add("unexpected_change_direction")

            identity = entry.get("identity")

            if not isinstance(identity, dict):
                reasons.add("invalid_identity")
            else:
                for field in ("kind", "name"):
                    if not nonempty_text(
                        identity.get(field)
                    ):
                        reasons.add("invalid_identity")

                schema = identity.get("schema")

                if (
                    schema is not None
                    and not nonempty_text(schema)
                ):
                    reasons.add("invalid_identity")

                signature = identity.get("signature")

                if signature is not None and (
                    not isinstance(signature, list)
                    or not all(
                        nonempty_text(item)
                        for item in signature
                    )
                ):
                    reasons.add("invalid_identity")

                generation = identity.get("generation")

                if generation is not None and (
                    type(generation) is not int
                    or generation < 1
                ):
                    reasons.add("invalid_identity")

            limitations = entry.get("limitations")

            if (
                not isinstance(limitations, list)
                or not all(
                    nonempty_text(item)
                    for item in limitations
                )
            ):
                reasons.add("invalid_limitations")

            evidence = entry.get("evidence")

            if not isinstance(evidence, list) or not evidence:
                reasons.add("missing_evidence")
                continue

            for item in evidence:
                if not isinstance(item, dict):
                    reasons.add("invalid_evidence")
                    continue

                for field in ("file", "statement_type"):
                    value = item.get(field)

                    if not isinstance(value, str) or not value:
                        reasons.add("invalid_evidence")

                for field, minimum in (
                    ("line", 1),
                    ("column", 1),
                    ("offset", 0),
                ):
                    value = item.get(field)

                    if (
                        type(value) is not int
                        or value < minimum
                    ):
                        reasons.add("invalid_evidence")

    return tuple(sorted(reasons))
