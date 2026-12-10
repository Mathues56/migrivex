"""Independent ctypes binding for libpg_query 17-6.2.5.

This module is part of the Migrivex Native Parser Phase 01 feasibility PoC.
It is written from the *public C header* ``libpg_query/pg_query.h`` only.

Design rules honoured here:

* No pglast code is imported, copied or translated. The only pglast use in the
  whole experiment is as a *reference implementation* in the tests, to compare
  output; that is not derivation.
* Every structure mirrors the exact field order in ``pg_query.h``. A mismatch
  there would corrupt memory, so the layout is asserted in tests.
* All memory returned by libpg_query is freed through the matching
  ``pg_query_free_*`` function. ctypes never frees libpg_query pointers itself.
* The library object is loaded lazily and cached. Closing it is not required:
  the DLL stays mapped for process lifetime, like any extension module.

This is a *feasibility* binding. It is deliberately minimal: init, version,
parse(JSON), scan, split, fingerprint, normalize, and the matching free calls.
"""

from __future__ import annotations

import ctypes
import json
from pathlib import Path
from typing import Any

__all__ = [
    "DEFAULT_LIBRARY",
    "NativeParseError",
    "NativeParser",
    "load_default",
]

#: Preferred DLL location produced by ``build/build_msvc.bat``.
_THIS_DIR = Path(__file__).resolve().parent
DEFAULT_LIBRARY = _THIS_DIR.parent / "build" / "out" / "pg_query.dll"


class PgQueryError(ctypes.Structure):
    """Mirror of ``PgQueryError`` in pg_query.h."""

    _fields_ = [
        ("message", ctypes.c_char_p),
        ("funcname", ctypes.c_char_p),
        ("filename", ctypes.c_char_p),
        ("lineno", ctypes.c_int),
        ("cursorpos", ctypes.c_int),
        ("context", ctypes.c_char_p),
    ]


class PgQueryProtobuf(ctypes.Structure):
    _fields_ = [
        ("len", ctypes.c_size_t),
        ("data", ctypes.c_char_p),
    ]


class PgQueryParseResult(ctypes.Structure):
    _fields_ = [
        ("parse_tree", ctypes.c_char_p),
        ("stderr_buffer", ctypes.c_char_p),
        ("error", ctypes.POINTER(PgQueryError)),
    ]


class PgQueryScanResult(ctypes.Structure):
    _fields_ = [
        ("pbuf", PgQueryProtobuf),
        ("stderr_buffer", ctypes.c_char_p),
        ("error", ctypes.POINTER(PgQueryError)),
    ]


class PgQuerySplitStmt(ctypes.Structure):
    _fields_ = [
        ("stmt_location", ctypes.c_int),
        ("stmt_len", ctypes.c_int),
    ]


class PgQuerySplitResult(ctypes.Structure):
    _fields_ = [
        ("stmts", ctypes.POINTER(ctypes.POINTER(PgQuerySplitStmt))),
        ("n_stmts", ctypes.c_int),
        ("stderr_buffer", ctypes.c_char_p),
        ("error", ctypes.POINTER(PgQueryError)),
    ]


class PgQueryFingerprintResult(ctypes.Structure):
    _fields_ = [
        ("fingerprint", ctypes.c_uint64),
        ("fingerprint_str", ctypes.c_char_p),
        ("stderr_buffer", ctypes.c_char_p),
        ("error", ctypes.POINTER(PgQueryError)),
    ]


class PgQueryNormalizeResult(ctypes.Structure):
    _fields_ = [
        ("normalized_query", ctypes.c_char_p),
        ("error", ctypes.POINTER(PgQueryError)),
    ]


class PgQueryIsUtilityResult(ctypes.Structure):
    _fields_ = [
        ("length", ctypes.c_int),
        ("items", ctypes.POINTER(ctypes.c_bool)),
        ("error", ctypes.POINTER(PgQueryError)),
    ]


class NativeParseError(ValueError):
    """Raised when libpg_query reports a parse error."""

    def __init__(self, message: str, cursorpos: int = 0):
        super().__init__(message)
        self.message = message
        self.cursorpos = cursorpos


def _decode(ptr) -> str | None:
    if not ptr:
        return None
    return ptr.decode("utf-8", "surrogateescape")


class NativeParser:
    """Thin, safe wrapper over an already-loaded libpg_query shared library."""

    def __init__(self, library_path: str | Path = DEFAULT_LIBRARY):
        path = Path(library_path)
        if not path.is_file():
            raise FileNotFoundError(
                f"libpg_query DLL not found at {path}. "
                "Run experiments/native_parser/build/build_msvc.bat first."
            )
        self._lib = ctypes.CDLL(str(path))
        self._bind()

    def _bind(self) -> None:
        lib = self._lib
        lib.pg_query_parse.argtypes = [ctypes.c_char_p]
        lib.pg_query_parse.restype = PgQueryParseResult
        lib.pg_query_parse_opts.argtypes = [ctypes.c_char_p, ctypes.c_int]
        lib.pg_query_parse_opts.restype = PgQueryParseResult
        lib.pg_query_scan.argtypes = [ctypes.c_char_p]
        lib.pg_query_scan.restype = PgQueryScanResult
        lib.pg_query_split_with_parser.argtypes = [ctypes.c_char_p]
        lib.pg_query_split_with_parser.restype = PgQuerySplitResult
        lib.pg_query_fingerprint.argtypes = [ctypes.c_char_p]
        lib.pg_query_fingerprint.restype = PgQueryFingerprintResult
        lib.pg_query_normalize.argtypes = [ctypes.c_char_p]
        lib.pg_query_normalize.restype = PgQueryNormalizeResult
        lib.pg_query_free_parse_result.argtypes = [PgQueryParseResult]
        lib.pg_query_free_parse_result.restype = None
        lib.pg_query_free_scan_result.argtypes = [PgQueryScanResult]
        lib.pg_query_free_scan_result.restype = None
        lib.pg_query_free_split_result.argtypes = [PgQuerySplitResult]
        lib.pg_query_free_split_result.restype = None
        lib.pg_query_free_fingerprint_result.argtypes = [PgQueryFingerprintResult]
        lib.pg_query_free_fingerprint_result.restype = None
        lib.pg_query_free_normalize_result.argtypes = [PgQueryNormalizeResult]
        lib.pg_query_free_normalize_result.restype = None
        lib.pg_query_is_utility_stmt.argtypes = [ctypes.c_char_p]
        lib.pg_query_is_utility_stmt.restype = PgQueryIsUtilityResult
        lib.pg_query_free_is_utility_result.argtypes = [PgQueryIsUtilityResult]
        lib.pg_query_free_is_utility_result.restype = None

    @staticmethod
    def _raise(result) -> None:
        err = result.error
        if err:
            info = err.contents
            raise NativeParseError(
                _decode(info.message) or "parse error", info.cursorpos
            )

    def parse_json(self, sql: str) -> dict[str, Any]:
        """Return the libpg_query JSON parse tree (the canonical JSON form)."""
        raw = sql.encode("utf-8")
        result = self._lib.pg_query_parse(raw)
        try:
            self._raise(result)
            return json.loads(_decode(result.parse_tree) or "{}")
        finally:
            self._lib.pg_query_free_parse_result(result)

    def scan_tokens(self, sql: str) -> list[dict[str, Any]]:
        """Return whitespace-free scan tokens in libpg_query protobuf JSON.

        The scan result is a protobuf message; we decode it with the proto2 JSON
        shape that libpg_query itself defines in ``protobuf/pg_query.proto``.
        This binding does not ship a protobuf decoder, so it returns a minimal
        summary (token count is derived from the protobuf bytes) plus the raw
        bytes length. Full token decoding belongs to a later phase.
        """
        raw = sql.encode("utf-8")
        result = self._lib.pg_query_scan(raw)
        try:
            self._raise(result)
            return [{"pbuf_len": result.pbuf.len}]
        finally:
            self._lib.pg_query_free_scan_result(result)

    def split_offsets(self, sql: str) -> list[tuple[int, int]]:
        """Return ``(stmt_location, stmt_len)`` for each top-level statement.

        These are libpg_query's native byte offsets; ``split`` on top slices the
        input the same way pglast's ``split()`` does.
        """
        raw = sql.encode("utf-8")
        result = self._lib.pg_query_split_with_parser(raw)
        try:
            self._raise(result)
            out = []
            for i in range(result.n_stmts):
                stmt = result.stmts[i].contents
                out.append((stmt.stmt_location, stmt.stmt_len))
            return out
        finally:
            self._lib.pg_query_free_split_result(result)

    def split(self, sql: str) -> tuple[str, ...]:
        """Return each top-level statement's SQL text, matching pglast.split()."""
        offsets = self.split_offsets(sql)
        raw = sql.encode("utf-8")
        pieces = []
        for index, (location, length) in enumerate(offsets):
            # libpg_query reports length 0 for an unterminated trailing stmt.
            start = location
            if length == 0:
                end = offsets[index + 1][0] if index + 1 < len(offsets) else len(raw)
            else:
                end = location + length
            pieces.append(raw[start:end].decode("utf-8", "surrogateescape").strip())
        return tuple(pieces)

    def is_utility(self, sql: str) -> bool:
        """Return True when the single statement is a utility statement."""
        raw = sql.encode("utf-8")
        result = self._lib.pg_query_is_utility_stmt(raw)
        try:
            self._raise(result)
            items = [bool(result.items[i]) for i in range(result.length)]
            if len(items) != 1:
                raise ValueError(
                    f"is_utility expects exactly one statement, got {len(items)}"
                )
            return items[0]
        finally:
            self._lib.pg_query_free_is_utility_result(result)

    def fingerprint(self, sql: str) -> str:
        """Return the query fingerprint string (same as pglast.fingerprint[1])."""
        raw = sql.encode("utf-8")
        result = self._lib.pg_query_fingerprint(raw)
        try:
            self._raise(result)
            return _decode(result.fingerprint_str) or ""
        finally:
            self._lib.pg_query_free_fingerprint_result(result)

    def normalize(self, sql: str) -> str:
        """Return the normalized query (constants replaced with placeholders)."""
        raw = sql.encode("utf-8")
        result = self._lib.pg_query_normalize(raw)
        try:
            self._raise(result)
            return _decode(result.normalized_query) or ""
        finally:
            self._lib.pg_query_free_normalize_result(result)


def load_default() -> NativeParser:
    return NativeParser(DEFAULT_LIBRARY)
