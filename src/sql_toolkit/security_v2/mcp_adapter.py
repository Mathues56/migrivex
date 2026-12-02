"""Project-scoped Security Intelligence V2 MCP adapter."""

import json
from pathlib import Path

from ..project import DEFAULT_DIRECTORIES
from .cli import error_payload
from .limits import SecurityLimits
from .model import EnvironmentProfile
from .project_loader import load_migrations
from .supabase_context import SupabaseContext
from .validation_engine import SecurityValidationEngine
from .validation_model import ValidationOptions


def blocked(reason):
    result = error_payload(reason)
    result["status"] = "blocked"
    result["tool"] = "sql-toolkit-security-v2"
    return result


def discover_directory(root):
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


def security_review_v2(
    project,
    profile="unknown",
    limit=100,
):
    """Review only the project authorized by the MCP server."""

    if type(limit) is not int or not 1 <= limit <= 1000:
        return blocked("invalid_finding_limit")

    try:
        environment = EnvironmentProfile(profile)

        directory = discover_directory(project)

        limits = SecurityLimits(
            max_findings=limit,
            max_response_bytes=190000,
        )

        loaded = load_migrations(
            directory,
            limits,
        )

        if not loaded.complete:
            return blocked(
                loaded.reasons[0]
            )

        engine = SecurityValidationEngine(
            options=ValidationOptions(
                max_findings=limit,
                max_response_bytes=190000,
            ),
            security_limits=limits,
            context=SupabaseContext(
                profile=environment,
            ),
        )

        result = engine.review(
            loaded.migrations
        )

        if result.response is None:
            return blocked(
                "security_response_unavailable"
            )

        if not result.contract_valid:
            return blocked(
                "security_contract_invalid"
            )

        payload = json.loads(
            result.response
        )

        payload.update({
            "tool": "sql-toolkit-security-v2",
            "status": str(result.status),
            "environment_profile": str(environment),
            "files_loaded": loaded.files_loaded,
            "source_bytes": loaded.bytes_read,
        })

        encoded = json.dumps(
            payload,
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode("utf-8")

        if len(encoded) > 200000:
            return blocked("response_bytes_limit")

        return payload

    except (OSError, ValueError, RuntimeError):
        return blocked("security_analysis_failed")
