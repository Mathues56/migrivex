"""Scanner front-end: decode libpg_query's scan protobuf without a protobuf runtime.

``pg_query_scan`` returns a protobuf-encoded ``ScanResult``. Rather than depend
on ``protobuf`` at runtime (another package, and another supply-chain surface),
this module decodes the wire format directly, driven by the schema we already
ship (``ast_schema``). The protobuf wire format is stable and simple; the schema
tells us each field's number and type.

The public result mirrors pglast's ``Token`` namedtuple fields the engines use
(``start``, ``end``, ``name``, ``kind``), where ``start``/``end`` are **byte**
offsets and ``end`` is inclusive.

Only the ``ScanResult``/``ScanToken`` messages are decoded here; the general
builder handles the full parse tree. Depth/size limits are enforced by the
caller (see ``limits.py``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import ast_schema
from .native_errors import NativeParserError

# --- minimal protobuf wire-format reader ---------------------------------

_WIRE_VARINT = 0
_WIRE_64BIT = 1
_WIRE_LEN = 2
_WIRE_32BIT = 5


def _read_varint(data: bytes, index: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if index >= len(data):
            raise NativeParserError("truncated varint in scan protobuf")
        byte = data[index]
        index += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, index
        shift += 7
        if shift > 63:
            raise NativeParserError("varint overflow in scan protobuf")


def _iter_fields(data: bytes):
    """Yield ``(field_number, wire_type, payload)`` for one message ``data``."""

    index = 0
    length = len(data)
    while index < length:
        key, index = _read_varint(data, index)
        field_number = key >> 3
        wire_type = key & 0x07
        if wire_type == _WIRE_VARINT:
            value, index = _read_varint(data, index)
            yield field_number, wire_type, value
        elif wire_type == _WIRE_LEN:
            size, index = _read_varint(data, index)
            payload = data[index:index + size]
            index += size
            yield field_number, wire_type, payload
        elif wire_type == _WIRE_64BIT:
            yield field_number, wire_type, data[index:index + 8]
            index += 8
        elif wire_type == _WIRE_32BIT:
            yield field_number, wire_type, data[index:index + 4]
            index += 4
        else:
            raise NativeParserError(f"unsupported wire type {wire_type}")


# --- token model ---------------------------------------------------------


@dataclass(frozen=True)
class Token:
    """A lexer token, matching pglast's ``Token`` fields."""

    start: int  # byte offset, inclusive
    end: int  # byte offset, inclusive
    name: str
    kind: str

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return (
            f"Token(start={self.start}, end={self.end}, "
            f"name={self.name!r}, kind={self.kind!r})"
        )


def _scan_token_fields(payload: bytes) -> dict[str, Any]:
    """Decode one ``ScanToken`` message body into raw field values."""

    fields: dict[str, Any] = {}
    for number, _wire, value in _iter_fields(payload):
        if number == 1:
            fields["start"] = value
        elif number == 2:
            fields["end"] = value
        elif number == 4:
            # ``Token`` is an enum; the wire value is its integer.
            fields["token_number"] = value
        elif number == 5:
            fields["keyword_number"] = value
    return fields


_enum_caches: dict[str, dict[int, str]] = {}


def _enum_name_by_number(enum_name: str, number: int) -> str:
    """Map a protobuf enum integer back to its member name.

    The number->name map is built once per enum and cached; rebuilding it on
    every token was 60 us/call (the dominant scan cost in Phase 02).
    """

    cache = _enum_caches.get(enum_name)
    if cache is None:
        cache = ast_schema.raw_enum_values(enum_name)
        _enum_caches[enum_name] = cache
    return cache.get(number, f"{enum_name}_{number}")


def decode_scan_result(data: bytes, text: str | None = None) -> list[Token]:
    """Decode a ``ScanResult`` protobuf into ``Token`` objects.

    ``text`` is the original SQL string. When supplied, byte offsets are mapped
    to **character** offsets, which is what pglast exposes (verified in Phase 02
    with multibyte input). ``end`` is inclusive, so it is the character index of
    the last byte of the token.
    """

    byte_to_char = None
    if text is not None:
        from .source_locations import byte_to_char_map

        byte_to_char = byte_to_char_map(text)

    tokens: list[Token] = []
    for number, wire, value in _iter_fields(data):
        if number == 2 and wire == _WIRE_LEN:
            fields = _scan_token_fields(value)
            start_bytes = int(fields.get("start", 0))
            proto_end = int(fields.get("end", 0))
            if byte_to_char is not None:
                start = _to_char(byte_to_char, start_bytes)
                # Exclusive byte end -> inclusive character end.
                end_char = _to_char(byte_to_char, proto_end)
                end = max(start, end_char - 1) if end_char > start else start
            else:
                start = start_bytes
                end = max(start_bytes, proto_end - 1) if proto_end > start_bytes else start
            token_number = fields.get("token_number", 0)
            keyword_number = fields.get("keyword_number", 0)
            token_name = _enum_name_by_number("Token", token_number)
            keyword_kind = _enum_name_by_number("KeywordKind", keyword_number)
            # ``NO_KEYWORD`` is the proto enum value meaning "not a keyword",
            # not a credential (Bandit B105 false positive, reviewed).
            name = keyword_kind if token_name == "NO_KEYWORD" else token_name
            tokens.append(Token(start=start, end=end, name=name, kind=keyword_kind))
    return tokens


def _to_char(mapping: list[int], byte_offset: int) -> int:
    if byte_offset < 0:
        return 0
    if byte_offset >= len(mapping):
        return mapping[-1]
    return mapping[byte_offset]


__all__ = ["Token", "decode_scan_result"]
