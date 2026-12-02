"""Read-only inspection helpers over a reconstructed :class:`SchemaState`.

These helpers never mutate the state and never consult a database. They
exist so callers (tests today, the integrity core later) can query a
declared structure without reaching into dataclass internals.
"""

from .model import MigrationV2Error, ObjectIdentity, SchemaState


def table_columns(state, schema, name):
    """Return the declared columns of one table, in declaration order."""

    _require_state(state)

    table = state.table(
        ObjectIdentity(kind="table", schema=schema, name=name)
    )

    if table is None:
        return None

    return tuple(column.name for column in table.columns)


def column(state, schema, table_name, column_name):
    """Return one declared :class:`ColumnState`, or ``None``."""

    _require_state(state)

    target = state.table(
        ObjectIdentity(kind="table", schema=schema, name=table_name)
    )

    if target is None:
        return None

    return target.column(column_name)


def active_tables(state):
    """Declared tables not dropped later in the analyzed history."""

    _require_state(state)

    return state.active_tables


def historical_generations(state, schema, name):
    """Every generation ever declared for a (schema, name), ascending."""

    _require_state(state)

    generations = {
        table.identity.generation
        for table in state.tables
        if table.identity.schema == schema and table.identity.name == name
    }

    return tuple(sorted(generations))


def _require_state(state):
    if not isinstance(state, SchemaState):
        raise MigrationV2Error("SchemaState required")


__all__ = [
    "active_tables",
    "column",
    "historical_generations",
    "table_columns",
]
