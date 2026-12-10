"""Functional capabilities a backend declares.

These describe *available parser features*, not safety guarantees. Memory
safety, crash isolation and production readiness are properties of an
implementation, tracked separately (e.g. the native parser's contract flags);
they are deliberately not modelled as functional capabilities here.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BackendCapabilities:
    """Which optional operations a backend supports.

    ``location_source`` names how statement positions are derived from the
    lexer when available: ``"lexer_token"`` means real tokens are scanned;
    ``None`` means only the parser's own ``stmt_location`` is used.
    """

    scan: bool
    fingerprint: bool
    split: bool
    location_source: str | None = None
