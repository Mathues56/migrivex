"""Declarative contract of the native parser, checked by tests.

This module states, in code, the promises the six engines may rely on when the
native parser is eventually integrated. Tests assert each promise; the release
gate can import :data:`CONTRACT` and refuse to proceed if a promise is marked
``False``.

It is deliberately explicit rather than implied by implementation detail.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Contract:
    """What the parser guarantees today.

    Every field is a claim that a test must back up. ``False`` means "not yet
    guaranteed"; the engines must not depend on it.
    """

    #: ``parse_sql`` returns a tuple of ``RawStmt`` with one entry per statement.
    parse_returns_tuple_of_rawstmt: bool = True

    #: ``parse_sql_json`` output is byte-identical to pglast for the corpus.
    json_byte_identical: bool = True

    #: Node attribute names follow the proto ``json_name`` (keyword -> ``name_``).
    attributes_follow_json_name: bool = True

    #: ``oneof`` groups collapse onto the selected field (no wrapper class).
    oneof_collapses: bool = True

    #: Repeated fields are tuples when present, ``None`` when absent.
    repeated_is_tuple_or_none: bool = True

    #: Absent scalar defaults: bool False, int 0, enum zero member, char '\\x00',
    #: uint raises AttributeError, string/message/repeated None.
    absent_defaults_match_pglast: bool = True

    #: Enum fields are ``IntEnum`` members; ``.name`` matches pglast.
    enums_are_intenum_by_name: bool = True

    #: Enum *integer values* match pglast. This is **False**: pglast's auto()
    #: numbering differs for some enums. No engine reads enum integers.
    enum_integer_values_match_pglast: bool = False

    #: ``scan`` returns character-offset tokens matching pglast.
    scan_matches_pglast: bool = True

    #: Parse errors raise ``NativeParseError`` with a 1-based cursor position.
    errors_raise_with_cursorpos: bool = True

    #: Memory safety is formally proven. **False**: Phase 03 added isolation,
    #: a fixed use-after-free, and repeated-operation tests, but there is no
    #: formal proof or sanitizer verdict on this platform.
    memory_safe_proven: bool = False

    #: Native crashes are isolated from the caller. **True**: the supervised
    #: worker subprocess contains a native crash; the supervisor restarts it.
    crash_isolated: bool = True

    #: A documented use-after-free in Phase 02's error path is fixed and covered
    #: by a regression test (allocator-churn reproduction).
    use_after_free_fixed: bool = True

    #: Safe for concurrent use from multiple threads under load. Evidence
    #: gathered on this build (0 mismatches, 0 errors), but not a guarantee.
    concurrent_safe_proven: bool = False

    #: Approved for production use by the six engines. **False** in Phase 02.
    production_ready: bool = False


CONTRACT = Contract()

#: Claims the engines would *need* to be true before switching to this backend.
REQUIRED_FOR_PRODUCTION = (
    "parse_returns_tuple_of_rawstmt",
    "json_byte_identical",
    "attributes_follow_json_name",
    "oneof_collapses",
    "repeated_is_tuple_or_none",
    "absent_defaults_match_pglast",
    "enums_are_intenum_by_name",
    "scan_matches_pglast",
    "errors_raise_with_cursorpos",
    "use_after_free_fixed",
    "crash_isolated",
    "memory_safe_proven",
    "concurrent_safe_proven",
)


def unmet_requirements() -> tuple[str, ...]:
    """Return the production requirements that are not yet guaranteed."""

    return tuple(
        name for name in REQUIRED_FOR_PRODUCTION if not getattr(CONTRACT, name)
    )


__all__ = ["CONTRACT", "REQUIRED_FOR_PRODUCTION", "Contract", "unmet_requirements"]
