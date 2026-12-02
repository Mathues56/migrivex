"""Immutable historical schema state built from supported declarations.

The registry is the single source of truth. Every mutation returns a new
:class:`SchemaState` plus the :class:`StructuralTransition` that produced
it; the previous state object is never modified. Callers therefore cannot
observe a half-applied change, and a candidate migration can be replayed
against a historical snapshot without touching that snapshot.
"""

from dataclasses import replace

from .limits import build_budget
from .model import (
    ColumnState,
    MigrationV2Error,
    SchemaState,
    StructuralEvidence,
    StructuralTransition,
    SupportState,
    TableState,
    TypeReference,
)


class StateLimitReached(Exception):
    """A reservation failed; the caller must stop without mutating state."""

    def __init__(self, reasons):
        self.reasons = tuple(reasons)
        super().__init__(",".join(self.reasons))


class _Registry:
    """Accumulates transitions and folds them into an immutable state."""

    def __init__(self, budget=None):
        self.budget = build_budget() if budget is None else budget

        self._state = SchemaState()
        self._transitions = []
        self._generations = {}

    # -- state access ---------------------------------------------------

    @property
    def state(self):
        return self._state

    @property
    def transitions(self):
        return tuple(self._transitions)

    @property
    def transition_count(self):
        return len(self._transitions)

    def snapshot(self):
        """Return the current immutable state (never a live reference)."""

        return self._state

    def restore(self, state, transitions):
        """Replace the registry with a saved (state, transitions) pair.

        Used by the orchestrator to keep the historical registry pristine
        while a candidate is replayed on a copy.
        """

        if not isinstance(state, SchemaState):
            raise MigrationV2Error("SchemaState required")

        self._state = state
        self._transitions = list(transitions)

    # -- internals ------------------------------------------------------

    def _next_generation(self, key):
        return self._generations.get(key, 0) + 1

    def _find_table(self, identity):
        return self._state.table(identity)

    def _commit(self, transition, state):
        # The reservation has already succeeded; only now does state change.
        self._transitions.append(transition)
        self._state = state

    def _reserve(self, **amounts):
        if not self.budget.reserve_many(**amounts):
            raise StateLimitReached(self.budget.truncation_reasons)

    # -- mutations ------------------------------------------------------

    def create_schema(self, name, evidence):
        self._validate_evidence(evidence)

        if not isinstance(name, str) or not name:
            raise MigrationV2Error("Schema name required")

        if name in self._state.schemas:
            raise MigrationV2Error("Schema already declared")

        self._reserve(declarations=1, evidence=1, transitions=1,
                      schemas=1)

        new_state = SchemaState(
            tables=self._state.tables,
            schemas=(*self._state.schemas, name),
            coverage=self._state.coverage,
        )

        transition = StructuralTransition(
            operation="create_schema",
            identity=self._identity("schema", None, name),
            before=False,
            after=True,
            evidence=evidence,
            position=self.transition_count,
        )

        self._commit(transition, new_state)

        return transition

    def create_table(self, identity, columns, evidence):
        self._validate_evidence(evidence)

        active = self._find_table(identity)

        if active is not None and active.active:
            raise MigrationV2Error("Table already declared")

        key = (identity.kind, identity.schema, identity.name)
        generation = self._next_generation(key)

        self._reserve(
            declarations=1,
            evidence=1,
            transitions=1,
            tables=1,
            columns=len(columns),
        )

        stored = identity.with_generation(generation)

        table = TableState(
            identity=stored,
            columns=tuple(columns),
            evidence=evidence,
            active=True,
        )

        self._generations[key] = generation
        new_state = _replace_state(self._state, tables=(
            *self._state.tables, table,
        ))

        transition = StructuralTransition(
            operation="create_table",
            identity=stored,
            before=None,
            after=table,
            evidence=evidence,
            position=self.transition_count,
        )

        self._commit(transition, new_state)

        return transition

    def drop_table(self, identity, evidence):
        self._validate_evidence(evidence)

        table = self._find_active_table(identity)

        self._reserve(declarations=1, evidence=1, transitions=1)

        dropped = replace(table, active=False)

        new_state = _replace_state(
            self._state,
            tables=_replace_table_in(self._state.tables, dropped),
        )

        transition = StructuralTransition(
            operation="drop_table",
            identity=table.identity,
            before=table,
            after=dropped,
            evidence=evidence,
            position=self.transition_count,
        )

        self._commit(transition, new_state)

        return transition

    def add_column(self, table_identity, column, evidence):
        self._validate_evidence(evidence)

        if not isinstance(column, ColumnState):
            raise MigrationV2Error("ColumnState required")

        table = self._find_active_table(table_identity)

        if table.column(column.name) is not None:
            raise MigrationV2Error("Column already declared")

        self._reserve(
            declarations=1, evidence=1, transitions=1, columns=1,
        )

        updated = table.with_column(column)
        updated = replace(updated, evidence=evidence)

        new_state = _replace_state(
            self._state,
            tables=_replace_table_in(self._state.tables, updated),
        )

        transition = StructuralTransition(
            operation="add_column",
            identity=table.identity,
            before=table,
            after=updated,
            evidence=evidence,
            position=self.transition_count,
        )

        self._commit(transition, new_state)

        return transition

    def drop_column(self, table_identity, name, evidence):
        self._validate_evidence(evidence)

        table = self._find_active_table(table_identity)

        if table.column(name) is None:
            raise MigrationV2Error("Unknown column")

        self._reserve(declarations=1, evidence=1, transitions=1)

        updated = table.without_column(name)
        updated = replace(updated, evidence=evidence)

        new_state = _replace_state(
            self._state,
            tables=_replace_table_in(self._state.tables, updated),
        )

        transition = StructuralTransition(
            operation="drop_column",
            identity=table.identity,
            before=table,
            after=updated,
            evidence=evidence,
            position=self.transition_count,
        )

        self._commit(transition, new_state)

        return transition

    def rename_column(self, table_identity, old, new, evidence):
        self._validate_evidence(evidence)

        table = self._find_active_table(table_identity)

        column = table.column(old)

        if column is None:
            raise MigrationV2Error("Unknown column")

        if table.column(new) is not None:
            raise MigrationV2Error("Target column already declared")

        self._reserve(declarations=1, evidence=1, transitions=1)

        moved = replace(column, name=new, evidence=evidence)

        columns = tuple(
            moved if current.name == old else current
            for current in table.columns
        )

        updated = replace(table, columns=columns, evidence=evidence)

        new_state = _replace_state(
            self._state,
            tables=_replace_table_in(self._state.tables, updated),
        )

        transition = StructuralTransition(
            operation="rename_column",
            identity=table.identity,
            before=table,
            after=updated,
            evidence=evidence,
            position=self.transition_count,
        )

        self._commit(transition, new_state)

        return transition

    def alter_column_type(self, table_identity, name, type_ref, evidence):
        self._validate_evidence(evidence)

        if not isinstance(type_ref, TypeReference):
            raise MigrationV2Error("TypeReference required")

        return self._update_column(
            table_identity,
            name,
            evidence,
            operation="alter_column_type",
            changes={"type": type_ref},
        )

    def set_not_null(self, table_identity, name, evidence):
        return self._update_column(
            table_identity,
            name,
            evidence,
            operation="set_not_null",
            changes={"not_null": True},
        )

    def drop_not_null(self, table_identity, name, evidence):
        return self._update_column(
            table_identity,
            name,
            evidence,
            operation="drop_not_null",
            changes={"not_null": False},
        )

    def set_default(self, table_identity, name, expression, evidence):
        if not isinstance(expression, str) or not expression:
            raise MigrationV2Error("Default expression required")

        return self._update_column(
            table_identity,
            name,
            evidence,
            operation="set_default",
            changes={"default": expression},
        )

    def drop_default(self, table_identity, name, evidence):
        return self._update_column(
            table_identity,
            name,
            evidence,
            operation="drop_default",
            changes={"default": None},
        )

    # -- helpers --------------------------------------------------------

    def _update_column(self, table_identity, name, evidence, *,
                       operation, changes):
        self._validate_evidence(evidence)

        table = self._find_active_table(table_identity)
        column = table.column(name)

        if column is None:
            raise MigrationV2Error("Unknown column")

        self._reserve(declarations=1, evidence=1, transitions=1)

        updated_column = replace(
            column,
            evidence=evidence,
            **changes,
        )

        updated_table = replace(
            table.with_column(updated_column),
            evidence=evidence,
        )

        new_state = _replace_state(
            self._state,
            tables=_replace_table_in(self._state.tables, updated_table),
        )

        transition = StructuralTransition(
            operation=operation,
            identity=table.identity,
            before=table,
            after=updated_table,
            evidence=evidence,
            position=self.transition_count,
            coverage=SupportState.SUPPORTED,
        )

        self._commit(transition, new_state)

        return transition

    def _find_active_table(self, identity):
        table = self._find_table(identity)

        if table is None or not table.active:
            raise MigrationV2Error("Unknown table")

        return table

    @staticmethod
    def _validate_evidence(evidence):
        if not isinstance(evidence, StructuralEvidence):
            raise MigrationV2Error("StructuralEvidence required")

    @staticmethod
    def _identity(kind, schema, name):
        from .model import ObjectIdentity

        return ObjectIdentity(kind=kind, schema=schema, name=name)


def _replace_state(state, **changes):
    return SchemaState(
        tables=changes.get("tables", state.tables),
        schemas=changes.get("schemas", state.schemas),
        coverage=changes.get("coverage", state.coverage),
    )


def _replace_table_in(tables, replacement):
    result = []

    for table in tables:
        if (
            table.identity.schema == replacement.identity.schema
            and table.identity.name == replacement.identity.name
            and table.identity.generation == replacement.identity.generation
        ):
            result.append(replacement)
        else:
            result.append(table)

    return tuple(result)


__all__ = [
    "StateLimitReached",
    "_Registry",
]
