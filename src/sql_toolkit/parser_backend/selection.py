"""Immutable, once-per-process backend selection.

The backend and its AST namespace are chosen at first use and never change
afterwards, so ``isinstance`` results stay consistent for the whole run. There
is no mutable global registry and no runtime switching.

Selection rules:
- default: ``pglast``;
- ``MIGRIVEX_PARSER_BACKEND=pglast`` -> pglast;
- ``MIGRIVEX_PARSER_BACKEND=libpg_query`` -> explicit error (not implemented);
- any other value -> explicit error.

An unavailable backend is never silently downgraded to pglast.
"""

from __future__ import annotations

import os
import threading

from .pglast_backend import BACKEND as _PGLAST
from .pglast_backend import PglastBackend

DEFAULT_BACKEND = "pglast"
ENV_VAR = "MIGRIVEX_PARSER_BACKEND"

_AVAILABLE = {"pglast": _PGLAST}

_lock = threading.Lock()
_selected = None


class BackendNotAvailable(RuntimeError):
    """Raised when a requested backend is not implemented in this build."""


def _resolve() -> PglastBackend:
    requested = (os.environ.get(ENV_VAR) or DEFAULT_BACKEND).strip().lower()
    backend = _AVAILABLE.get(requested)
    if backend is None:
        raise BackendNotAvailable(
            f"parser backend {requested!r} is not available; "
            f"available: {sorted(_AVAILABLE)}"
        )
    return backend


def get_backend():
    """Return the process-wide parser backend, selecting it exactly once."""

    global _selected  # noqa: PLW0603 - deliberate once-only, thread-guarded latch
    if _selected is not None:
        return _selected
    with _lock:
        if _selected is None:
            _selected = _resolve()
        return _selected


#: AST namespace of the selected backend, resolved at import time so that
#: ``from sql_toolkit.parser_backend import ast`` is stable. Because the only
#: selectable backend today is pglast, this is the pglast namespace.
ast = get_backend().ast

#: The selected backend's native parse-error class (``pglast.parser.ParseError``).
ParseError = get_backend().parse_error
