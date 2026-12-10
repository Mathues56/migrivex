"""Wire protocol between the supervisor and a native parser worker.

Design constraints (Phase 03):

- **No pickle, no eval, no dynamic execution.** Messages are newline-delimited
  JSON objects only. ``json`` is safe for data; it cannot execute code.
- **Strict framing.** Every message is one JSON object per line (``\\n``
  terminated). Lines are capped by :data:`MAX_MESSAGE_BYTES`; a longer line is a
  protocol violation, not a hint to keep reading.
- **Allow-listed operations.** Only the operations in :data:`OPERATIONS` are
  accepted. Unknown operations are rejected before any parsing happens.
- **SQL is untrusted data, never an instruction.** The worker treats the ``sql``
  value as an opaque string; it is never interpolated into a command.
- **Structured errors, separated from results.** A reply is either
  ``{"ok": true, "result": ...}`` or ``{"ok": false, "error": {...}}``. The
  supervisor never interprets an error as a partial result.
- **Versioned.** Messages carry a protocol version; a mismatch is rejected.

Encoding note: SQL is carried as a JSON string, so it may contain any Unicode.
A NUL character survives JSON encoding as ``\\u0000`` and reaches the worker
intact; the worker passes the bytes to libpg_query exactly as received.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

#: Protocol version. Bump on any breaking change to message shape.
PROTOCOL_VERSION = 1

#: Hard cap on a single framed line, in bytes. Prevents unbounded buffering.
MAX_MESSAGE_BYTES = 8 * 1024 * 1024

#: Allowed operations. Anything else is rejected.
OPERATIONS = frozenset({
    "parse_json",
    "parse_ast",
    "scan",
    "split",
    "fingerprint",
    "is_utility",
    "ping",
    "shutdown",
})

#: Operations that mutate nothing and are safe to call for health checks.
READ_ONLY = frozenset(OPERATIONS - {"shutdown"})


class ProtocolError(ValueError):
    """A message violated framing, version, or type rules."""


@dataclass(frozen=True)
class Request:
    version: int
    request_id: str
    operation: str
    sql: str


def encode_request(request_id: str, operation: str, sql: str) -> bytes:
    """Serialise a request to one framed line."""

    _validate_operation(operation)
    payload = {
        "v": PROTOCOL_VERSION,
        "id": request_id,
        "op": operation,
        "sql": sql,
    }
    line = json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
    encoded = line.encode("utf-8")
    if len(encoded) > MAX_MESSAGE_BYTES:
        raise ProtocolError(
            f"request is {len(encoded)} bytes, limit is {MAX_MESSAGE_BYTES}"
        )
    return encoded + b"\n"


def decode_request(line: bytes) -> Request:
    """Parse one framed request line, validating strictly."""

    if len(line) > MAX_MESSAGE_BYTES:
        raise ProtocolError("request exceeds MAX_MESSAGE_BYTES")
    try:
        text = line.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ProtocolError(f"request is not valid UTF-8: {error}") from error
    try:
        payload = json.loads(text)
    except ValueError as error:
        raise ProtocolError(f"request is not valid JSON: {error}") from error
    if not isinstance(payload, dict):
        raise ProtocolError("request must be a JSON object")

    version = payload.get("v")
    if version != PROTOCOL_VERSION:
        raise ProtocolError(
            f"unsupported protocol version {version!r} (expected {PROTOCOL_VERSION})"
        )
    request_id = payload.get("id")
    if not isinstance(request_id, str) or not request_id:
        raise ProtocolError("request id must be a non-empty string")
    operation = payload.get("op")
    _validate_operation(operation)
    sql = payload.get("sql", "")
    if not isinstance(sql, str):
        raise ProtocolError("sql must be a string")

    return Request(version=version, request_id=request_id, operation=operation, sql=sql)


def encode_ok(request_id: str, result: Any) -> bytes:
    line = json.dumps(
        {"v": PROTOCOL_VERSION, "id": request_id, "ok": True, "result": result},
        ensure_ascii=True,
        separators=(",", ":"),
    )
    return line.encode("utf-8") + b"\n"


def encode_error(
    request_id: str, kind: str, message: str, *, cursorpos: int = 0
) -> bytes:
    line = json.dumps(
        {
            "v": PROTOCOL_VERSION,
            "id": request_id,
            "ok": False,
            "error": {"kind": kind, "message": message, "cursorpos": cursorpos},
        },
        ensure_ascii=True,
        separators=(",", ":"),
    )
    return line.encode("utf-8") + b"\n"


def decode_reply(line: bytes, expected_id: str) -> dict[str, Any]:
    """Parse a reply, validating framing, version, and request identity."""

    if len(line) > MAX_MESSAGE_BYTES:
        raise ProtocolError("reply exceeds MAX_MESSAGE_BYTES")
    try:
        payload = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ProtocolError(f"reply is not valid framed JSON: {error}") from error
    if not isinstance(payload, dict):
        raise ProtocolError("reply must be a JSON object")
    if payload.get("v") != PROTOCOL_VERSION:
        raise ProtocolError("reply protocol version mismatch")
    if payload.get("id") != expected_id:
        raise ProtocolError(
            f"reply id {payload.get('id')!r} != request id {expected_id!r}"
        )
    if payload.get("ok") is True:
        if "result" not in payload:
            raise ProtocolError("ok reply missing result")
    elif payload.get("ok") is False:
        error = payload.get("error")
        if not isinstance(error, dict) or "kind" not in error:
            raise ProtocolError("error reply missing structured error")
    else:
        raise ProtocolError("reply ok must be boolean")
    return payload


def _validate_operation(operation: Any) -> None:
    if not isinstance(operation, str) or operation not in OPERATIONS:
        raise ProtocolError(f"operation {operation!r} is not allowed")


__all__ = [
    "MAX_MESSAGE_BYTES",
    "OPERATIONS",
    "PROTOCOL_VERSION",
    "READ_ONLY",
    "ProtocolError",
    "Request",
    "decode_reply",
    "decode_request",
    "encode_error",
    "encode_ok",
    "encode_request",
]
