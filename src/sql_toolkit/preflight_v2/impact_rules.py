"""Rules that translate a classified operation into an impact question.

The rules decide *what* to investigate, never *whether* a dependent breaks.
They encode, per operation kind, which object the impact lands on and at what
level (table vs column), so the engine can ask the graph a precise question
and stay conservative where column-level precision is not provable.
"""

from dataclasses import dataclass
from types import MappingProxyType

from .impact_model import ImpactLevel
from .operation_model import OperationKind


@dataclass(frozen=True, slots=True)
class ImpactIntent:
    """What the engine should investigate for one operation."""

    kind: OperationKind
    level: ImpactLevel
    #: ``True`` when the operation affects the object itself (table), so
    #: table-level dependents are relevant. Column operations set this too,
    #: but only as a *potential* table-level impact unless a column-level
    #: edge exists.
    column: str | None = None
    #: ``True`` when the object is removed, so dependents are potential
    #: breakage rather than mere references.
    destructive: bool = False


#: Operations whose impact is investigated. Anything not listed is skipped
#: with explicit coverage rather than guessed.
_INTENTS = {
    OperationKind.DROP_TABLE: ImpactIntent(
        OperationKind.DROP_TABLE, ImpactLevel.TABLE, destructive=True,
    ),
    OperationKind.ALTER_TABLE: ImpactIntent(
        OperationKind.ALTER_TABLE, ImpactLevel.TABLE,
    ),
    OperationKind.TRUNCATE: ImpactIntent(
        OperationKind.TRUNCATE, ImpactLevel.TABLE, destructive=True,
    ),
    OperationKind.RENAME_OBJECT: ImpactIntent(
        OperationKind.RENAME_OBJECT, ImpactLevel.TABLE, destructive=True,
    ),
    OperationKind.DROP_COLUMN: ImpactIntent(
        OperationKind.DROP_COLUMN, ImpactLevel.COLUMN, destructive=True,
    ),
    OperationKind.RENAME_COLUMN: ImpactIntent(
        OperationKind.RENAME_COLUMN, ImpactLevel.COLUMN, destructive=True,
    ),
    OperationKind.ALTER_COLUMN_TYPE: ImpactIntent(
        OperationKind.ALTER_COLUMN_TYPE, ImpactLevel.COLUMN, destructive=True,
    ),
    OperationKind.ADD_COLUMN: ImpactIntent(
        OperationKind.ADD_COLUMN, ImpactLevel.COLUMN,
    ),
    OperationKind.SET_NOT_NULL: ImpactIntent(
        OperationKind.SET_NOT_NULL, ImpactLevel.COLUMN,
    ),
    OperationKind.DROP_NOT_NULL: ImpactIntent(
        OperationKind.DROP_NOT_NULL, ImpactLevel.COLUMN,
    ),
    OperationKind.SET_DEFAULT: ImpactIntent(
        OperationKind.SET_DEFAULT, ImpactLevel.COLUMN,
    ),
    OperationKind.DROP_DEFAULT: ImpactIntent(
        OperationKind.DROP_DEFAULT, ImpactLevel.COLUMN,
    ),
    OperationKind.ADD_CONSTRAINT: ImpactIntent(
        OperationKind.ADD_CONSTRAINT, ImpactLevel.TABLE,
    ),
    OperationKind.DROP_CONSTRAINT: ImpactIntent(
        OperationKind.DROP_CONSTRAINT, ImpactLevel.TABLE,
    ),
    OperationKind.VALIDATE_CONSTRAINT: ImpactIntent(
        OperationKind.VALIDATE_CONSTRAINT, ImpactLevel.TABLE,
    ),
    OperationKind.CREATE_INDEX: ImpactIntent(
        OperationKind.CREATE_INDEX, ImpactLevel.TABLE,
    ),
    OperationKind.DROP_INDEX: ImpactIntent(
        OperationKind.DROP_INDEX, ImpactLevel.TABLE, destructive=True,
    ),
    OperationKind.REINDEX: ImpactIntent(
        OperationKind.REINDEX, ImpactLevel.TABLE,
    ),
}

INTENTS = MappingProxyType(_INTENTS)

#: Objects created by the candidate that have no historical dependents yet.
CREATE_KINDS = frozenset({
    OperationKind.CREATE_SCHEMA,
    OperationKind.CREATE_TABLE,
    OperationKind.INSERT,
    OperationKind.GRANT,
})


def intent_for(kind):
    return INTENTS.get(kind)


def split_target(target):
    """Split ``schema.table[.column]`` into parts, preserving ``None``.

    Returns ``(schema, table, column)``. A two-part target cannot be split
    unambiguously between ``schema.table`` and ``table.column``, so callers
    must pass an explicit ``level`` to resolve it (see ``parse_target``).
    """

    if not target:
        return None, None, None

    parts = target.split(".")

    if len(parts) >= 3:
        return ".".join(parts[:-2]), parts[-2], parts[-1]

    if len(parts) == 2:
        return parts[0], parts[1], None

    return None, parts[0], None


def parse_target(target, level):
    """Resolve a target string into ``(schema, table, column)`` for a level.

    With ``level=TABLE`` a two-part target is ``schema.table``. With
    ``level=COLUMN`` a two-part target is ``table.column`` and the schema is
    unknown (the classifier emits ``schema.table.column`` for qualified
    columns, so this only happens for unqualified ones).
    """

    if not target:
        return None, None, None

    parts = target.split(".")

    if level == ImpactLevel.COLUMN:
        if len(parts) >= 3:
            return ".".join(parts[:-2]), parts[-2], parts[-1]

        if len(parts) == 2:
            # ``table.column`` with no schema stated.
            return None, parts[0], parts[1]

        return None, None, parts[0]

    if len(parts) >= 2:
        return ".".join(parts[:-1]), parts[-1], None

    return None, parts[0], None


__all__ = [
    "CREATE_KINDS",
    "INTENTS",
    "ImpactIntent",
    "intent_for",
    "parse_target",
    "split_target",
]
