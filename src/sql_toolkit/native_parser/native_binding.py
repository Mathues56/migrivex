"""ctypes structure definitions for the libpg_query ABI.

The structures here mirror ``pg_query.h`` field-for-field. They live in their own
module so ABI tests can import and measure them without pulling in the loader,
and so the loader's policy (discovery, version checks) stays separate from the
plain data layout.

Field order and types must match ``pg_query.h`` exactly; the ABI tests in
``tests/test_native_parser_binding.py`` assert the sizes.
"""

from __future__ import annotations

import ctypes


class PgQueryError(ctypes.Structure):
    """Mirror of ``PgQueryError``."""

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
        ("data", ctypes.c_void_p),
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


class PgQueryIsUtilityResult(ctypes.Structure):
    _fields_ = [
        ("length", ctypes.c_int),
        ("items", ctypes.POINTER(ctypes.c_bool)),
        ("error", ctypes.POINTER(PgQueryError)),
    ]


__all__ = [
    "PgQueryError",
    "PgQueryFingerprintResult",
    "PgQueryIsUtilityResult",
    "PgQueryParseResult",
    "PgQueryProtobuf",
    "PgQueryScanResult",
    "PgQuerySplitResult",
    "PgQuerySplitStmt",
]
