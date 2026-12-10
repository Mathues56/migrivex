"""Capability reporting for the native parser.

The six engines must be able to ask "what does this backend support?" and get an
honest answer rather than discovering a gap at runtime. This module is the single
place that records support levels. It is deliberately conservative: anything not
implemented and tested is reported as unsupported.

Levels
------
``EXPERIMENTAL``  — works in tests but not approved for production use.
``SUPPORTED``     — implemented and covered by tests.
``UNSUPPORTED``   — not implemented; callers must not depend on it.

No capability here means pglast can be dropped yet; the six engines still import
pglast. See ``docs/native-parser/ROADMAP.md``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

EXPERIMENTAL = "experimental"
SUPPORTED = "supported"
UNSUPPORTED = "unsupported"

#: The capabilities exercised in Phase 02, with their real status.
_DEFAULT_CAPABILITIES = {
    "parse_sql": EXPERIMENTAL,
    "parse_sql_json": EXPERIMENTAL,
    "typed_ast": EXPERIMENTAL,
    "scan": EXPERIMENTAL,
    "split": EXPERIMENTAL,
    "fingerprint": EXPERIMENTAL,
    "is_utility_stmt": EXPERIMENTAL,
    "deparse": UNSUPPORTED,
    "comments": UNSUPPORTED,
    "plpgsql": UNSUPPORTED,
    "visitor": UNSUPPORTED,
}


@dataclass(frozen=True)
class Capabilities:
    """An immutable snapshot of what the backend can do.

    ``PRODUCTION_SAFE`` is the invariant the release gate should assert before
    the engines are ever allowed to rely on this package: it is ``False`` while
    any required capability is still ``EXPERIMENTAL``.
    """

    features: dict[str, str] = field(
        default_factory=lambda: dict(_DEFAULT_CAPABILITIES)
    )

    def level(self, feature: str) -> str:
        return self.features.get(feature, UNSUPPORTED)

    def supports(self, feature: str) -> bool:
        return self.level(feature) in (SUPPORTED, EXPERIMENTAL)

    def is_supported(self, feature: str) -> bool:
        return self.level(feature) == SUPPORTED

    @property
    def production_safe(self) -> bool:
        return all(level == SUPPORTED for level in self.features.values())

    def as_dict(self) -> dict[str, str]:
        return dict(self.features)


PRODUCTION_SAFE = Capabilities()

__all__ = [
    "EXPERIMENTAL",
    "PRODUCTION_SAFE",
    "SUPPORTED",
    "UNSUPPORTED",
    "Capabilities",
]
