"""Native error hierarchy for the independent parser.

Every failure the native layer can raise derives from :class:`NativeParserError`,
so callers can catch one base type. The classes mirror pglast's *usage* (a
``ParseError`` with a cursor position) without importing pglast.
"""

from __future__ import annotations


class NativeParserError(Exception):
    """Base class for every error raised by the native parser package."""


class NativeLibraryNotFound(NativeParserError):
    """The libpg_query shared library could not be located.

    Loading is explicit: we never search the current directory or ``PATH`` for
    an arbitrary DLL. The caller must point at a specific build.
    """


class NativeLibraryError(NativeParserError):
    """The library was found but could not be loaded or is not usable."""


class NativeVersionMismatch(NativeLibraryError):
    """The loaded library reports a different libpg_query version than expected."""


class NativeABIError(NativeLibraryError):
    """The library's ABI does not match the structures declared in this package."""


class NativeParseError(NativeParserError):
    """A SQL statement failed to parse.

    Attributes
    ----------
    message:
        The PostgreSQL error message (for example
        ``syntax error at or near "FROM"``).
    cursorpos:
        **1-based** character offset of the error in the input, or 0 when the
        server did not report one. Note pglast reports a 0-based index in its
        message text; the relationship is ``cursorpos == pglast_index + 1``
        (verified in Phase 01/02).
    lineno, funcname, filename, context:
        Optional diagnostics copied verbatim from ``PgQueryError``.
    """

    def __init__(
        self,
        message: str,
        cursorpos: int = 0,
        *,
        lineno: int = 0,
        funcname: str | None = None,
        filename: str | None = None,
        context: str | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.cursorpos = cursorpos
        self.lineno = lineno
        self.funcname = funcname
        self.filename = filename
        self.context = context


class NativeInputLimitError(NativeParserError):
    """The input exceeded a configured byte limit before the C call."""


class NativeInputError(NativeParserError):
    """The input could not be encoded as UTF-8 before the C call.

    A Python ``str`` can hold lone surrogates (for example ``"\\ud800"``), which
    cannot be encoded to UTF-8. Phase 03 audit found this surfaced as a raw
    ``UnicodeEncodeError`` that escaped the documented :class:`NativeParserError`
    hierarchy; we now translate it so callers catching the base type still work.
    """

    def __init__(self, message: str, *, original: Exception | None = None):
        super().__init__(message)
        self.original = original


class NativeOutputLimitError(NativeParserError):
    """The native output exceeded a configured byte limit.

    This is a *post-hoc* check: it bounds what we copy into Python, not the
    memory the C library used while producing it. See ``limits.py``.
    """


class NativeDepthLimitError(NativeParserError):
    """The produced AST exceeded the configured nesting depth."""


class NativeNodeLimitError(NativeParserError):
    """The produced AST exceeded the configured node count."""
