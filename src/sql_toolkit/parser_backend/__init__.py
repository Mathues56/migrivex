"""Internal parser backend boundary.

Engines consume SQL through this package instead of importing ``pglast``
directly. The active backend is selected **once per process** and exposes a
consistent AST namespace, so ``isinstance(node, ast.X)`` keeps working against
the exact classes the parser produced.

Only the ``pglast`` backend exists today. The ``libpg_query`` backend (and its
selection) belongs to a later phase and is not wired here.
"""

from __future__ import annotations

from .base import ParserBackend
from .capabilities import BackendCapabilities
from .selection import (
    BackendNotAvailable,
    ParseError,
    ast,
    get_backend,
)

__all__ = [
    "BackendCapabilities",
    "BackendNotAvailable",
    "ParseError",
    "ParserBackend",
    "ast",
    "get_backend",
]
