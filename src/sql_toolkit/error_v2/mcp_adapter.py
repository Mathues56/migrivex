"""Project-scoped MCP adapter for the Error Intelligence V2 diagnostic.

The MCP server authorizes exactly one project. This adapter reads that
project's migrations to build the AST and graph the correlation stage needs,
then runs the V2 pipeline. It accepts no path from the caller: there is no
project argument and no file argument.

Error text is untrusted data. It is parsed, bounded and diagnosed; nothing in
it is executed or treated as an instruction.
"""


import re

from .diagnostic_contract import validate_document
from .diagnostic_model import DiagnosticLimits, DiagnosticOptions
from .error_intelligence_engine import (
    DiagnosticResponseLimitError,
    ErrorIntelligenceV2,
)

#: A SQLSTATE is exactly five uppercase alphanumerics.
_SQLSTATE = re.compile(r"^[0-9A-Z]{5}$")

#: Tool-side input bound. A message larger than this is rejected.
MAX_MESSAGE_BYTES = 16384

#: Tool-side response bound, matching the other tools' envelope.
MAX_RESPONSE_BYTES = 190000

_MAX_TARGET = 512


def blocked(reason):
    return {
        "schema_version": "1.0",
        "engine": "error_intelligence_v2",
        "status": "invalid_request",
        "reason": reason,
        "root_cause_verified": False,
        "sql_executed": False,
        "database_modified": False,
        "live_database_verified": False,
        "recommendations_executed": False,
        "automatic_fix": False,
    }


def _load_project(root):
    """Read the authorized project's migrations into (filename, source)."""

    from pathlib import Path

    from ..project import DEFAULT_DIRECTORIES

    resolved_root = Path(root).resolve(strict=True)

    sources = []

    for relative in DEFAULT_DIRECTORIES:
        directory = resolved_root / relative

        if not directory.exists() or directory.is_symlink():
            continue

        resolved = directory.resolve(strict=True)

        if not resolved.is_relative_to(resolved_root):
            raise ValueError("Migration directory outside project")

        if not resolved.is_dir():
            continue

        for path in sorted(resolved.iterdir()):
            if not path.is_file() or path.suffix.lower() != ".sql":
                continue

            if path.is_symlink():
                raise ValueError("Migration symlink rejected")

            target = path.resolve(strict=True)

            if not target.is_relative_to(resolved):
                raise ValueError("Migration outside directory")

            sources.append((target.name, target.read_text(encoding="utf-8-sig")))

    return tuple(sources)


def _build_reports(stages_sources):
    """Build the optional correlation reports from a project's sources.

    Every report is optional: a project that cannot be read yields no AST and
    no graph, and the diagnostic reports the resulting gap rather than
    inventing a fact.
    """

    sources = tuple(stages_sources)

    if not sources:
        return {}

    from ..postgres_ast import extract

    merged = {"objects": []}

    for filename, source in sources:
        report = extract(source, filename)

        objects = report.get("objects")

        if isinstance(objects, (list, tuple)):
            merged["objects"].extend(objects)

    return {"ast": merged}


def diagnose_error_v2(
    root,
    sqlstate=None,
    message=None,
    target=None,
    max_output_bytes=180000,
):
    """Diagnose one reported error inside the authorized project."""

    if not isinstance(max_output_bytes, int) or not (
        4096 <= max_output_bytes <= MAX_RESPONSE_BYTES
    ):
        return blocked("invalid_output_limit")

    payload = {}

    if sqlstate is not None:
        if not isinstance(sqlstate, str) or not sqlstate.strip():
            return blocked("invalid_sqlstate")

        if len(sqlstate) > 16:
            return blocked("invalid_sqlstate")

        code = sqlstate.strip().upper()

        # The tool's argument is a code, not free text: reject a value that is
        # not exactly five alphanumerics instead of passing it downstream.
        if not _SQLSTATE.match(code):
            return blocked("invalid_sqlstate")

        payload["sqlstate"] = code

    if message is not None:
        if not isinstance(message, str):
            return blocked("invalid_message")

        if len(message.encode("utf-8")) > MAX_MESSAGE_BYTES:
            return blocked("message_too_large")

        payload["message"] = message

    if target is not None:
        if not isinstance(target, str) or not target:
            return blocked("invalid_target")

        if len(target) > _MAX_TARGET:
            return blocked("invalid_target")

        if "." in target:
            schema, name = target.rsplit(".", 1)
            payload["schema"] = schema
            payload["table"] = name
        else:
            payload["table"] = target

    if not payload:
        return blocked("no_error_input")

    try:
        reports = _load_project(root)
        extra = _build_reports(reports)
    except (OSError, ValueError):
        extra = {}
        reports = ()

    limits = DiagnosticLimits(
        max_input_bytes=MAX_MESSAGE_BYTES,
        max_diagnostic_bytes=max_output_bytes,
        # The diagnostic envelope may not exceed the tool limit; additional
        # response headroom is not needed since this adapter emits exactly
        # the diagnostic document.
        max_response_bytes=max_output_bytes,
    )

    engine = ErrorIntelligenceV2(limits)

    try:
        text, document = engine.diagnose_document(
            payload,
            ast=extra.get("ast"),
            options=DiagnosticOptions(max_output_bytes=max_output_bytes),
            limits=limits,
        )
    except DiagnosticResponseLimitError:
        return blocked("output_limit")
    except (OSError, ValueError, TypeError):
        return blocked("diagnosis_failed")

    problems = validate_document(document)

    if problems:
        return blocked("contract_invalid")

    if len(text.encode("utf-8")) > MAX_RESPONSE_BYTES:
        return blocked("response_limit")

    document["project_sources"] = len(reports)

    return document


__all__ = [
    "MAX_MESSAGE_BYTES",
    "MAX_RESPONSE_BYTES",
    "blocked",
    "diagnose_error_v2",
]
