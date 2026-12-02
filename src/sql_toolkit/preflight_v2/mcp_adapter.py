"""Project-scoped MCP adapter for the Migration Preflight V2 engine.

The MCP server authorizes exactly one project. This adapter never accepts a
path from the caller beyond a candidate filename relative to the project's
single discovered migration directory; it rejects traversal, symlinks,
redirects and anything resolving outside that directory. It returns the same
versioned JSON payload as the CLI, already validated against the contract.
"""

import json
from pathlib import Path

from ..project import DEFAULT_DIRECTORIES
from .cli import MAX_RESPONSE_BYTES
from .diagnostic_contract import validate_response
from .diagnostic_serialization import (
    DiagnosticResponseLimitError,
    serialize_result,
)
from .preflight_engine import MigrationPreflightEngine
from .risk_model import DiagnosticLimits, RiskV2Error

_MAX_POSTGRES_VERSION = 999999
_MIN_POSTGRES_VERSION = 90000


def blocked(reason):
    return {
        "schema_version": "1.0",
        "engine": "migration_preflight_v2",
        "status": "blocked",
        "reason": reason,
        "sql_executed": False,
        "database_modified": False,
        "live_database_verified": False,
        "independent_audit_performed": False,
    }


def discover_directory(root):
    """Return the project's single migration directory, or raise."""

    root = Path(root).resolve(strict=True)

    candidates = []

    for relative in DEFAULT_DIRECTORIES:
        path = root / relative

        if not path.exists():
            continue

        if path.is_symlink():
            raise ValueError("Migration symlink rejected")

        resolved = path.resolve(strict=True)

        if not resolved.is_relative_to(root):
            raise ValueError("Migration directory outside project")

        if not resolved.is_dir():
            raise ValueError("Invalid migration directory")

        if resolved not in candidates:
            candidates.append(resolved)

    if len(candidates) != 1:
        raise ValueError("Migration directory unresolved")

    return candidates[0]


def _load(directory, limits):
    entries = sorted(
        path for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() == ".sql"
    )

    if len(entries) > limits.max_files:
        raise ValueError("file_limit")

    sources = []
    total = 0
    seen = set()

    for path in entries:
        if path.is_symlink():
            raise ValueError("Migration symlink rejected")

        resolved = path.resolve(strict=True)

        if not resolved.is_relative_to(directory):
            raise ValueError("Migration outside migration directory")

        if resolved.name in seen:
            raise ValueError("Duplicate migration filename")

        seen.add(resolved.name)

        source = resolved.read_text(encoding="utf-8-sig")

        total += len(source.encode("utf-8"))

        if total > limits.max_bytes:
            raise ValueError("byte_limit")

        sources.append((resolved.name, source))

    if not sources:
        raise ValueError("no_migrations")

    return sources


def _resolve(directory, sources, filename):
    path = Path(filename)

    if path.is_absolute() or ".." in path.parts:
        raise ValueError("Candidate path rejected")

    if len(path.parts) != 1:
        raise ValueError("Candidate must be a bare filename")

    target = directory / path

    if target.is_symlink():
        raise ValueError("Candidate symlink rejected")

    resolved = target.resolve(strict=True)

    if not resolved.is_relative_to(directory):
        raise ValueError("Candidate outside migration directory")

    if resolved.suffix.lower() != ".sql":
        raise ValueError("Candidate must be a .sql file")

    if not any(name == resolved.name for name, _ in sources):
        # A candidate outside the discovered migration set would be analyzed
        # against a history that does not contain it; that is not this
        # tool's contract.
        raise ValueError("Candidate not inside migration set")

    return resolved.name, resolved.read_text(encoding="utf-8-sig")


def _normalize_limit(limit):
    if type(limit) is not int or not 1 <= limit <= 20000:
        return None

    return limit


def _normalize_version(postgres_version):
    if postgres_version is None:
        return None

    if type(postgres_version) is not int:
        raise ValueError("Invalid postgres_version")

    if not _MIN_POSTGRES_VERSION <= postgres_version <= _MAX_POSTGRES_VERSION:
        raise ValueError("Invalid postgres_version")

    return postgres_version


def preflight_v2(
    project,
    candidate=None,
    *,
    postgres_version=None,
    limit=2000,
):
    """Analyze one candidate inside the authorized project.

    ``candidate`` is a bare filename inside the single discovered migration
    directory. When omitted, the last migration in order is analyzed and the
    rest are history. A project with a single migration is analyzed with an
    empty history, which the result reports as an unknown structural state
    rather than as an absence of risk.
    """

    normalized = _normalize_limit(limit)

    if normalized is None:
        return blocked("invalid_finding_limit")

    try:
        version = _normalize_version(postgres_version)
        directory = discover_directory(project)

        limits = DiagnosticLimits(
            max_findings=normalized,
            max_response_bytes=MAX_RESPONSE_BYTES,
        )

        sources = _load(directory, limits)

        if candidate is None:
            history = tuple(sources[:-1])
            target = sources[-1]
        else:
            if not isinstance(candidate, str) or not candidate:
                return blocked("invalid_candidate")

            target = _resolve(directory, sources, candidate)

            history = tuple(
                item for item in sources if item[0] != target[0]
            )

        result = MigrationPreflightEngine(limits).analyze(
            history,
            target,
            context={"postgres_version": version},
        )

        raw = serialize_result(result, limits)

        violations = validate_response(raw, limits.max_response_bytes)

        if violations:
            return {
                **blocked("contract_violation"),
                "violations": list(violations),
            }

        payload = json.loads(raw)

        payload["tool"] = "sql-toolkit-preflight-v2"
        payload["candidate"] = target[0]

        encoded = json.dumps(
            payload,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")

        if len(encoded) > MAX_RESPONSE_BYTES:
            return blocked("response_bytes_limit")

        return payload

    except DiagnosticResponseLimitError:
        return blocked("response_budget_exhausted")

    except (OSError, ValueError, RiskV2Error):
        return blocked("preflight_analysis_failed")


__all__ = [
    "blocked",
    "discover_directory",
    "preflight_v2",
]
