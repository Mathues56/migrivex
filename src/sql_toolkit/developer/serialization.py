"""Deterministic JSON and bounded serialization (Phase 01).

The developer commands emit compact, sorted JSON so output is byte-stable for
a given environment, and enforce a byte ceiling the same way the engines do:
a value that would exceed the limit is replaced by an explicit marker rather
than truncated mid-fact.
"""

import json
import math

from .model import DevError

#: Default ceiling for a developer-command document.
MAX_BYTES = 262144


def _jsonable(value):
    if value is None or isinstance(value, (bool, int, str)):
        return value

    if isinstance(value, float):
        if not math.isfinite(value):
            raise DevError("Non-finite number in output")
        return value

    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}

    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]

    return f"<{type(value).__name__}>"


def dumps(document, *, max_bytes=MAX_BYTES):
    """Compact, sorted, ASCII-safe JSON within ``max_bytes``."""

    text = json.dumps(
        _jsonable(document),
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    )

    if len(text.encode("utf-8")) <= max_bytes:
        return text

    # Never cut a fact in half: replace the payload with a bounded marker that
    # still states what happened.
    oversize = {
        "tool": document.get("tool", "migrivex"),
        "command": document.get("command"),
        "status": "resource_limit",
        "reason": "output_exceeds_byte_limit",
        "limit_bytes": max_bytes,
        "truncated": True,
        "sql_executed": False,
        "database_modified": False,
    }

    return json.dumps(
        oversize,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    )


def write_json(document, stream, *, max_bytes=MAX_BYTES):
    """Write ``document`` as JSON plus a trailing newline."""

    stream.write(dumps(document, max_bytes=max_bytes))
    stream.write("\n")


__all__ = [
    "MAX_BYTES",
    "dumps",
    "write_json",
]
