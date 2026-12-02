"""Compatibility Core engine.

For each classified operation, this engine asks the four preceding cores
what they already established — the previous declared column state (Core 01,
advanced to the operation's position), the classified operation (Core 02)
and the declared dependents (Core 03) — and reports compatibility per
dimension. It never executes SQL, never evaluates expressions or data, and
never declares a migration safe.

Sequential state: minimal reversible changes declared by a candidate are
applied to a **copy** of the historical state so each operation is judged
against the state that precedes it. The original snapshot is never mutated,
and nothing is applied that Core 01 would refuse to fold (unknowns propagate
instead).
"""

from dataclasses import replace

from .compatibility_model import (
    CompatibilityCoverage,
    CompatibilityLimits,
    CompatibilityReport,
    CompatibilityStatus,
)
from .compatibility_rules import (
    evaluate_structural,
    evaluate_type_change,
    external_contract_finding,
    version_finding,
)
from .limits import build_impact_budget
from .model import ObjectIdentity, SchemaState
from .operation_model import OperationKind

#: Kinds whose effect on the previous state we can reflect for the *next*
#: operation's comparison. Purely derived from declared type/nullability and
#: never used to claim the change would succeed.
_TYPE_APPLICABLE = frozenset({
    OperationKind.ALTER_COLUMN_TYPE,
    OperationKind.ADD_COLUMN,
})

_NULLABLE_APPLICABLE = frozenset({
    OperationKind.SET_NOT_NULL,
    OperationKind.DROP_NOT_NULL,
})

_STRUCTURAL_CHANGES = frozenset({
    OperationKind.DROP_COLUMN,
    OperationKind.RENAME_COLUMN,
    OperationKind.DROP_TABLE,
    OperationKind.RENAME_OBJECT,
    OperationKind.SET_NOT_NULL,
    OperationKind.DROP_NOT_NULL,
    OperationKind.SET_DEFAULT,
    OperationKind.DROP_DEFAULT,
    OperationKind.DROP_INDEX,
    OperationKind.DROP_CONSTRAINT,
})

_COMPATIBLE = (
    CompatibilityStatus.COMPATIBLE_WITHIN_MODEL,
    CompatibilityStatus.NOT_APPLICABLE,
)


class CompatibilityEngine:
    def __init__(self, limits=None):
        self.limits = CompatibilityLimits() if limits is None else limits

        if not isinstance(self.limits, CompatibilityLimits):
            raise TypeError("CompatibilityLimits required")

    # -- public API -----------------------------------------------------

    def analyze(self, operations, state=None, *, impact=None,
                postgres_version=None):
        """Analyze ``operations`` against the historical ``state``.

        ``operations`` are Core 02 records in declared order. ``state`` is a
        Core 01 :class:`SchemaState` (may be ``None`` when unknown). ``impact``
        is an optional Core 03 :class:`ImpactReport`; its results are reused,
        never recomputed.
        """

        budget = build_impact_budget(self.limits)

        findings = []
        reasons = set()
        examined = 0

        working_state = _copy_state(state)
        historical_unknown = state is None

        impacts_by_operation = _impact_index(impact, operations)

        for operation in operations:

            if not budget.reserve("operations"):
                reasons.add("operations_limit")
                break

            examined += 1

            if not budget.reserve("work"):
                reasons.add("work_limit")
                break

            result = self._analyze_one(
                operation,
                working_state,
                impacts_by_operation,
                postgres_version,
                budget,
                reasons,
            )

            findings.extend(result)

            # Advance the working copy for the *next* operation only.
            working_state = _advance(
                working_state, operation
            )

        coverage = CompatibilityCoverage(
            complete=not reasons,
            reasons=tuple(sorted(reasons)),
            operations_examined=examined,
        )

        return CompatibilityReport(
            findings=tuple(findings),
            coverage=coverage,
            resources=budget.snapshot(),
            skipped_operations=max(0, len(operations) - examined),
            historical_state_unknown=historical_unknown,
        )

    # -- one operation --------------------------------------------------

    def _analyze_one(self, operation, working_state, impacts,
                     postgres_version, budget, reasons):
        findings = []

        column_state = _column_state(
            working_state, operation.target
        )

        impact_specific, impact_table = impacts.get(
            operation.evidence.statement_index
            if operation.evidence is not None else -1,
            (False, False),
        )

        def add(finding):
            if finding is None:
                return

            if not budget.reserve_many(rules=1, findings=1):
                reasons.add("findings_limit")
                return

            findings.append(finding)

        if operation.kind == OperationKind.ALTER_COLUMN_TYPE:
            for finding in evaluate_type_change(
                operation, column_state,
                postgres_version=postgres_version,
            ):
                add(finding)

        structural = evaluate_structural(
            operation, column_state,
            impact_specific=impact_specific,
            impact_table=impact_table,
        )

        for finding in structural:
            add(finding)

        # External application risk only when the declared contract changed
        # and no earlier dimension already says it is incompatible.
        if operation.kind in _STRUCTURAL_CHANGES or (
            operation.kind == OperationKind.ALTER_COLUMN_TYPE
        ):
            add(external_contract_finding(operation, True))

        add(version_finding(operation, postgres_version))

        return findings


# ---------------------------------------------------------------------------
# state helpers
# ---------------------------------------------------------------------------

def _copy_state(state):
    """Return the historical state unchanged (models are immutable).

    Because every model is frozen, no deep copy is needed; applying a change
    produces a new state and leaves ``state`` untouched.
    """

    return state


def _column_state(state, target):
    if state is None or not target:
        return None

    parts = target.split(".")

    if len(parts) < 3:
        # ``table.column`` without a stated schema: cannot resolve safely.
        return None

    column = parts[-1]
    table = parts[-2]
    schema = ".".join(parts[:-2])

    table_state = state.table(
        ObjectIdentity(kind="table", schema=schema, name=table)
    )

    if table_state is None or not table_state.active:
        return None

    return table_state.column(column)


def _advance(state, operation):
    """Apply the minimal declared effect to a copy for the next operation.

    Only type and nullability are carried forward; anything that would
    require state Core 01 does not fold leaves the working state unchanged,
    so a later comparison simply reports its prior state as unknown rather
    than inventing one.
    """

    if state is None or not operation.target:
        return state

    parts = operation.target.split(".")

    if len(parts) < 3:
        return state

    column = parts[-1]
    table = parts[-2]
    schema = ".".join(parts[:-2])

    identity = ObjectIdentity(kind="table", schema=schema, name=table)
    table_state = state.table(identity)

    if table_state is None or not table_state.active:
        return state

    existing = table_state.column(column)

    if operation.kind in _TYPE_APPLICABLE:
        if existing is None:
            return state

        if operation.kind == OperationKind.ADD_COLUMN and existing is not None:
            return state

        if operation.declared_type is None:
            return state

        new_column = replace(
            existing,
            type=_parse_declared_type(operation.declared_type),
        )

        return _with_column(state, table_state, new_column)

    if operation.kind in _NULLABLE_APPLICABLE:
        if existing is None:
            return state

        new_column = replace(
            existing,
            not_null=(operation.kind == OperationKind.SET_NOT_NULL),
        )

        return _with_column(state, table_state, new_column)

    return state


def _parse_declared_type(label):
    """Rebuild a ``TypeReference``-like value from a declared type label."""

    from .model import TypeReference

    modifiers = ()
    text = label

    if "(" in text and text.endswith(")"):
        base, _, mods = text.partition("(")
        text = base
        modifiers = tuple(
            part.strip() for part in mods[:-1].split(",")
        )

    bounds = ()

    while text.endswith("[]"):
        text = text[:-2]
        bounds = (*bounds, -1)

    names = tuple(part for part in text.split(".") if part)

    return TypeReference(
        names=names, modifiers=modifiers, array_bounds=bounds
    )


def _with_column(state, table_state, column):
    columns = tuple(
        column if item.name == column.name else item
        for item in table_state.columns
    )

    updated = replace(table_state, columns=columns)

    tables = tuple(
        updated
        if (
            item.identity.schema == table_state.identity.schema
            and item.identity.name == table_state.identity.name
            and item.identity.generation == table_state.identity.generation
        )
        else item
        for item in state.tables
    )

    return SchemaState(
        tables=tables,
        schemas=state.schemas,
        coverage=state.coverage,
    )


# ---------------------------------------------------------------------------
# impact reuse
# ---------------------------------------------------------------------------

def _impact_index(impact, operations):
    """Map statement index -> (has_column_level, has_table_level).

    Reuses the Core 03 report; it is never recomputed here.
    """

    if impact is None:
        return {}

    table = {}

    for item in impact.impacts:
        from .impact_model import ImpactLevel

        column_level = any(
            relationship.level == ImpactLevel.COLUMN
            for relationship in item.direct
        )

        table_level = bool(item.transitive) or any(
            relationship.level == ImpactLevel.TABLE
            for relationship in item.direct
        )

        previous = table.get(item.statement_index, (False, False))

        table[item.statement_index] = (
            previous[0] or column_level,
            previous[1] or table_level,
        )

    return table


__all__ = [
    "CompatibilityEngine",
]
