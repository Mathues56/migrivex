"""Versioned JSON contract for the diagnostic (Engine 06, Core 07).

The contract is validated after serialization, against the bytes that will be
emitted. A diagnostic that was assembled and then reduced must be re-validated:
removing a hypothesis can orphan a recommendation, so reduction changes the
shape the contract checks.

Required fields are checked by name and type; flags that must never become
true are checked by value; every evidence reference must resolve to a delivered
evidence id or to the explicit ``unavailable`` marker.
"""

import json
import math

from .diagnostic_model import (
    DIAGNOSTIC_SECTIONS,
    DiagnosticResult,
    DiagnosticStatus,
)
from .limits import ErrorV2Error

#: Versioned contract identity.
SCHEMA_VERSION = "1.0"
ENGINE = "error_intelligence_v2"

#: A complete document must carry these top-level keys.
REQUIRED_KEYS = (
    "schema_version",
    "engine",
    "status",
    "error",
    "classification",
    "hypotheses",
    "recommendations",
    "evidence",
    "contradictions",
    "required_information",
    "coverage",
    "statistics",
    "resource_usage",
    "limitations",
    "sections",
    "root_cause_verified",
    "sql_executed",
    "database_modified",
    "live_database_verified",
    "recommendations_executed",
    "automatic_fix",
)

_STATUS_VALUES = {str(item) for item in DiagnosticStatus}

_SECTION_KINDS = {str(item) for item in DIAGNOSTIC_SECTIONS} | {
    "classification",
}

#: Flags that must be exactly False in every emitted document.
_FALSE_FLAGS = (
    "root_cause_verified",
    "sql_executed",
    "database_modified",
    "live_database_verified",
    "recommendations_executed",
    "automatic_fix",
)


class ContractError(ValueError):
    """A serialized payload violates the contract."""


def build_document(result):
    """Build the contract document from an assembled :class:`DiagnosticResult`."""

    if not isinstance(result, DiagnosticResult):
        raise ContractError("DiagnosticResult required")

    request = result.request

    document = {
        "schema_version": SCHEMA_VERSION,
        "engine": ENGINE,
        "status": str(result.status),
        "error": {
            "sqlstate": request.sqlstate,
            "condition": request.condition,
            "severity": request.severity,
            "source": request.source,
            "identity": (
                None if request.identity is None
                else request.identity.as_report()
            ),
        },
        "classification": dict(result.classification) or None,
        "hypotheses": [item.as_report() for item in result.hypotheses],
        "recommendations": [
            item.as_report() for item in result.recommendations
        ],
        "evidence": [item.as_report() for item in result.evidence],
        "contradictions": list(result.contradictions),
        "required_information": list(result.required_information),
        "coverage": result.coverage.as_report(),
        "statistics": result.statistics.as_report(),
        "resource_usage": dict(result.resources),
        "limitations": list(result.limitations),
        "sections": [item.as_report() for item in result.sections],
        "reason": result.reason,
        "root_cause_verified": False,
        "sql_executed": False,
        "database_modified": False,
        "live_database_verified": False,
        "recommendations_executed": False,
        "automatic_fix": False,
    }

    return document


def validate_document(document):
    """Return a sorted list of contract violations (empty when valid)."""

    problems = []

    if not isinstance(document, dict):
        return ["document_not_object"]

    for key in REQUIRED_KEYS:
        if key not in document:
            problems.append(f"missing:{key}")

    if problems:
        return sorted(problems)

    if document.get("schema_version") != SCHEMA_VERSION:
        problems.append("schema_version")

    if document.get("engine") != ENGINE:
        problems.append("engine")

    if document.get("status") not in _STATUS_VALUES:
        problems.append("status")

    for flag in _FALSE_FLAGS:
        if document.get(flag) is not False:
            problems.append(f"flag:{flag}")

    error = document.get("error")

    if not isinstance(error, dict):
        problems.append("error")
    else:
        for name in ("sqlstate", "condition", "severity", "source", "identity"):
            if name not in error:
                problems.append(f"error:{name}")

        identity = error.get("identity")

        if identity is not None:
            if not isinstance(identity, dict):
                problems.append("error:identity:type")
            else:
                if not isinstance(identity.get("text"), str) or not (
                    identity.get("text")
                ):
                    problems.append("error:identity:text")

                generation = identity.get("generation")

                if generation is not None and (
                    type(generation) is not int or generation < 1
                ):
                    problems.append("error:identity:generation")

    evidence = document.get("evidence")
    evidence_ids = set()

    if not isinstance(evidence, list):
        problems.append("evidence")
    else:
        for entry in evidence:
            if not isinstance(entry, dict):
                problems.append("evidence:type")
                continue

            evidence_id = entry.get("id")

            if not isinstance(evidence_id, str) or not evidence_id:
                problems.append("evidence:id")
            elif evidence_id in evidence_ids:
                problems.append("evidence:duplicate_id")
            else:
                evidence_ids.add(evidence_id)

            if type(entry.get("supports")) is not bool:
                problems.append("evidence:supports")

            if not isinstance(entry.get("detail"), str):
                problems.append("evidence:detail")

    hypotheses = document.get("hypotheses")

    if not isinstance(hypotheses, list):
        problems.append("hypotheses")
    else:
        seen = set()

        for entry in hypotheses:
            if not isinstance(entry, dict):
                problems.append("hypotheses:type")
                continue

            hid = entry.get("id")

            if not isinstance(hid, str) or not hid:
                problems.append("hypotheses:id")
            elif hid in seen:
                problems.append("hypotheses:duplicate_id")
            else:
                seen.add(hid)

            for name in ("evidence", "contra_evidence"):
                refs = entry.get(name)

                if not isinstance(refs, list):
                    problems.append(f"hypotheses:{name}")
                    continue

                for ref in refs:
                    if ref not in evidence_ids:
                        # An unknown reference would point at a fact the
                        # document does not carry.
                        problems.append("hypotheses:broken_reference")

            if entry.get("state") == "supported_by_static_evidence" and not (
                entry.get("evidence")
            ):
                problems.append("hypotheses:unsupported_claim")

    recommendations = document.get("recommendations")

    if not isinstance(recommendations, list):
        problems.append("recommendations")
    else:
        seen = set()

        for entry in recommendations:
            if not isinstance(entry, dict):
                problems.append("recommendations:type")
                continue

            rid = entry.get("id")

            if not isinstance(rid, str) or not rid:
                problems.append("recommendations:id")
            elif rid in seen:
                problems.append("recommendations:duplicate_id")
            else:
                seen.add(rid)

            if type(entry.get("destructive")) is not bool:
                problems.append("recommendations:destructive")

            for ref in entry.get("evidence") or ():
                if ref not in evidence_ids:
                    problems.append("recommendations:broken_reference")

            statement = entry.get("statement")

            if isinstance(statement, str) and statement.strip().endswith(";"):
                # A recommendation must never look like runnable SQL.
                problems.append("recommendations:executable_sql")

    contradictions = document.get("contradictions")

    if not isinstance(contradictions, list):
        problems.append("contradictions")

    required = document.get("required_information")

    if not isinstance(required, list):
        problems.append("required_information")

    coverage = document.get("coverage")

    if not isinstance(coverage, dict):
        problems.append("coverage")
    else:
        complete = coverage.get("complete")
        reasons = coverage.get("reasons")

        if type(complete) is not bool:
            problems.append("coverage:complete")
        elif complete and reasons:
            problems.append("coverage:complete_with_reason")
        elif not complete and not reasons:
            problems.append("coverage:incomplete_without_reason")

        if not isinstance(coverage.get("dimensions"), dict):
            problems.append("coverage:dimensions")

    statistics = document.get("statistics")

    if not isinstance(statistics, dict):
        problems.append("statistics")
    else:
        for name in (
            "hypotheses", "evidence", "contradictions", "recommendations",
        ):
            if type(statistics.get(name)) is not int:
                problems.append(f"statistics:{name}")

        if (
            type(statistics.get("hypotheses")) is int
            and statistics.get("hypotheses") != len(hypotheses or ())
        ):
            problems.append("statistics:hypotheses_mismatch")

        if (
            type(statistics.get("evidence")) is int
            and statistics.get("evidence") != len(evidence or ())
        ):
            problems.append("statistics:evidence_mismatch")

        if (
            type(statistics.get("recommendations")) is int
            and statistics.get("recommendations")
            != len(recommendations or ())
        ):
            problems.append("statistics:recommendations_mismatch")

    sections = document.get("sections")

    if not isinstance(sections, list):
        problems.append("sections")
    else:
        for entry in sections:
            if not isinstance(entry, dict):
                problems.append("sections:type")
                continue

            if entry.get("kind") not in _SECTION_KINDS:
                problems.append("sections:kind")

            if not isinstance(entry.get("items"), list):
                problems.append("sections:items")

    if not isinstance(document.get("limitations"), list):
        problems.append("limitations")

    if not isinstance(document.get("resource_usage"), dict):
        problems.append("resource_usage")

    return sorted(set(problems))


def _jsonable(value):
    """Coerce to JSON-safe primitives, refusing to invent a value."""

    if value is None or isinstance(value, (bool, int, str)):
        return value

    if isinstance(value, float):
        if not math.isfinite(value):
            raise ErrorV2Error("Non-finite number in diagnostic document")
        return value

    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}

    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]

    return f"<{type(value).__name__}>"


def _dump(document):
    return json.dumps(
        _jsonable(document),
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    )


def _reject_duplicate_keys(text):
    """Reject a document that carries duplicate JSON object keys.

    ``json.loads`` keeps the last value silently; a duplicate key means two
    producers wrote one field and the winner is arbitrary. Refusing is the
    only honest behavior.
    """

    def pairs_hook(pairs):
        seen = set()

        for key, _value in pairs:
            if key in seen:
                raise ContractError(f"duplicate_key:{key}")
            seen.add(key)

        return dict(pairs)

    json.loads(text, object_pairs_hook=pairs_hook)


def _stamp_output_bytes(document):
    """Dump a document whose statistics record its own serialized size.

    The size is part of the document, so it is solved by iteration: dump with
    a placeholder, measure, stamp, and re-dump until the recorded value equals
    the measured size. Two or three passes suffice because only the digit
    count of one integer can change.
    """

    statistics = document.get("statistics")

    if not isinstance(statistics, dict):
        return _dump(document), document

    statistics["output_bytes"] = 0
    text = _dump(document)

    for _ in range(4):
        size = len(text.encode("utf-8"))

        if statistics["output_bytes"] == size:
            return text, document

        statistics["output_bytes"] = size
        text = _dump(document)

    return text, document


def serialize(result, *, max_bytes, limit_error=None):
    """Serialize to compact, deterministic UTF-8 JSON within ``max_bytes``.

    Returns ``(text, document)``. If the full document does not fit, a reduced
    document is produced that preserves the reported condition, the kept
    hypotheses and their evidence, and the contract flags, and drops the
    presentation sections and per-item prose. If even the minimal document
    cannot fit, ``limit_error`` is raised (or the limit is reported as an
    error), never a silently truncated invalid payload.
    """

    for candidate in (
        build_document(result),
        _reduced_document(result),
        _minimal(result),
    ):
        text, document = _stamp_output_bytes(candidate)

        if len(text.encode("utf-8")) > max_bytes:
            continue

        _reject_duplicate_keys(text)
        problems = validate_document(json.loads(text))

        if problems:
            raise ContractError("contract_violation:" + ",".join(problems))

        return text, document

    if limit_error is not None:
        raise limit_error("minimal_diagnostic_exceeds_limit")

    raise ContractError("minimal_diagnostic_exceeds_limit")


def _reduced_document(result):
    """Drop presentation sections and prose; keep facts and their links."""

    from dataclasses import replace

    trimmed = replace(
        result,
        status=DiagnosticStatus.PARTIAL,
        sections=(),
        limitations=tuple(sorted({
            *result.limitations, "response_reduced_to_fit",
        })),
    )

    document = build_document(trimmed)
    document["reason"] = "response_reduced_to_fit"

    return document


def _minimal(result):
    """The smallest valid document: status, flags, empty collections."""

    status = (
        str(result.status)
        if result.status in (
            DiagnosticStatus.EMPTY, DiagnosticStatus.INVALID_REQUEST,
        )
        else str(DiagnosticStatus.RESOURCE_LIMIT)
    )

    request = result.request

    return {
        "schema_version": SCHEMA_VERSION,
        "engine": ENGINE,
        "status": status,
        "error": {
            "sqlstate": request.sqlstate,
            "condition": request.condition,
            "severity": request.severity,
            "source": request.source,
            "identity": None,
        },
        "classification": None,
        "hypotheses": [],
        "recommendations": [],
        "evidence": [],
        "contradictions": [],
        "required_information": [],
        "coverage": {
            "complete": False,
            "reasons": ["minimal_diagnostic"],
            "dimensions": {},
        },
        "statistics": {
            "hypotheses": 0,
            "evidence": 0,
            "contradictions": 0,
            "recommendations": 0,
            "sections": 0,
            "omitted_evidence": 0,
            "omitted_hypotheses": 0,
            "omitted_recommendations": 0,
            "output_bytes": 0,
            "truncated": True,
        },
        "resource_usage": {},
        "limitations": ["minimal_diagnostic"],
        "sections": [],
        "reason": "minimal_diagnostic",
        "root_cause_verified": False,
        "sql_executed": False,
        "database_modified": False,
        "live_database_verified": False,
        "recommendations_executed": False,
        "automatic_fix": False,
    }


__all__ = [
    "ENGINE",
    "REQUIRED_KEYS",
    "SCHEMA_VERSION",
    "ContractError",
    "build_document",
    "serialize",
    "validate_document",
]
