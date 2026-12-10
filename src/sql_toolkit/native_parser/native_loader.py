"""Native library discovery and loading.

Security posture
----------------
- The library path is **explicit**. We never scan the current directory or
  ``PATH`` for a candidate DLL/SO. A caller (or configuration) must name the
  build. This prevents a planted library in a working directory from being
  loaded.
- No automatic downloads. If the library is missing, we raise
  :class:`NativeLibraryNotFound` with instructions.
- The MSVC PoC build from Phase 01 is explicitly **not** treated as a
  distribution artifact; it may be loaded for local testing only when passed
  explicitly.

The loader is lazy: constructing :class:`NativeParser` does not call the C
library. The first parse triggers :meth:`NativeLibrary.load`.
"""

from __future__ import annotations

import ctypes
import json
import platform
import struct
from dataclasses import dataclass
from pathlib import Path

from . import native_binding
from .native_errors import (
    NativeABIError,
    NativeLibraryError,
    NativeLibraryNotFound,
    NativeOutputLimitError,
    NativeVersionMismatch,
)

#: Environment variable an operator may set to point at a build.
ENV_VAR = "MIGRIVEX_PG_QUERY_LIBRARY"

#: libpg_query version this package's schema was generated from.
SUPPORTED_LIBPG_QUERY_VERSION = "17-6.2.5"

#: PostgreSQL grammar version embedded by that libpg_query release.
SUPPORTED_PG_VERSION = (17, 7)
SUPPORTED_PG_VERSION_NUM = 170007

#: Expected pointer size per architecture, used for ABI sanity.
_ARCH_POINTER_SIZE = {
    "64bit": 8,
    "32bit": 4,
}


@dataclass(frozen=True)
class NativeErrorInfo:
    """A *copy* of ``PgQueryError`` fields, safe to hold after the result frees.

    Phase 03 defect fix: the raw methods previously returned ``error.contents``,
    a lazy ctypes view into memory that ``pg_query_free_*_result`` then freed.
    Reading ``.message`` afterwards was a use-after-free (reproduced as a
    segfault under allocator churn). We now snapshot every field into plain
    Python values *before* freeing.
    """

    message: str
    funcname: str | None
    filename: str | None
    lineno: int
    cursorpos: int
    context: str | None


def _text(value) -> str | None:
    if not value:
        return None
    return value.decode("utf-8", "replace")


def _snapshot_error(error_ptr) -> NativeErrorInfo:
    """Copy a ``PgQueryError`` into Python *while it is still valid*."""

    info = error_ptr.contents
    return NativeErrorInfo(
        message=_text(info.message) or "parse error",
        funcname=_text(info.funcname),
        filename=_text(info.filename),
        lineno=int(info.lineno or 0),
        cursorpos=int(info.cursorpos or 0),
        context=_text(info.context),
    )


@dataclass(frozen=True)
class LibraryInfo:
    """What we learned about the loaded library."""

    path: Path
    architecture: str
    pointer_size: int
    pg_version: tuple[int, int]
    pg_version_num: int
    libpg_query_version: str


def _pointer_size() -> int:
    return struct.calcsize("P")


def _expected_pointer_size() -> int:
    return _ARCH_POINTER_SIZE.get(platform.architecture()[0], _pointer_size())


def discover_library(explicit_path: str | Path | None = None) -> Path:
    """Resolve the library path from an explicit value only.

    Order: ``explicit_path`` argument, then :data:`ENV_VAR`. There is no
    directory search. When nothing is supplied, raise with guidance.
    """

    import os

    candidate = explicit_path
    if candidate is None:
        candidate = os.environ.get(ENV_VAR)
    if candidate is None:
        raise NativeLibraryNotFound(
            "No libpg_query library configured. Pass an explicit path or set "
            f"{ENV_VAR} to a libpg_query build for this platform. The MSVC "
            "proof-of-concept build from Phase 01 is not a distribution "
            "artifact and is not searched for automatically."
        )

    path = Path(candidate).expanduser()
    if not path.is_absolute():
        path = path.resolve()
    if not path.is_file():
        raise NativeLibraryNotFound(f"libpg_query library not found at {path}")
    return path


# The ctypes mirrors live in ``native_binding`` (kept importable for ABI tests).
_PgQueryError = native_binding.PgQueryError
_PgQueryParseResult = native_binding.PgQueryParseResult
_PgQueryProtobuf = native_binding.PgQueryProtobuf
_PgQueryScanResult = native_binding.PgQueryScanResult
_PgQuerySplitStmt = native_binding.PgQuerySplitStmt
_PgQuerySplitResult = native_binding.PgQuerySplitResult
_PgQueryFingerprintResult = native_binding.PgQueryFingerprintResult
_PgQueryIsUtilityResult = native_binding.PgQueryIsUtilityResult

# Expose the ctypes mirror types for ABI tests without widening the public API.
PgQueryError = _PgQueryError
PgQueryParseResult = _PgQueryParseResult


class NativeLibrary:
    """A loaded libpg_query shared library with validated, explicit signatures."""

    def __init__(self, path: str | Path):
        self._path = Path(path)
        self._handle: ctypes.CDLL | None = None
        self._info: LibraryInfo | None = None

    # -- loading ---------------------------------------------------------
    def load(self) -> LibraryInfo:
        """Load the library once and validate architecture/version. Idempotent."""

        if self._handle is not None and self._info is not None:
            return self._info

        expected_bits = _expected_pointer_size()
        if _pointer_size() != expected_bits:
            raise NativeABIError(
                f"Python pointer size {_pointer_size()} != expected {expected_bits}"
            )

        try:
            handle = ctypes.CDLL(str(self._path))
        except OSError as error:
            raise NativeLibraryError(
                f"could not load libpg_query at {self._path}: {error}"
            ) from error

        self._bind_signatures(handle)
        version_num = self._validate_version(handle)

        self._handle = handle
        self._info = LibraryInfo(
            path=self._path,
            architecture=platform.architecture()[0],
            pointer_size=_pointer_size(),
            pg_version=SUPPORTED_PG_VERSION,
            pg_version_num=version_num,
            libpg_query_version=SUPPORTED_LIBPG_QUERY_VERSION,
        )
        return self._info

    @staticmethod
    def _bind_signatures(handle: ctypes.CDLL) -> None:
        """Declare explicit argument/return types for every function we call."""

        try:
            handle.pg_query_parse.argtypes = [ctypes.c_char_p]
            handle.pg_query_parse.restype = _PgQueryParseResult
            handle.pg_query_free_parse_result.argtypes = [_PgQueryParseResult]
            handle.pg_query_free_parse_result.restype = None
            handle.pg_query_scan.argtypes = [ctypes.c_char_p]
            handle.pg_query_scan.restype = _PgQueryScanResult
            handle.pg_query_free_scan_result.argtypes = [_PgQueryScanResult]
            handle.pg_query_free_scan_result.restype = None
            handle.pg_query_split_with_parser.argtypes = [ctypes.c_char_p]
            handle.pg_query_split_with_parser.restype = _PgQuerySplitResult
            handle.pg_query_free_split_result.argtypes = [_PgQuerySplitResult]
            handle.pg_query_free_split_result.restype = None
            handle.pg_query_fingerprint.argtypes = [ctypes.c_char_p]
            handle.pg_query_fingerprint.restype = _PgQueryFingerprintResult
            handle.pg_query_free_fingerprint_result.argtypes = [
                _PgQueryFingerprintResult
            ]
            handle.pg_query_free_fingerprint_result.restype = None
            handle.pg_query_is_utility_stmt.argtypes = [ctypes.c_char_p]
            handle.pg_query_is_utility_stmt.restype = _PgQueryIsUtilityResult
            handle.pg_query_free_is_utility_result.argtypes = [
                _PgQueryIsUtilityResult
            ]
            handle.pg_query_free_is_utility_result.restype = None
        except AttributeError as error:
            raise NativeABIError(
                f"library is missing required symbol: {error}"
            ) from error

    @staticmethod
    def _validate_version(handle: ctypes.CDLL) -> int:
        """Parse an empty statement and check the reported grammar version.

        libpg_query exposes the PostgreSQL version number in the parse JSON
        (``version`` field). We use that rather than trusting a filename.
        """

        result = handle.pg_query_parse(b"")
        try:
            if result.error:
                info = result.error.contents
                message = (info.message or b"").decode("utf-8", "replace")
                raise NativeLibraryError(f"libpg_query rejected empty input: {message}")
            tree = json.loads((result.parse_tree or b"{}").decode("utf-8"))
        finally:
            handle.pg_query_free_parse_result(result)

        version_num = int(tree.get("version", -1))
        if version_num != SUPPORTED_PG_VERSION_NUM:
            raise NativeVersionMismatch(
                "libpg_query grammar version "
                f"{version_num} != expected {SUPPORTED_PG_VERSION_NUM} "
                f"(PostgreSQL {SUPPORTED_PG_VERSION[0]}.{SUPPORTED_PG_VERSION[1]}). "
                "Regenerate ast_schema.json for this build before using it."
            )
        return version_num

    # -- accessors -------------------------------------------------------
    @property
    def info(self) -> LibraryInfo:
        if self._info is None:
            self.load()
        if self._info is None:
            raise NativeLibraryError("library failed to load")
        return self._info

    @property
    def handle(self) -> ctypes.CDLL:
        if self._handle is None:
            self.load()
        if self._handle is None:
            raise NativeLibraryError("library failed to load")
        return self._handle

    def parse_raw(self, data: bytes) -> tuple[str | None, NativeErrorInfo | None]:
        """Call ``pg_query_parse`` and return ``(json_text, error_snapshot)``.

        The error is copied into a :class:`NativeErrorInfo` **before** the result
        struct is freed, so the returned value is safe to hold indefinitely.
        """

        handle = self.handle
        result = handle.pg_query_parse(data)
        try:
            error = result.error
            if error:
                return None, _snapshot_error(error)
            text = (result.parse_tree or b"").decode("utf-8", "surrogatepass")
            return text, None
        finally:
            handle.pg_query_free_parse_result(result)

    def scan_raw(
        self, data: bytes, max_bytes: int | None = None
    ) -> tuple[bytes | None, NativeErrorInfo | None]:
        """Call ``pg_query_scan``; return ``(protobuf_bytes, error_snapshot)``.

        ``result.pbuf.len`` is an untrusted ``size_t`` from C. When ``max_bytes``
        is set and the reported length exceeds it, raise
        :class:`NativeOutputLimitError` instead of copying an oversized buffer.
        """

        handle = self.handle
        result = handle.pg_query_scan(data)
        try:
            error = result.error
            if error:
                return None, _snapshot_error(error)
            length = int(result.pbuf.len)
            if length < 0:
                length = 0
            if max_bytes is not None and length > max_bytes:
                raise NativeOutputLimitError(
                    f"scan output is {length} bytes, limit is {max_bytes}"
                )
            payload = b""
            if length and result.pbuf.data:
                payload = ctypes.string_at(result.pbuf.data, length)
            return payload, None
        finally:
            handle.pg_query_free_scan_result(result)

    def split_raw(
        self, data: bytes
    ) -> tuple[list[tuple[int, int]] | None, NativeErrorInfo | None]:
        """Call ``pg_query_split_with_parser``; return ``[(location, len)]``."""

        handle = self.handle
        result = handle.pg_query_split_with_parser(data)
        try:
            error = result.error
            if error:
                return None, _snapshot_error(error)
            spans = []
            for index in range(result.n_stmts):
                stmt = result.stmts[index].contents
                spans.append((stmt.stmt_location, stmt.stmt_len))
            return spans, None
        finally:
            handle.pg_query_free_split_result(result)

    def fingerprint_raw(
        self, data: bytes
    ) -> tuple[str | None, NativeErrorInfo | None]:
        """Call ``pg_query_fingerprint``; return the fingerprint string."""

        handle = self.handle
        result = handle.pg_query_fingerprint(data)
        try:
            error = result.error
            if error:
                return None, _snapshot_error(error)
            text = (result.fingerprint_str or b"").decode("ascii", "replace")
            return text, None
        finally:
            handle.pg_query_free_fingerprint_result(result)

    def is_utility_raw(
        self, data: bytes
    ) -> tuple[list[bool] | None, NativeErrorInfo | None]:
        """Call ``pg_query_is_utility_stmt``; return one bool per statement."""

        handle = self.handle
        result = handle.pg_query_is_utility_stmt(data)
        try:
            error = result.error
            if error:
                return None, _snapshot_error(error)
            return [bool(result.items[i]) for i in range(result.length)], None
        finally:
            handle.pg_query_free_is_utility_result(result)


__all__ = [
    "ENV_VAR",
    "SUPPORTED_LIBPG_QUERY_VERSION",
    "SUPPORTED_PG_VERSION",
    "SUPPORTED_PG_VERSION_NUM",
    "LibraryInfo",
    "NativeErrorInfo",
    "NativeLibrary",
    "PgQueryError",
    "PgQueryParseResult",
    "discover_library",
]
