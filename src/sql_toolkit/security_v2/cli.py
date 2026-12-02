"""Independent Security Intelligence V2 command-line interface."""

import argparse
import json
import sys

from .limits import SecurityLimits
from .model import EnvironmentProfile
from .project_loader import load_migrations
from .supabase_context import SupabaseContext
from .validation_engine import SecurityValidationEngine
from .validation_model import (
    ValidationOptions,
    ValidationStatus,
)


def error_payload(reason):
    return {
        "status": "partial",
        "scope": "historical_migrations",
        "complete": False,
        "reasons": [reason],
        "current_findings": [],
        "historical_changes": [],
        "effective_permissions_verified": False,
        "tenant_isolation_verified": False,
        "live_database_verified": False,
        "sql_executed": False,
        "database_modified": False,
    }


def emit_error(reason, max_bytes):
    raw = json.dumps(
        error_payload(reason),
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    )

    if len(raw.encode("utf-8")) + 1 > max_bytes:
        print(
            "Response budget too small.",
            file=sys.stderr,
        )

        return 2

    print(raw)
    return 2


def build_parser():
    parser = argparse.ArgumentParser(
        prog="migrivex-security-v2",
        description=(
            "Static analysis of historical PostgreSQL migrations"
        ),
    )

    parser.add_argument(
        "--migrations",
        required=True,
        help="Trusted local migration directory",
    )

    parser.add_argument(
        "--profile",
        choices=tuple(
            str(item)
            for item in EnvironmentProfile
        ),
        default=str(EnvironmentProfile.UNKNOWN),
    )

    parser.add_argument(
        "--api-state",
        choices=("enabled", "disabled", "unknown"),
        default="unknown",
    )

    parser.add_argument(
        "--exposed-schema",
        action="append",
        default=None,
    )

    parser.add_argument(
        "--max-files",
        type=int,
        default=2000,
    )

    parser.add_argument(
        "--max-bytes",
        type=int,
        default=32 * 1024 * 1024,
    )

    parser.add_argument(
        "--max-findings",
        type=int,
        default=1000,
    )

    parser.add_argument(
        "--max-response-bytes",
        type=int,
        default=200000,
    )

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    hard_limits = {
        "max_files": 2000,
        "max_bytes": 32 * 1024 * 1024,
        "max_findings": 1000,
        "max_response_bytes": 200000,
    }

    for key, maximum in hard_limits.items():
        value = getattr(args, key)

        if not 0 <= value <= maximum:
            parser.error(f"Invalid {key}")

    if args.max_response_bytes < 1:
        parser.error("Invalid response budget")

    try:
        limits = SecurityLimits(
            max_files=args.max_files,
            max_bytes=args.max_bytes,
            max_findings=args.max_findings,
            max_response_bytes=args.max_response_bytes - 1,
        )

        options = ValidationOptions(
            max_findings=args.max_findings,
            max_response_bytes=args.max_response_bytes - 1,
        )

        api_enabled = {
            "enabled": True,
            "disabled": False,
            "unknown": None,
        }[args.api_state]

        context = SupabaseContext(
            profile=EnvironmentProfile(args.profile),
            api_enabled=api_enabled,
            exposed_schemas=(
                None
                if args.exposed_schema is None
                else tuple(args.exposed_schema)
            ),
        )

    except (TypeError, ValueError):
        parser.error("Invalid security configuration")

    loaded = load_migrations(
        args.migrations,
        limits,
    )

    if not loaded.complete:
        return emit_error(
            loaded.reasons[0],
            args.max_response_bytes,
        )

    result = SecurityValidationEngine(
        options=options,
        security_limits=limits,
        context=context,
    ).review(loaded.migrations)

    if result.response is None:
        return emit_error(
            "security_response_unavailable",
            args.max_response_bytes,
        )

    print(result.response)

    if result.status != ValidationStatus.ANALYZED:
        return 2

    if result.diagnostics.entries:
        return 2

    return 0


if __name__ == "__main__":
    sys.exit(main())
