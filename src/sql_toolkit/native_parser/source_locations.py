"""Source location intelligence for the native parser.

libpg_query reports **byte offsets** into the UTF-8 input. Migrivex must present
character positions and line/column numbers without mis-normalising. This module
is the single place that converts between them.

Key facts verified in Phase 02 (see ``docs/native-parser/PHASE_02_REPORT.md``):

- ``location`` fields in the JSON are **byte offsets** into the UTF-8 encoding of
  the source. pglast reports the same numbers unchanged, so they are byte
  offsets there too, not character offsets.
- A UTF-8 BOM (``EF BB BF``) is *not* part of the first token's location; the
  grammar skips it. We mirror that by computing lines from the raw bytes.
- CRLF vs LF changes byte offsets but not logical line numbers; we count ``\\n``
  only, so CRLF is handled by ignoring the ``\\r``.
- ``NativeParseError.cursorpos`` is a 1-based **character** position (it counts
  characters, not bytes, in PostgreSQL's own reporting).

The helpers here take the original Python ``str`` plus a byte offset and return
the character offset and line/column. Nothing here changes a byte offset that a
caller wants to keep.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Position:
    """A resolved source position."""

    byte_offset: int
    char_offset: int
    line: int  # 1-based
    column: int  # 1-based, in characters


def _has_bom(text: str) -> bool:
    return text.startswith("﻿")


def byte_to_char_map(text: str) -> list[int]:
    """Return a list mapping UTF-8 byte offset -> character index.

    The list has ``len(text.encode('utf-8')) + 1`` entries so any in-range byte
    offset (including the end) is indexable. Multi-byte characters map every
    continuation byte to the same starting character index.
    """

    mapping = [0] * (len(text.encode("utf-8")) + 1)
    byte_index = 0
    for char_index, char in enumerate(text):
        encoded = char.encode("utf-8")
        for _ in encoded:
            mapping[byte_index] = char_index
            byte_index += 1
    mapping[byte_index] = len(text)
    return mapping


def resolve(text: str, byte_offset: int) -> Position:
    """Convert a byte offset from libpg_query into a full :class:`Position`."""

    if byte_offset < 0:
        byte_offset = 0
    total_bytes = len(text.encode("utf-8"))
    if byte_offset > total_bytes:
        byte_offset = total_bytes

    mapping = byte_to_char_map(text)
    char_offset = mapping[byte_offset]

    # Count newlines in the character slice [0, char_offset).
    prefix = text[:char_offset]
    line = prefix.count("\n") + 1
    last_newline = prefix.rfind("\n")
    if last_newline == -1:
        column = char_offset + 1
    else:
        column = char_offset - last_newline

    return Position(
        byte_offset=byte_offset,
        char_offset=char_offset,
        line=line,
        column=column,
    )


def line_column(text: str, char_offset: int) -> tuple[int, int]:
    """Return 1-based ``(line, column)`` for a character offset."""

    if char_offset < 0:
        char_offset = 0
    if char_offset > len(text):
        char_offset = len(text)
    prefix = text[:char_offset]
    line = prefix.count("\n") + 1
    last_newline = prefix.rfind("\n")
    column = char_offset + 1 if last_newline == -1 else char_offset - last_newline
    return line, column


__all__ = [
    "Position",
    "byte_to_char_map",
    "line_column",
    "resolve",
]
