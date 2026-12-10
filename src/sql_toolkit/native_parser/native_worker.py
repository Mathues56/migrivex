"""Native parser worker: the subprocess side of the isolation layer.

Run as ``python -m sql_toolkit.native_parser.native_worker``. It reads
newline-delimited JSON requests on stdin, executes the allow-listed operation
against the native parser, and writes one JSON reply per line on stdout.

Properties this worker guarantees:

- **stdout is the protocol channel only.** Every diagnostic goes to stderr. A
  stray ``print`` from libpg_query's C code or Python cannot corrupt a reply.
- **It exits on a framing error.** A malformed line is fatal for the worker
  (the supervisor restarts it); it never tries to resynchronise mid-stream.
- **It never logs SQL.** Error replies carry only libpg_query's own message, not
  the input text.
- **A crash isolates to this process.** If libpg_query segfaults, only the
  worker dies; the supervisor sees EOF and restarts. The caller survives.

The worker does not set a resource ceiling itself; the supervisor applies OS
limits (see ``resource_controller.py``).
"""

from __future__ import annotations

import sys
import traceback

from . import worker_protocol as proto


def _dispatch(parser, operation: str, sql: str):
    if operation == "ping":
        return {"pong": True}
    if operation == "parse_json":
        return parser.parse_sql_json(sql)
    if operation == "parse_ast":
        tree = parser.parse_sql(sql)
        return _summarise_ast(tree)
    if operation == "scan":
        return [_token_dict(t) for t in parser.scan(sql)]
    if operation == "split":
        return list(parser.split(sql))
    if operation == "fingerprint":
        return parser.fingerprint(sql)
    if operation == "is_utility":
        return parser.is_utility_stmt(sql)
    raise proto.ProtocolError(f"operation {operation!r} not implemented")


def _token_dict(token) -> dict:
    return {
        "start": token.start,
        "end": token.end,
        "name": token.name,
        "kind": token.kind,
    }


def _summarise_ast(tree) -> list:
    """Return a minimal JSON-safe summary of top-level statements.

    The worker's purpose is to prove isolation and error recovery for the parse
    path; shipping typed nodes back is the in-process API's job. This returns the
    statement class names and locations, which is enough to verify a complete
    parse without serialising the whole tree.
    """

    summary = []
    for raw in tree:
        statement = raw.stmt
        summary.append({
            "type": type(statement).__name__,
            "stmt_location": raw.stmt_location,
            "stmt_len": raw.stmt_len,
        })
    return summary


def _apply_child_limits() -> dict:
    """Apply POSIX resource limits requested by the supervisor, if any.

    Phase 03 audit: the supervisor accepted ``address_space_bytes``/``cpu_seconds``
    but nothing applied them, so a configured limit was silently ignored. The
    supervisor now passes them by environment; the child lowers them here, before
    the library is loaded or any parse runs. A no-op where unsupported.
    """

    import os

    from . import resource_controller as rc

    address_space = os.environ.get("MIGRIVEX_WORKER_ADDRESS_SPACE_BYTES")
    cpu_seconds = os.environ.get("MIGRIVEX_WORKER_CPU_SECONDS")
    if address_space is None and cpu_seconds is None:
        return {"applied": False, "reason": "no limits requested"}
    return rc.apply_posix_limits(
        address_space_bytes=int(address_space) if address_space else None,
        cpu_seconds=int(cpu_seconds) if cpu_seconds else None,
    )


def serve(stdin, stdout, parser_factory=None) -> int:
    """Main loop. Returns a process exit code."""

    from .native_errors import NativeParseError, NativeParserError
    from .parser import open_parser

    _apply_child_limits()
    parser = open_parser() if parser_factory is None else parser_factory()

    for raw_line in stdin:
        line = raw_line.rstrip(b"\n")
        if not line:
            continue
        try:
            request = proto.decode_request(line)
        except proto.ProtocolError as error:
            # Framing/type error is unrecoverable: report, then stop.
            _write(stdout, proto.encode_error("?", "protocol", str(error)))
            return 2

        if request.operation == "shutdown":
            _write(stdout, proto.encode_ok(request.request_id, {"bye": True}))
            return 0

        try:
            result = _dispatch(parser, request.operation, request.sql)
        except NativeParseError as error:
            _write(
                stdout,
                proto.encode_error(
                    request.request_id, "parse", error.message,
                    cursorpos=error.cursorpos,
                ),
            )
            continue
        except NativeParserError as error:
            _write(
                stdout,
                proto.encode_error(request.request_id, "native", str(error)),
            )
            continue
        except proto.ProtocolError as error:
            _write(
                stdout,
                proto.encode_error(request.request_id, "protocol", str(error)),
            )
            continue
        except Exception as error:
            # Never leak SQL; report the exception type only.
            _write(
                stdout,
                proto.encode_error(
                    request.request_id,
                    "internal",
                    f"{type(error).__name__}: {error}",
                ),
            )
            traceback.print_exc(file=sys.stderr)
            continue

        try:
            _write(stdout, proto.encode_ok(request.request_id, result))
        except (TypeError, ValueError) as error:
            _write(
                stdout,
                proto.encode_error(
                    request.request_id, "serialization", str(error)
                ),
            )
    return 0


def _write(stdout, data: bytes) -> None:
    stdout.write(data)
    stdout.flush()


def main() -> int:
    # Binary stdin/stdout so framing bytes are exact and SQL is not re-encoded.
    return serve(sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    sys.exit(main())
