"""Command-line entry for Error Intelligence V2 (Engine 06, Core 08).

Static diagnosis of one reported PostgreSQL error. Never executes SQL, never
contacts a database. Exit codes:

- 0  complete within the model
- 2  partial, unsupported or resource-limited (honest gap)
- 1  invalid request or unrecoverable failure
"""

import argparse
import json
import sys

from .diagnostic_contract import ContractError, validate_document
from .diagnostic_model import DiagnosticLimits, DiagnosticOptions
from .limits import ErrorV2Error

_MAX_MESSAGE = 65536


def build_parser():
    parser = argparse.ArgumentParser(
        prog="migrivex diagnose-v2",
        description=(
            "Diagnose a reported PostgreSQL error using static analysis. "
            "Never executes SQL and never contacts a database."
        ),
    )

    parser.add_argument("--sqlstate", default=None)
    parser.add_argument("--message", default=None)
    parser.add_argument("--target", default=None)
    parser.add_argument("--schema", default=None)
    parser.add_argument("--table", default=None)
    parser.add_argument("--column", default=None)
    parser.add_argument("--constraint", default=None)
    parser.add_argument("--severity", default=None)
    parser.add_argument("--structured", default=None,
                        help="Path to a JSON object with error fields.")
    parser.add_argument("--max-output-bytes", type=int, default=190000)
    parser.add_argument("--json", action="store_true")

    return parser


def _blocked(reason):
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


def _input_from_args(args):
    if args.structured:
        from pathlib import Path

        path = Path(args.structured)

        if not path.is_file():
            raise ValueError("structured_file_missing")

        if path.stat().st_size > _MAX_MESSAGE:
            raise ValueError("structured_file_too_large")

        payload = json.loads(path.read_text(encoding="utf-8-sig"))

        if not isinstance(payload, dict):
            raise ValueError("structured_not_object")

        if args.sqlstate:
            payload.setdefault("sqlstate", args.sqlstate)

        if args.message:
            payload.setdefault("message", args.message)

        return payload

    payload = {}

    if args.sqlstate:
        payload["sqlstate"] = args.sqlstate

    if args.message:
        payload["message"] = args.message

    if args.severity:
        payload["severity"] = args.severity

    if args.schema:
        payload["schema"] = args.schema

    if args.table:
        payload["table"] = args.table

    if args.column:
        payload["column"] = args.column

    if args.constraint:
        payload["constraint"] = args.constraint

    if args.target:
        if "." in args.target:
            schema, name = args.target.rsplit(".", 1)
            payload.setdefault("schema", schema)
            payload.setdefault("table", name)
        else:
            payload.setdefault("table", args.target)

    if not payload:
        raise ValueError("no_error_input")

    return payload


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.max_output_bytes < 512 or args.max_output_bytes > 200000:
        print(json.dumps(_blocked("invalid_output_bytes"), sort_keys=True))
        return 1

    try:
        error_input = _input_from_args(args)
    except (OSError, ValueError, json.JSONDecodeError):
        print(json.dumps(_blocked("invalid_error_input"), sort_keys=True))
        return 1

    from .error_intelligence_engine import (
        DiagnosticResponseLimitError,
        ErrorIntelligenceV2,
    )

    limits = DiagnosticLimits(
        max_input_bytes=_MAX_MESSAGE,
        max_diagnostic_bytes=args.max_output_bytes,
        max_response_bytes=max(args.max_output_bytes, 200000),
    )

    try:
        text, document = ErrorIntelligenceV2(limits).diagnose_document(
            error_input,
            options=DiagnosticOptions(
                max_output_bytes=args.max_output_bytes,
            ),
            limits=limits,
        )
    except DiagnosticResponseLimitError:
        print(json.dumps(_blocked("output_limit"), sort_keys=True))
        return 1
    except ContractError as error:
        print(json.dumps(_blocked(f"contract:{error}"), sort_keys=True))
        return 1
    except ErrorV2Error:
        print(json.dumps(_blocked("invalid_error_input"), sort_keys=True))
        return 1

    problems = validate_document(document)

    if problems:
        print(json.dumps(_blocked("contract_invalid"), sort_keys=True))
        return 1

    print(text)

    if document.get("status") == "complete_within_model":
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
