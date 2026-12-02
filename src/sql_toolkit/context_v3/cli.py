"""Command-line entry for Context Optimizer V3 (Core 08).

Static analysis of historical migrations only. Never executes SQL, never
contacts a database. Exit codes:

- 0  complete within the model
- 2  partial, empty, resource-limited or tokenizer-unavailable (honest gap)
- 1  invalid request or unrecoverable failure
"""

import argparse
import json
import sys

from .assembly_model import ContextOptions
from .context_contract import ContractError
from .context_engine import ContextOptimizerV3
from .limits import TaskV3Error

_MAX_QUERY = 2048


def build_parser():
    parser = argparse.ArgumentParser(
        prog="migrivex context-v3",
        description=(
            "Assemble a bounded, verified context for a PostgreSQL project. "
            "Reads historical migrations only; never executes SQL."
        ),
    )

    parser.add_argument("--project", required=True)
    parser.add_argument("--query", required=True)

    parser.add_argument("--token-budget", type=int, default=4096)
    parser.add_argument("--max-output-bytes", type=int, default=200000)
    parser.add_argument(
        "--count-mode", choices=["estimated", "exact", "byte_only"],
        default="estimated",
    )
    parser.add_argument("--cache", action="store_true")
    parser.add_argument("--cache-root", default=None)
    parser.add_argument("--security", action="store_true")
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--no-recovery", action="store_true")

    return parser


def _blocked(reason):
    return {
        "schema_version": "1.0",
        "engine": "context_optimizer_v3",
        "status": "blocked",
        "reason": reason,
        "sql_executed": False,
        "database_modified": False,
        "live_database_verified": False,
    }


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.query.strip() or len(args.query) > _MAX_QUERY:
        print(json.dumps(_blocked("invalid_query"), sort_keys=True))

        return 1

    if args.token_budget < 256 or args.token_budget > 200000:
        print(json.dumps(_blocked("invalid_token_budget"), sort_keys=True))

        return 1

    if args.max_output_bytes < 512:
        print(json.dumps(_blocked("invalid_output_bytes"), sort_keys=True))

        return 1

    options = ContextOptions(
        token_budget=args.token_budget,
        max_output_bytes=args.max_output_bytes,
        count_mode=args.count_mode,
        use_cache=args.cache,
        cache_root=args.cache_root,
        enable_security=args.security,
        enable_preflight=args.preflight,
        enable_recovery=not args.no_recovery,
    )

    try:
        text, document = ContextOptimizerV3().optimize_document(
            args.project, args.query, options=options,
        )
    except (OSError, ValueError, TaskV3Error) as error:
        print(json.dumps(
            _blocked(f"analysis_failed:{type(error).__name__}"),
            sort_keys=True,
        ))

        return 1

    except ContractError as error:
        print(json.dumps(
            _blocked(f"contract:{error}"), sort_keys=True,
        ))

        return 1

    print(text)

    status = document.get("status")

    if status == "complete_within_model":
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
