"""The ``pglast`` backend: the current production parser.

This is a thin adapter. It re-exports the *original* ``pglast.ast`` namespace
and ``pglast.parser.ParseError`` unchanged so class identity is preserved:

    backend.ast.String is pglast.ast.String
    backend.parse_error is pglast.parser.ParseError

No wrappers, no JSON conversion, no error normalization.
"""

from __future__ import annotations

from pglast import ast as _pglast_ast
from pglast import parser as _pglast_parser

from .capabilities import BackendCapabilities


class PglastBackend:
    """Backend backed by the installed ``pglast`` package."""

    name = "pglast"

    #: The grammar pglast embeds (e.g. ``(17, 7)``).
    pg_version = tuple(_pglast_parser.get_postgresql_version())

    #: The original pglast AST namespace (identity preserved).
    ast = _pglast_ast

    #: The original pglast parse-error class (identity preserved).
    parse_error = _pglast_parser.ParseError

    capabilities = BackendCapabilities(
        scan=True,
        fingerprint=True,
        split=True,
        location_source="lexer_token",
    )

    def parse(self, source: str) -> tuple:
        """Return ``parse_sql(source)`` unchanged: a tuple of ``RawStmt``."""
        return _pglast_parser.parse_sql(source)

    def scan(self, source: str) -> tuple:
        """Return the lexer tokens (``.name``/``.start``) unchanged."""
        return tuple(_pglast_parser.scan(source))


#: The single shared instance for this backend.
BACKEND = PglastBackend()
