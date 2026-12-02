"""Historical registries for declared constraints and indexes.

Both registries are append-only over declared history. Every mutation
reserves its resources first and, if the reservation fails, leaves the
previous state untouched (``StateLimitReached``). Removed objects stay in
history with ``active=False``; a recreation gets a new generation. Names
that PostgreSQL would generate are never invented: an unnamed constraint
keeps ``name=None`` and its identity is table-relative.
"""

from dataclasses import replace

from .integrity_model import (
    ConstraintKind,
    ConstraintState,
    IndexState,
    IntegrityV2Error,
    ValidationState,
)


class IntegrityLimitReached(Exception):
    def __init__(self, reasons):
        self.reasons = tuple(reasons)
        super().__init__(",".join(self.reasons))


def _constraint_sort_key(key):
    schema, table, name = key

    return (schema, table, name is not None, name or "")


def _index_key(index):
    """Identity key for a declared index.

    ``CREATE INDEX`` may omit the name, in which case PostgreSQL generates
    one. An unnamed index is keyed by table and columns instead, so no
    generated name is invented and two unnamed indexes never collide.
    """

    if index.name is not None:
        return (index.schema, index.name)

    return (
        index.schema,
        index.table,
        f"<unnamed:{','.join(index.columns)}>",
    )


def _index_sort_key(key):
    if len(key) == 2:
        schema, name = key

        return (schema, 0, name is not None, name or "")

    schema, table, marker = key

    return (schema, 1, table, marker)


def _constraint_key(constraint):
    """Identity key for a declared constraint.

    A named constraint is keyed by its declared name. An unnamed constraint
    (PostgreSQL would generate a name) is keyed by its kind and columns, so
    two distinct unnamed constraints on the same table never collide and no
    generated name is invented.
    """

    if constraint.name is not None:
        return (constraint.schema, constraint.table, constraint.name)

    return (
        constraint.schema,
        constraint.table,
        f"<unnamed:{constraint.kind.value}:{','.join(constraint.columns)}>",
    )


class ConstraintRegistry:
    """Declared constraint history for one analysis."""

    def __init__(self, budget):
        self.budget = budget
        self._active = {}
        self._generations = {}
        self._history = []

    # -- reservation ----------------------------------------------------

    def _reserve(self, **amounts):
        if not self.budget.reserve_many(**amounts):
            raise IntegrityLimitReached(
                self.budget.truncation_reasons
            )

    # -- reads ----------------------------------------------------------

    @property
    def active_constraints(self):
        return tuple(
            self._active[key] for key in sorted(
                self._active, key=_constraint_sort_key
            )
        )

    @property
    def history(self):
        return tuple(self._history)

    @property
    def count(self):
        return len(self._active)

    def for_table(self, schema, table, kind=None):
        return tuple(
            item for item in self.active_constraints
            if item.schema == schema and item.table == table
            and (kind is None or item.kind == kind)
        )

    def find(self, schema, table, name):
        return self._active.get((schema, table, name))

    def primary_key_of(self, schema, table):
        for item in self.for_table(schema, table):
            if item.kind == ConstraintKind.PRIMARY_KEY and item.active:
                return item

        return None

    # -- mutations ------------------------------------------------------

    def add(self, constraint, evidence):
        """Add (or recreate) a declared constraint."""

        if not isinstance(constraint, ConstraintState):
            raise IntegrityV2Error("ConstraintState required")

        key = _constraint_key(constraint)
        existing = self._active.get(key)

        if existing is not None:  # same declared name already active
            raise IntegrityV2Error("Constraint already declared")

        columns = len(constraint.columns) + len(
            constraint.referenced_columns
        )

        self._reserve(
            constraints=1,
            transitions=1,
            evidence=1,
            columns=columns,
        )

        generation = self._generations.get(key, 0) + 1
        self._generations[key] = generation

        stored = replace(
            constraint,
            generation=generation,
            active=True,
            evidence=evidence,
        )

        self._active[key] = stored
        self._history.append(stored)

        return stored

    def drop(self, schema, table, name, evidence):
        key = (schema, table, name)
        existing = self._active.get(key)

        if existing is None:
            raise IntegrityV2Error("Unknown constraint")

        self._reserve(transitions=1, evidence=1)

        dropped = replace(existing, active=False, evidence=evidence)
        del self._active[key]
        self._history.append(dropped)

        return dropped

    def mark_validated(self, schema, table, name, evidence):
        key = (schema, table, name)
        existing = self._active.get(key)

        if existing is None:
            raise IntegrityV2Error("Unknown constraint")

        self._reserve(transitions=1, evidence=1)

        updated = replace(
            existing,
            validation=ValidationState.VALID,
            evidence=evidence,
        )
        self._active[key] = updated
        self._history.append(updated)

        return updated

    def drop_declared(self, constraint, evidence):
        """Drop a known constraint by its own identity (used by DROP TABLE).

        Handles unnamed constraints too, whose generated name is unknown.
        """

        key = _constraint_key(constraint)
        existing = self._active.get(key)

        if existing is None:
            return None

        self._reserve(transitions=1, evidence=1)

        dropped = replace(existing, active=False, evidence=evidence)
        del self._active[key]
        self._history.append(dropped)

        return dropped


class IndexRegistry:
    """Declared index history for one analysis."""

    def __init__(self, budget):
        self.budget = budget
        self._active = {}
        self._generations = {}
        self._history = []

    def _reserve(self, **amounts):
        if not self.budget.reserve_many(**amounts):
            raise IntegrityLimitReached(
                self.budget.truncation_reasons
            )

    @property
    def active_indexes(self):
        return tuple(
            self._active[key] for key in sorted(
                self._active, key=_index_sort_key
            )
        )

    @property
    def history(self):
        return tuple(self._history)

    @property
    def count(self):
        return len(self._active)

    def for_table(self, schema, table):
        return tuple(
            item for item in self.active_indexes
            if item.schema == schema and item.table == table
        )

    def add(self, index, evidence):
        if not isinstance(index, IndexState):
            raise IntegrityV2Error("IndexState required")

        key = _index_key(index)

        if key in self._active:
            raise IntegrityV2Error("Index already declared")

        columns = len(index.columns) + len(index.include_columns)

        self._reserve(
            indexes=1,
            transitions=1,
            evidence=1,
            columns=columns,
        )

        generation = self._generations.get(key, 0) + 1
        self._generations[key] = generation

        stored = replace(
            index,
            generation=generation,
            active=True,
            evidence=evidence,
        )

        self._active[key] = stored
        self._history.append(stored)

        return stored

    def drop(self, schema, name, evidence):
        key = (schema, name)
        existing = self._active.get(key)

        if existing is None:
            raise IntegrityV2Error("Unknown index")

        self._reserve(transitions=1, evidence=1)

        dropped = replace(existing, active=False, evidence=evidence)
        del self._active[key]
        self._history.append(dropped)

        return dropped

    def drop_declared(self, index, evidence):
        """Drop a known index by its own identity (used by DROP TABLE).

        Handles unnamed indexes too, whose generated name is unknown.
        """

        key = _index_key(index)
        existing = self._active.get(key)

        if existing is None:
            return None

        self._reserve(transitions=1, evidence=1)

        dropped = replace(existing, active=False, evidence=evidence)
        del self._active[key]
        self._history.append(dropped)

        return dropped


__all__ = [
    "ConstraintRegistry",
    "IndexRegistry",
    "IntegrityLimitReached",
]
