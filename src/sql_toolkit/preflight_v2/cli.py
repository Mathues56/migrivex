"""Migration Preflight V2 command-line interface.

Reads a trusted local project, analyzes one candidate migration against the
historical migration set with the unified preflight engine and prints the
versioned JSON contract. Nothing is executed against a database.

Exit codes
----------
0   analysis complete within the model, no CRITICAL finding
1   internal failure (unreadable project, invalid arguments, response budget
    that cannot carry even the metadata)
2   analysis produced findings, or completed only partially / with a
    CRITICAL finding
3   the input could not be analyzed at all (no candidate, unreadable or
    empty migration set); the response says ``blocked`` and why

A successful analysis is *not* a safety guarantee: the response always
states whether coverage is complete and never claims that an observed
classification is an upper bound on risk.
"""

import argparse
import json
import sys
from pathlib import Path

from ..project import DEFAULT_DIRECTORIES
from .diagnostic_contract import validate_response
from .diagnostic_serialization import (
    DiagnosticResponseLimitError,
    serialize_result,
)
from .preflight_engine import MigrationPreflightEngine
from .risk_model import DiagnosticLimits, RiskV2Error

MAX_RESPONSE_BYTES = 190000

_LIMIT_DEFAULTS = {
    "max_files": 2000,
    "max_bytes": 32 * 1024 * 1024,
    "max_declarations": 100000,
    "max_operations": 20000,
    "max_objects": 50000,
    "max_nodes": 200000,
    "max_edges": 200000,
    "max_comparisons": 200000,
    "max_rules": 200000,
    "max_evidence": 200000,
    "max_findings": 20000,
    "max_work": 500000,
    "max_cores": 8,
}


def _blocked(reason, detail=None):
    payload = {
        "schema_version": "1.0",
        "engine": "migration_preflight_v2",
        "status": "blocked",
        "reason": reason,
        "sql_executed": False,
        "database_modified": False,
        "live_database_verified": False,
        "independent_audit_performed": False,
    }

    if detail:
        payload["detail"] = detail

    return payload


def _emit(payload, output_format="json"):
    if output_format == "text":
        from .text_report import render

        print(render(payload))

        return 0 if payload.get("status") not in ("blocked",) else 3

    print(json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ))

    return 0 if payload.get("status") not in ("blocked",) else 3


def _discover_directory(project):
    root = Path(project).resolve(strict=True)

    if not root.is_dir():
        raise ValueError("Invalid project directory")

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

    return root, candidates[0]


def _load_history(directory, limits):
    """Return ``(sources, default_name)`` for every migration, in order.

    Splitting a candidate from the history happens in
    :func:`_resolve_candidate`, so naming any migration leaves the rest as
    history and a candidate is never counted twice.
    """

    sources = []
    total = 0
    seen = set()

    entries = sorted(
        path for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() == ".sql"
    )

    if len(entries) > limits.max_files:
        raise ValueError("file_limit")

    for path in entries:
        if path.is_symlink():
            raise ValueError("Migration symlink rejected")

        resolved = path.resolve(strict=True)

        if not resolved.is_relative_to(directory):
            raise ValueError("Migration outside migration directory")

        if resolved.name in seen:
            raise ValueError("Duplicate migration filename")

        seen.add(resolved.name)

        try:
            source = resolved.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as error:
            raise ValueError("Migration unreadable") from error

        total += len(source.encode("utf-8"))

        if total > limits.max_bytes:
            raise ValueError("byte_limit")

        sources.append((resolved.name, source))

    if not sources:
        raise ValueError("no_migrations")

    return tuple(sources), sources[-1][0]


def _resolve_candidate(directory, loaded, filename):
    """Return ``(history, candidate)`` for the caller-named candidate.

    ``loaded`` is ``(sources, default_name)`` as produced by
    :func:`_load_history`. When ``filename`` is ``None`` the last migration
    in order is the candidate; otherwise the named migration is the
    candidate and every other migration is history, so a candidate is never
    counted twice.
    """

    sources, default_name = loaded

    if not filename:
        history = tuple(
            item for item in sources if item[0] != default_name
        )
        candidate = next(
            item for item in sources if item[0] == default_name
        )

        return history, candidate

    path = Path(filename)

    if not path.is_absolute():
        path = directory / path

    if path.is_symlink():
        raise ValueError("Candidate symlink rejected")

    resolved = path.resolve(strict=True)

    if not resolved.is_relative_to(directory):
        raise ValueError("Candidate outside migration directory")

    if resolved.suffix.lower() != ".sql":
        raise ValueError("Candidate must be a .sql file")

    if not any(item[0] == resolved.name for item in sources):
        raise ValueError("Candidate not inside migration set")

    remaining_history = tuple(
        item for item in sources if item[0] != resolved.name
    )

    try:
        source = resolved.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as error:
        raise ValueError("Candidate unreadable") from error

    return remaining_history, (resolved.name, source)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="migrivex preflight-v2",
        description=(
            "Static Migration Preflight V2 analysis. Never executes SQL and "
            "never contacts a database."
        ),
    )

    parser.add_argument(
        "--project",
        required=True,
        help="Trusted local project root",
    )

    parser.add_argument(
        "--candidate",
        default=None,
        help=(
            "Candidate migration file inside the project's migration "
            "directory; when omitted the last migration is analyzed"
        ),
    )

    parser.add_argument(
        "--postgres-version",
        type=int,
        default=None,
        help="Declared server version, for example 150000",
    )

    parser.add_argument(
        "--format",
        choices=("json", "text"),
        default="json",
        help=(
            "Output format: 'json' (default, the versioned machine "
            "contract) or 'text' (readable, grouped by statement)"
        ),
    )

    parser.add_argument("--max-findings", type=int, default=20000)
    parser.add_argument("--max-response-bytes", type=int, default=MAX_RESPONSE_BYTES)
    parser.add_argument("--max-cores", type=int, default=8)
    parser.add_argument("--max-work", type=int, default=500000)

    return parser


def _limits(args, parser):
    if args.max_response_bytes < 1 or args.max_response_bytes > MAX_RESPONSE_BYTES:
        parser.error("Invalid max-response-bytes")

    if not 1 <= args.max_cores <= 8:
        parser.error("Invalid max-cores")

    if not 0 <= args.max_findings <= _LIMIT_DEFAULTS["max_findings"]:
        parser.error("Invalid max-findings")

    if args.max_work < 0:
        parser.error("Invalid max-work")

    if args.postgres_version is not None and (
        args.postgres_version < 90000 or args.postgres_version > 999999
    ):
        parser.error("Invalid postgres-version")

    try:
        return DiagnosticLimits(
            max_findings=args.max_findings,
            max_response_bytes=args.max_response_bytes - 1,
            max_cores=args.max_cores,
            max_work=args.max_work,
        )
    except RiskV2Error:
        parser.error("Invalid limits")


def main(argv=None):
    try:
        return _main(argv)
    except BrokenPipeError:
        # Output piped to ``head`` or similar and closed early: not an error.
        import os

        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())

        return 0


def _main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    limits = _limits(args, parser)

    try:
        _root, directory = _discover_directory(args.project)
    except (OSError, ValueError) as error:
        return _emit(_blocked("project_unavailable", str(error)), args.format)

    try:
        loaded = _load_history(directory, limits)
        history, candidate = _resolve_candidate(
            directory, loaded, args.candidate,
        )
    except (OSError, ValueError) as error:
        return _emit(_blocked("input_unavailable", str(error)), args.format)

    if candidate is None:
        return _emit(_blocked(
            "insufficient_history",
            "A candidate migration is required",
        ), args.format)

    context = {"postgres_version": args.postgres_version}

    try:
        result = MigrationPreflightEngine(limits).analyze(
            history, candidate, context=context,
        )
    except (RiskV2Error, OSError, ValueError) as error:
        return _emit(_blocked("analysis_failed", str(error)), args.format)

    try:
        raw = serialize_result(result, limits)
    except DiagnosticResponseLimitError as error:
        print(
            json.dumps(_blocked("response_budget_exhausted", str(error))),
            file=sys.stderr,
        )

        return 1

    violations = validate_response(raw, limits.max_response_bytes)

    if violations:
        print(
            json.dumps({
                **_blocked("contract_violation"),
                "violations": list(violations),
            }, sort_keys=True),
            file=sys.stderr,
        )

        return 1

    serialized = json.loads(raw)

    if args.format == "text":
        from .text_report import render

        print(render(serialized, candidate[1], candidate[0]))
    else:
        print(raw)

    if serialized["resource_usage"].get("findings_omitted", 0):
        # The response is honest about the omission; the exit code says the
        # analysis was not fully carried.
        return 2

    if result.criticals:
        return 2

    if not result.coverage_complete() or result.findings:
        return 2

    return 0


if __name__ == "__main__":
    sys.exit(main())
