"""PostgreSQL table-level lock conflict matrix.

Source: PostgreSQL documentation, "Explicit Locking" — *Table-Level Locks*
conflict table. The eight modes are ordered from weakest to strongest:

    ACCESS SHARE < ROW SHARE < ROW EXCLUSIVE < SHARE UPDATE EXCLUSIVE
        < SHARE < SHARE ROW EXCLUSIVE < EXCLUSIVE < ACCESS EXCLUSIVE

Two locks conflict when they are held by *different* transactions. A mode is
never in conflict with itself only for ``ACCESS_SHARE``; every other mode
conflicts with its own kind. Row-level and advisory locks are NOT table
modes and must not be tested against this matrix.
"""

from types import MappingProxyType

from .lock_model import LockConflict, LockMode, LockScope, LockV2Error

#: Documents order; index in this tuple is the mode's "strength rank".
ORDERED_MODES = (
    LockMode.ACCESS_SHARE,
    LockMode.ROW_SHARE,
    LockMode.ROW_EXCLUSIVE,
    LockMode.SHARE_UPDATE_EXCLUSIVE,
    LockMode.SHARE,
    LockMode.SHARE_ROW_EXCLUSIVE,
    LockMode.EXCLUSIVE,
    LockMode.ACCESS_EXCLUSIVE,
)

#: The documented conflict matrix, row by row (held mode -> conflicting
#: requested modes). Transcribed from the PostgreSQL "Table-Level Locks"
#: conflict table. The tests assert symmetry of every pair.
_CONFLICTS = MappingProxyType({
    # ACCESS SHARE conflicts only with ACCESS EXCLUSIVE.
    LockMode.ACCESS_SHARE: (
        LockMode.ACCESS_EXCLUSIVE,
    ),
    # ROW SHARE conflicts with SHARE ROW EXCLUSIVE, EXCLUSIVE and
    # ACCESS EXCLUSIVE.
    LockMode.ROW_SHARE: (
        LockMode.SHARE_ROW_EXCLUSIVE,
        LockMode.EXCLUSIVE,
        LockMode.ACCESS_EXCLUSIVE,
    ),
    # ROW EXCLUSIVE conflicts with SHARE UPDATE EXCLUSIVE, SHARE,
    # SHARE ROW EXCLUSIVE, EXCLUSIVE and ACCESS EXCLUSIVE.
    LockMode.ROW_EXCLUSIVE: (
        LockMode.SHARE_UPDATE_EXCLUSIVE,
        LockMode.SHARE,
        LockMode.SHARE_ROW_EXCLUSIVE,
        LockMode.EXCLUSIVE,
        LockMode.ACCESS_EXCLUSIVE,
    ),
    # SHARE UPDATE EXCLUSIVE conflicts with ROW EXCLUSIVE, itself, SHARE,
    # SHARE ROW EXCLUSIVE, EXCLUSIVE and ACCESS EXCLUSIVE.
    LockMode.SHARE_UPDATE_EXCLUSIVE: (
        LockMode.ROW_EXCLUSIVE,
        LockMode.SHARE_UPDATE_EXCLUSIVE,
        LockMode.SHARE,
        LockMode.SHARE_ROW_EXCLUSIVE,
        LockMode.EXCLUSIVE,
        LockMode.ACCESS_EXCLUSIVE,
    ),
    # SHARE conflicts with ROW EXCLUSIVE, SHARE UPDATE EXCLUSIVE,
    # SHARE ROW EXCLUSIVE, EXCLUSIVE and ACCESS EXCLUSIVE.
    LockMode.SHARE: (
        LockMode.ROW_EXCLUSIVE,
        LockMode.SHARE_UPDATE_EXCLUSIVE,
        LockMode.SHARE_ROW_EXCLUSIVE,
        LockMode.EXCLUSIVE,
        LockMode.ACCESS_EXCLUSIVE,
    ),
    # SHARE ROW EXCLUSIVE conflicts with everything except ACCESS SHARE, so
    # it also conflicts with ROW SHARE and ROW EXCLUSIVE.
    LockMode.SHARE_ROW_EXCLUSIVE: (
        LockMode.ROW_SHARE,
        LockMode.ROW_EXCLUSIVE,
        LockMode.SHARE_UPDATE_EXCLUSIVE,
        LockMode.SHARE,
        LockMode.SHARE_ROW_EXCLUSIVE,
        LockMode.EXCLUSIVE,
        LockMode.ACCESS_EXCLUSIVE,
    ),
    # EXCLUSIVE conflicts with everything except ACCESS SHARE, so it also
    # conflicts with ROW SHARE and ROW EXCLUSIVE.
    LockMode.EXCLUSIVE: (
        LockMode.ROW_SHARE,
        LockMode.ROW_EXCLUSIVE,
        LockMode.SHARE_UPDATE_EXCLUSIVE,
        LockMode.SHARE,
        LockMode.SHARE_ROW_EXCLUSIVE,
        LockMode.EXCLUSIVE,
        LockMode.ACCESS_EXCLUSIVE,
    ),
    # ACCESS EXCLUSIVE conflicts with every mode, including itself.
    LockMode.ACCESS_EXCLUSIVE: (
        LockMode.ACCESS_SHARE,
        LockMode.ROW_SHARE,
        LockMode.ROW_EXCLUSIVE,
        LockMode.SHARE_UPDATE_EXCLUSIVE,
        LockMode.SHARE,
        LockMode.SHARE_ROW_EXCLUSIVE,
        LockMode.EXCLUSIVE,
        LockMode.ACCESS_EXCLUSIVE,
    ),
})


def _is_conflict(first, second):
    return second in _CONFLICTS[first]


def conflicts(first, second):
    """True when two distinct transactions' table locks conflict.

    Row-level, advisory and unknown modes are not table modes: asking whether
    they conflict via this table matrix is a modelling error and raises.
    """

    _require_table_mode(first)
    _require_table_mode(second)

    return _is_conflict(first, second)


def blocks_reads(mode):
    """True when holding ``mode`` can block a plain ``SELECT`` (ACCESS SHARE).

    A lone lock never blocks its own transaction; this is about *other*
    transactions requesting ACCESS SHARE.
    """

    _require_table_mode(mode)

    return _is_conflict(mode, LockMode.ACCESS_SHARE)


def blocks_writes(mode):
    """True when holding ``mode`` can block a plain row write (ROW EXCLUSIVE).

    Other transactions' INSERT/UPDATE/DELETE take ROW EXCLUSIVE.
    """

    _require_table_mode(mode)

    return _is_conflict(mode, LockMode.ROW_EXCLUSIVE)


def _require_table_mode(mode):
    if not isinstance(mode, LockMode):
        raise LockV2Error("LockMode required")

    if mode not in ORDERED_MODES:
        raise LockV2Error(f"Not a table lock mode: {mode}")


def conflict_matrix():
    """Return the full 8x8 matrix as ``{(held, requested): LockConflict}``.

    Deterministic, immutable and validated for symmetry by the tests.
    """

    matrix = {}

    for held in ORDERED_MODES:
        for requested in ORDERED_MODES:
            matrix[(held, requested)] = LockConflict(
                held=held,
                requested=requested,
                blocks_reads=blocks_reads(held),
                blocks_writes=blocks_writes(held),
            )

    return MappingProxyType(matrix)


def scope_of(mode):
    """Map a :class:`LockMode` to its scope."""

    if mode in ORDERED_MODES:
        return LockScope.TABLE

    if mode == LockMode.ROW_LEVEL:
        return LockScope.ROW

    if mode == LockMode.ADVISORY:
        return LockScope.ADVISORY

    return LockScope.UNKNOWN


MATRIX = conflict_matrix()


def conflicting_modes(mode):
    """Return the table modes that conflict with ``mode`` (excluding scopes)."""

    _require_table_mode(mode)

    return tuple(
        other for other in ORDERED_MODES if _is_conflict(mode, other)
    )


def compatible_modes(mode):
    _require_table_mode(mode)

    return tuple(
        other for other in ORDERED_MODES if not _is_conflict(mode, other)
    )


__all__ = [
    "MATRIX",
    "ORDERED_MODES",
    "blocks_reads",
    "blocks_writes",
    "compatible_modes",
    "conflict_matrix",
    "conflicting_modes",
    "conflicts",
    "scope_of",
]
