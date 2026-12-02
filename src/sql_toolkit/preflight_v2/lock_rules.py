"""Lock requirements per classified operation.

Each function maps a Core 02 operation to the table-level lock modes the
documented PostgreSQL behaviour says it *may* take, plus any additional
objects the parser named (for example the referenced table of a foreign
key). Nothing here asserts that a lock is acquired, nor how long it is held.
"""

from .lock_model import (
    LockEvidence,
    LockKnowledge,
    LockMode,
    LockRequirement,
    LockScope,
)
from .operation_model import OperationKind

#: Operations that take ACCESS EXCLUSIVE on their target table.
_ACCESS_EXCLUSIVE = frozenset({
    OperationKind.DROP_TABLE,
    OperationKind.TRUNCATE,
    OperationKind.ALTER_COLUMN_TYPE,
    OperationKind.ADD_COLUMN,
    OperationKind.DROP_COLUMN,
    OperationKind.RENAME_COLUMN,
    OperationKind.RENAME_OBJECT,
    OperationKind.SET_NOT_NULL,
    OperationKind.DROP_NOT_NULL,
    OperationKind.SET_DEFAULT,
    OperationKind.DROP_DEFAULT,
    OperationKind.ADD_CONSTRAINT,
    OperationKind.DROP_CONSTRAINT,
    OperationKind.LOCK_TABLE,
})

#: Operations that take ROW EXCLUSIVE on their target table.
_ROW_EXCLUSIVE = frozenset({
    OperationKind.INSERT,
    OperationKind.UPDATE,
    OperationKind.DELETE,
})

_LIMITATION = (
    ("A static requirement, not an observed lock; duration and contention "
    "are not estimated."),
)


def _evidence(operation):
    evidence = operation.evidence

    if evidence is None:
        return ()

    return (
        LockEvidence(
            file=evidence.file,
            line=evidence.line,
            column=evidence.column,
            statement_kind=evidence.statement_type,
            origin="candidate",
        ),
    )


def _requirement(mode, scope, target, operation, conditions, knowledge):
    return LockRequirement(
        mode=mode,
        scope=scope,
        target=target,
        conditions=tuple(conditions),
        knowledge=knowledge,
        limitations=_LIMITATION,
        evidence=_evidence(operation),
    )


def requirements_for(operation, *, postgres_version=None):
    """Return the lock requirements for one operation.

    ``postgres_version`` (integer server version or ``None``) gates
    behaviour that depends on the server release.
    """

    kind = operation.kind
    target = operation.target
    requirements = []

    if kind in _ACCESS_EXCLUSIVE:
        mode = LockMode.ACCESS_EXCLUSIVE
        conditions = ["access_exclusive_required"]

        if kind == OperationKind.LOCK_TABLE:
            declared = _declared_lock_mode(operation)

            if declared is None:
                conditions = ["explicit_lock_mode_unknown"]
            else:
                mode = declared
                conditions = ["explicit_lock_declared"]

        # NOT VALID on a CHECK still takes ACCESS EXCLUSIVE briefly; the
        # distinction is a *scan* one, not a lock-mode one.
        if kind == OperationKind.ADD_CONSTRAINT and _is_foreign_key(operation):
            conditions = ["access_exclusive_required", "foreign_key"]

        requirements.append(_requirement(
            mode, LockScope.TABLE, target, operation, conditions,
            LockKnowledge.DOCUMENTED
            if kind != OperationKind.LOCK_TABLE else LockKnowledge.INFERRED,
        ))

        if kind == OperationKind.ADD_CONSTRAINT and _is_foreign_key(operation):
            for related in operation.related_targets:
                requirements.append(_requirement(
                    LockMode.SHARE_ROW_EXCLUSIVE, LockScope.TABLE, related,
                    operation,
                    ["referenced_table_lock", "foreign_key"],
                    LockKnowledge.DOCUMENTED,
                ))

    elif kind == OperationKind.VALIDATE_CONSTRAINT:
        requirements.append(_requirement(
            LockMode.SHARE_UPDATE_EXCLUSIVE, LockScope.TABLE, target,
            operation, ["validate_share_update_exclusive"],
            LockKnowledge.DOCUMENTED,
        ))

    elif kind in _ROW_EXCLUSIVE:
        requirements.append(_requirement(
            LockMode.ROW_EXCLUSIVE, LockScope.TABLE, target, operation,
            ["row_exclusive_required"], LockKnowledge.DOCUMENTED,
        ))
        requirements.append(_requirement(
            LockMode.ROW_LEVEL, LockScope.ROW, target, operation,
            ["row_level_locks"], LockKnowledge.INFERRED,
        ))

    elif kind == OperationKind.CREATE_INDEX:
        if "concurrent" in operation.flags:
            requirements.append(_requirement(
                LockMode.SHARE_UPDATE_EXCLUSIVE, LockScope.TABLE, target,
                operation, ["concurrently_no_write_block"],
                LockKnowledge.DOCUMENTED,
            ))
        else:
            requirements.append(_requirement(
                LockMode.SHARE, LockScope.TABLE, target, operation,
                ["blocks_writes_allows_reads"], LockKnowledge.DOCUMENTED,
            ))

    elif kind == OperationKind.DROP_INDEX:
        requirements.append(_requirement(
            LockMode.ACCESS_EXCLUSIVE, LockScope.TABLE, target, operation,
            ["index_drop_access_exclusive"], LockKnowledge.INFERRED,
        ))

    elif kind == OperationKind.REINDEX:
        concurrent = "concurrent" in operation.flags
        requirements.append(_requirement(
            LockMode.SHARE_UPDATE_EXCLUSIVE if concurrent
            else LockMode.SHARE,
            LockScope.TABLE, target, operation,
            ["concurrent_reindex"] if concurrent else ["reindex_blocks_writes"],
            LockKnowledge.DOCUMENTED,
        ))

        if concurrent and not _supports_concurrent_reindex(postgres_version):
            requirements[-1] = _requirement(
                LockMode.SHARE, LockScope.TABLE, target, operation,
                ["concurrent_unsupported_before_pg12"],
                LockKnowledge.INFERRED,
            )
        elif concurrent:
            requirements[-1] = _requirement(
                LockMode.SHARE_UPDATE_EXCLUSIVE, LockScope.TABLE, target,
                operation, ["concurrent_reindex"],
                LockKnowledge.INFERRED,
            )

    elif kind == OperationKind.VACUUM:
        full = "full" in operation.flags
        requirements.append(_requirement(
            LockMode.ACCESS_EXCLUSIVE if full
            else LockMode.SHARE_UPDATE_EXCLUSIVE,
            LockScope.TABLE, target, operation,
            ["vacuum_full_rewrites"] if full else ["vacuum_no_write_block"],
            LockKnowledge.DOCUMENTED,
        ))

    elif kind == OperationKind.ANALYZE:
        requirements.append(_requirement(
            LockMode.SHARE_UPDATE_EXCLUSIVE, LockScope.TABLE, target,
            operation, ["analyze_share_update_exclusive"],
            LockKnowledge.DOCUMENTED,
        ))

    elif kind == OperationKind.REFRESH_MATERIALIZED_VIEW:
        concurrent = "concurrent" in operation.flags
        requirements.append(_requirement(
            LockMode.SHARE_UPDATE_EXCLUSIVE if concurrent
            else LockMode.EXCLUSIVE,
            LockScope.TABLE, target, operation,
            ["concurrent_refresh"] if concurrent else ["refresh_blocks_reads"],
            LockKnowledge.DOCUMENTED,
        ))

    elif kind == OperationKind.CREATE_TABLE:
        # The new table itself has no pre-existing concurrent access, so its
        # own ACCESS EXCLUSIVE lock cannot conflict with anything.
        requirements.append(_requirement(
            LockMode.ACCESS_EXCLUSIVE, LockScope.TABLE, target, operation,
            ["new_table_no_existing_access"], LockKnowledge.INFERRED,
        ))

        # A foreign key declared inline still locks the *referenced* table,
        # which has pre-existing access. That table is not new, so its lock
        # is evaluated normally.
        for related in operation.related_targets:
            requirements.append(_requirement(
                LockMode.SHARE_ROW_EXCLUSIVE, LockScope.TABLE, related,
                operation,
                ["referenced_table_lock", "foreign_key", "new_table"],
                LockKnowledge.DOCUMENTED,
            ))

    return requirements


def _is_foreign_key(operation):
    return "constraint:foreign_key" in operation.flags


def _declared_lock_mode(operation):
    for flag in operation.flags:
        for mode in LockMode:
            if mode.value.replace("_", " ") == flag:
                return mode

    return None


def _supports_concurrent_reindex(postgres_version):
    if postgres_version is None:
        return False

    return postgres_version >= 120000


__all__ = [
    "requirements_for",
]
