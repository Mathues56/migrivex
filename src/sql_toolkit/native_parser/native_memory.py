"""Memory ownership documentation and helpers.

Ownership model of libpg_query (from ``pg_query.h``):

- Every ``pg_query_*`` function returns a struct whose pointers the caller owns.
- The matching ``pg_query_free_*_result`` function frees every pointer in that
  struct. There is no reference counting and no shared ownership.
- A caller must call the matching free exactly once per non-error *and* error
  result (the error struct is also owned by the result).

This module exists so the rule is stated in one place and can be asserted. The
actual ``try/finally`` freeing lives in ``native_loader.py`` next to the calls
(keeping the lifetime obvious at the call site beats a wrapper that hides it).

We never let a libpg_query pointer escape into Python: parse and scan copy the
bytes out and free the struct before returning.
"""

from __future__ import annotations

from contextlib import contextmanager


@contextmanager
def owned_result(result, free):
    """Ensure ``free(result)`` runs exactly once, whatever the body raises.

    Usage::

        with owned_result(handle.pg_query_parse(data), handle.pg_query_free_parse_result) as r:
            ...

    This is a convenience for callers outside the loader; the loader uses the
    same pattern inline.
    """

    try:
        yield result
    finally:
        free(result)


__all__ = ["owned_result"]
