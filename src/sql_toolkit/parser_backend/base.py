"""The :class:`ParserBackend` contract.

A backend provides SQL parsing and, when supported, lexical scanning. It must
return the *original* AST objects of its implementation (never JSON or generic
mappings) so that ``isinstance(node, backend.ast.X)`` is exact.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class ParserBackend(Protocol):
    """Structural contract every parser backend implements."""

    #: Stable backend identifier, e.g. ``"pglast"``.
    name: str

    #: PostgreSQL grammar version embedded by the backend, e.g. ``(17, 7)``.
    pg_version: tuple[int, int]

    #: Namespace of AST classes (the backend's own classes, unwrapped).
    ast: Any

    #: The backend's native parse-error exception class.
    parse_error: type[BaseException]

    #: Declared functional capabilities.
    capabilities: Any

    def parse(self, source: str) -> tuple:
        """Parse SQL and return one statement node per statement, in order."""
        ...

    def scan(self, source: str) -> tuple:
        """Lex ``source`` into tokens; only when ``capabilities.scan`` is true."""
        ...
