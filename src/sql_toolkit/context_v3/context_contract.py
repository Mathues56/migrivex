"""Versioned JSON contract for the assembled context (Core 08).

The contract is validated after serialization, against the bytes that will
actually be emitted. A context that was verified and then had facts removed
must be re-validated; that is why validation here reads the serialized
document, not the in-memory result.

The document separates:

- the agent-facing context (``context.sections``),
- the envelope (metadata, coverage, resources),
- the budget (mode stated; an estimate is never described as exact).
"""

import json
import math

from .assembly_model import (
    ContextResult,
    ContextStatus,
    SectionKind,
)
from .limits import TaskV3Error

#: Versioned contract identity.
SCHEMA_VERSION = "1.0"
ENGINE = "context_optimizer_v3"

#: A complete document must carry these top-level keys.
REQUIRED_KEYS = (
    "schema_version",
    "engine",
    "status",
    "task",
    "context",
    "budget",
    "requirements",
    "coverage",
    "resource_usage",
    "limitations",
    "sql_executed",
    "database_modified",
    "live_database_verified",
)

_STATUS_VALUES = {str(item) for item in ContextStatus}

_COUNT_MODES = ("estimated", "exact", "byte_only")


class ContractError(ValueError):
    """A serialized payload violates the contract."""


def _requirements_split(result):
    satisfied = []
    partial = []
    unmet = []

    for requirement_id, status in result.requirements:
        entry = {"id": requirement_id, "status": status}

        if status.startswith("satisfied"):
            satisfied.append(entry)
        elif status.startswith(("partial", "ambiguous")):
            partial.append(entry)
        elif status.startswith("not_applicable"):
            continue
        else:
            unmet.append(entry)

    return satisfied, partial, unmet


def build_document(result, *, query):
    """Build the contract document from a verified :class:`ContextResult`."""

    if not isinstance(result, ContextResult):
        raise ContractError("ContextResult required")

    satisfied, partial, unmet = _requirements_split(result)

    document = {
        "schema_version": SCHEMA_VERSION,
        "engine": ENGINE,
        "status": str(result.status),
        "task": {
            "intents": list(result.metadata.intents),
            "targets": list(result.metadata.targets),
            "source": "text" if isinstance(query, str) else "structured",
        },
        "context": {
            "format": "structured",
            "sections": [
                {
                    "kind": str(section.kind),
                    "title": section.title,
                    "items": list(section.items),
                    "references": [
                        ref.as_report() for ref in section.references
                    ],
                }
                for section in result.sections
            ],
        },
        "budget": {
            "count_mode": result.statistics.token_mode,
            "token_limit_verified": result.statistics.token_limit_verified,
            "provider_equivalent": result.statistics.provider_equivalent,
            "estimated_tokens": (
                result.statistics.selected_tokens
                if result.statistics.token_mode == "estimated" else None
            ),
            "exact_tokens": (
                result.statistics.selected_tokens
                if result.statistics.token_mode == "exact" else None
            ),
            "output_bytes": result.statistics.output_bytes,
        },
        "requirements": {
            "satisfied": satisfied,
            "partial": partial,
            "unmet": unmet,
        },
        "coverage": {
            "complete": result.coverage.complete,
            "reasons": list(result.coverage.reasons),
            "dimensions": dict(result.coverage.dimensions),
        },
        "evidence": [],
        "cache": {
            "used": result.metadata.cache_used,
        },
        "resource_usage": dict(result.resources),
        "limitations": list(result.limitations),
        "decisions": [item.as_report() for item in result.decisions],
        "recovery": [dict(item) for item in result.recovery],
        "sql_executed": False,
        "database_modified": False,
        "live_database_verified": False,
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

    # Mandatory no-live-claim flags must be exactly False.
    for flag in (
        "sql_executed", "database_modified", "live_database_verified",
    ):
        if document.get(flag) is not False:
            problems.append(f"flag:{flag}")

    task = document.get("task")
    if not isinstance(task, dict):
        problems.append("task")
    else:
        for name in ("intents", "targets"):
            if not isinstance(task.get(name), list):
                problems.append(f"task:{name}")

    context = document.get("context")
    if not isinstance(context, dict):
        problems.append("context")
    else:
        sections = context.get("sections")

        if not isinstance(sections, list):
            problems.append("context:sections")
        else:
            for section in sections:
                if not isinstance(section, dict):
                    problems.append("context:section_type")
                    continue

                if section.get("kind") not in {
                    str(item) for item in SectionKind
                }:
                    problems.append("context:section_kind")

                if not isinstance(section.get("items"), list):
                    problems.append("context:section_items")

    budget = document.get("budget")
    if not isinstance(budget, dict):
        problems.append("budget")
    else:
        if budget.get("count_mode") not in _COUNT_MODES:
            problems.append("budget:count_mode")

        if (
            budget.get("count_mode") != "exact"
            and budget.get("token_limit_verified") is True
        ):
            # An estimate or byte-only run must not claim a verified limit.
            problems.append("budget:estimate_claims_verified")

        if budget.get("count_mode") == "estimated" and (
            budget.get("exact_tokens") is not None
        ):
            problems.append("budget:estimate_as_exact")

        if type(budget.get("output_bytes")) is not int:
            problems.append("budget:output_bytes")

    requirements = document.get("requirements")
    if not isinstance(requirements, dict):
        problems.append("requirements")
    else:
        for name in ("satisfied", "partial", "unmet"):
            if not isinstance(requirements.get(name), list):
                problems.append(f"requirements:{name}")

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

    if not isinstance(document.get("limitations"), list):
        problems.append("limitations")

    if not isinstance(document.get("resource_usage"), dict):
        problems.append("resource_usage")

    return sorted(problems)


def serialize(result, *, query, max_bytes, limit_error=None):
    """Serialize to compact, deterministic UTF-8 JSON within ``max_bytes``.

    Returns ``(text, document)``. The document is validated *after* dumping;
    a violation raises :class:`ContractError` rather than emitting an invalid
    payload. If the document does not fit, a minimal valid document is
    produced and re-validated; if even that cannot fit, the caller's
    ``limit_error`` is raised.
    """

    document = build_document(result, query=query)

    text = _dump(document)

    if len(text.encode("utf-8")) <= max_bytes:
        problems = validate_document(json.loads(text))

        if problems:
            raise ContractError("contract_violation:" + ",".join(problems))

        return text, document

    reduced = _reduced(result, query=query)

    text = _dump(reduced)

    if len(text.encode("utf-8")) <= max_bytes:
        problems = validate_document(json.loads(text))

        if problems:
            raise ContractError("contract_violation:" + ",".join(problems))

        return text, reduced

    minimal = _minimal(result)

    text = _dump(minimal)

    if len(text.encode("utf-8")) > max_bytes:
        if limit_error is not None:
            raise limit_error("minimal_response_exceeds_limit")

        raise ContractError("minimal_response_exceeds_limit")

    problems = validate_document(json.loads(text))

    if problems:
        raise ContractError("contract_violation:" + ",".join(problems))

    return text, minimal


def _jsonable(value):
    """Coerce to JSON-safe primitives without inventing values.

    A callable or unknown object becomes its type name, never a guessed
    value, so a report field that carried a helper cannot break serialization
    but also cannot masquerade as data.
    """

    if value is None or isinstance(value, (bool, int, str)):
        return value

    if isinstance(value, float):
        return value if math.isfinite(value) else None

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
    )


def _reduced(result, *, query):
    """Drop optional sections and tracing data, keep the mandatory ones.

    The reduced document still carries the task, coverage, limitations and
    unmet requirements — the parts a consumer must not lose — but drops
    per-section detail beyond those, the full decision trail, recovery
    records and the bulky resource map. It is marked ``partial`` and says why.
    """

    kept = tuple(
        section for section in result.sections
        if section.kind in (
            SectionKind.TASK, SectionKind.COVERAGE,
            SectionKind.LIMITATIONS, SectionKind.UNMET,
        )
    )

    from dataclasses import replace

    trimmed = replace(
        result,
        status=ContextStatus.PARTIAL,
        sections=kept,
        decisions=(),
        recovery=(),
        resources={"reduced": True},
        limitations=tuple(sorted({
            *result.limitations, "response_reduced_to_fit",
        })),
    )

    document = build_document(trimmed, query=query)
    document["status"] = str(ContextStatus.PARTIAL)

    return document


def _minimal(result):
    return {
        "schema_version": SCHEMA_VERSION,
        "engine": ENGINE,
        "status": (
            str(result.status)
            if result.status in (
                ContextStatus.EMPTY, ContextStatus.INVALID_REQUEST,
            )
            else str(ContextStatus.PARTIAL)
        ),
        "task": {"intents": [], "targets": [], "source": "reduced"},
        "context": {"format": "structured", "sections": []},
        "budget": {
            "count_mode": result.statistics.token_mode
            if result.statistics.token_mode in _COUNT_MODES else "estimated",
            "token_limit_verified": False,
            "provider_equivalent": False,
            "estimated_tokens": None,
            "exact_tokens": None,
            "output_bytes": 0,
        },
        "requirements": {"satisfied": [], "partial": [], "unmet": []},
        "coverage": {
            "complete": False,
            "reasons": ["minimal_response"],
            "dimensions": {},
        },
        "evidence": [],
        "cache": {"used": result.metadata.cache_used},
        "resource_usage": {},
        "limitations": ["minimal_response"],
        "decisions": [],
        "recovery": [],
        "sql_executed": False,
        "database_modified": False,
        "live_database_verified": False,
    }


def _reject_non_finite(value):
    """A JSON document must not carry NaN or Infinity."""

    if isinstance(value, float) and not math.isfinite(value):
        raise TaskV3Error("Non-finite number in document")

    if isinstance(value, dict):
        for item in value.values():
            _reject_non_finite(item)
    elif isinstance(value, list):
        for item in value:
            _reject_non_finite(item)


__all__ = [
    "ENGINE",
    "REQUIRED_KEYS",
    "SCHEMA_VERSION",
    "ContractError",
    "build_document",
    "serialize",
    "validate_document",
]
