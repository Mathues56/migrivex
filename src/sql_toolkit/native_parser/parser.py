"""Public parser API for the independent native backend.

This module wires the loader, builder and source-location layer into the small
surface Migrivex needs. It never executes SQL and never opens a database.

Functions mirror pglast's names where the engines use them:

- :meth:`NativeParser.parse_sql` -> tuple of ``RawStmt`` (like ``pglast``).
- :meth:`NativeParser.parse_sql_json` -> the raw JSON text (like
  ``pglast.parser.parse_sql_json``).

``scan``, ``split``, ``fingerprint`` and ``is_utility_stmt`` are exposed through
their own modules; this module focuses on parsing and tree building.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import ast_builder, ast_schema, scanner
from .limits import DEFAULT_LIMITS, Limits
from .native_errors import (
    NativeInputError,
    NativeInputLimitError,
    NativeOutputLimitError,
    NativeParseError,
)
from .native_loader import (
    LibraryInfo,
    NativeErrorInfo,
    NativeLibrary,
    discover_library,
)


def _decode_error(error: NativeErrorInfo) -> NativeParseError:
    """Build a :class:`NativeParseError` from a safe error snapshot."""

    return NativeParseError(
        error.message,
        error.cursorpos,
        lineno=error.lineno,
        funcname=error.funcname,
        filename=error.filename,
        context=error.context,
    )


def _encode_sql(sql: str) -> bytes:
    """Encode SQL to UTF-8, translating bad Unicode into a typed error.

    Lone surrogates (``"\\ud800"``) cannot be encoded; Phase 03 audit found this
    leaked a raw ``UnicodeEncodeError`` outside the NativeParserError hierarchy.
    """

    try:
        return sql.encode("utf-8")
    except UnicodeEncodeError as error:
        raise NativeInputError(
            "input is not encodable as UTF-8 (invalid Unicode)", original=error
        ) from error


class NativeParser:
    """A configured handle to a libpg_query library.

    Construction is cheap and does not load the library. Loading happens on first
    use (lazy), so a missing library is reported at parse time with a clear
    message unless :meth:`load` is called eagerly.
    """

    def __init__(
        self,
        library_path: str | Path | None = None,
        *,
        limits: Limits = DEFAULT_LIMITS,
    ):
        self._limits = limits
        self._path = discover_library(library_path)
        self._library = NativeLibrary(self._path)

    # -- lifecycle -------------------------------------------------------
    def load(self) -> LibraryInfo:
        return self._library.load()

    @property
    def info(self) -> LibraryInfo:
        return self._library.info

    @property
    def limits(self) -> Limits:
        return self._limits

    # -- parsing ---------------------------------------------------------
    def parse_sql_json(self, sql: str) -> str:
        """Return libpg_query's JSON parse text for ``sql``.

        Raises :class:`NativeParseError` on invalid SQL and
        :class:`NativeInputLimitError` when the input is too large.
        """

        data = _encode_sql(sql)
        if len(data) > self._limits.max_input_bytes:
            raise NativeInputLimitError(
                f"input is {len(data)} bytes, limit is "
                f"{self._limits.max_input_bytes}"
            )

        text, error = self._library.parse_raw(data)
        if error is not None:
            raise _decode_error(error)
        if text is None:
            raise NativeOutputLimitError("native parse returned no output")

        # Enforce output limit on the copied text (post-hoc; see limits.py).
        if len(text.encode("utf-8")) > self._limits.max_output_bytes:
            raise NativeOutputLimitError(
                "native output exceeded max_output_bytes "
                f"({self._limits.max_output_bytes})"
            )
        return text

    def parse_sql_json_document(self, sql: str) -> dict[str, Any]:
        return json.loads(self.parse_sql_json(sql))

    def parse_sql(self, sql: str) -> tuple:
        """Return a tuple of typed ``RawStmt`` nodes (like ``pglast.parse_sql``)."""

        document = self.parse_sql_json_document(sql)
        return ast_builder.build(
            document,
            max_depth=self._limits.max_depth,
            max_nodes=self._limits.max_nodes,
            source=sql,
        )

    def scan(self, sql: str):
        """Return lexer tokens (like ``pglast.parser.scan``).

        ``start``/``end`` are byte offsets into the UTF-8 input, ``end``
        inclusive. This is the tokenisation ``source_location`` relies on.
        """

        data = _encode_sql(sql)
        if len(data) > self._limits.max_input_bytes:
            raise NativeInputLimitError(
                f"input is {len(data)} bytes, limit is "
                f"{self._limits.max_input_bytes}"
            )
        payload, error = self._library.scan_raw(data, self._limits.max_scan_bytes)
        if error is not None:
            raise _decode_error(error)
        return scanner.decode_scan_result(payload or b"", sql)

    def split(self, sql: str) -> tuple[str, ...]:
        """Return each top-level statement's text (like ``pglast.parser.split``)."""

        data = _encode_sql(sql)
        if len(data) > self._limits.max_input_bytes:
            raise NativeInputLimitError(
                f"input is {len(data)} bytes, limit is "
                f"{self._limits.max_input_bytes}"
            )
        spans, error = self._library.split_raw(data)
        if error is not None:
            raise _decode_error(error)
        pieces = []
        for index, (location, length) in enumerate(spans):
            # Byte offsets; slice the original UTF-8 and re-decode.
            start = location
            if length == 0:
                end = spans[index + 1][0] if index + 1 < len(spans) else len(data)
            else:
                end = location + length
            pieces.append(
                data[start:end].decode("utf-8", "surrogateescape").strip()
            )
        return tuple(pieces)

    def fingerprint(self, sql: str) -> str:
        """Return the query fingerprint (like ``pglast.parser.fingerprint``)."""

        data = _encode_sql(sql)
        if len(data) > self._limits.max_input_bytes:
            raise NativeInputLimitError(
                f"input is {len(data)} bytes, limit is "
                f"{self._limits.max_input_bytes}"
            )
        text, error = self._library.fingerprint_raw(data)
        if error is not None:
            raise _decode_error(error)
        return text or ""

    def is_utility_stmt(self, sql: str) -> bool:
        """Return True when the single statement is a utility statement."""

        data = _encode_sql(sql)
        if len(data) > self._limits.max_input_bytes:
            raise NativeInputLimitError(
                f"input is {len(data)} bytes, limit is "
                f"{self._limits.max_input_bytes}"
            )
        items, error = self._library.is_utility_raw(data)
        if error is not None:
            raise _decode_error(error)
        if len(items) != 1:
            raise ValueError(
                f"is_utility_stmt expects exactly one statement, got {len(items)}"
            )
        return items[0]


def open_parser(
    library_path: str | Path | None = None,
    *,
    limits: Limits = DEFAULT_LIMITS,
) -> NativeParser:
    """Return a parser, validating the schema can be loaded (not the library)."""

    ast_schema.load()
    return NativeParser(library_path, limits=limits)


__all__ = ["NativeParser", "open_parser"]
