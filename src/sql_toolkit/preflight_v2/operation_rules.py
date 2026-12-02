"""Initial semantic rules over classified operations.

Rules describe *characteristics*, never a final severity. Assigning severity
belongs to the future Risk & Diagnostic Core; modelling locks belongs to the
Lock & Execution Risk Core. A rule fires only on what the AST and catalog
already establish, and every rule output names the operation it came from.
"""

from dataclasses import dataclass
from types import MappingProxyType

from .operation_model import (
    OperationCategory,
    OperationKind,
)


@dataclass(frozen=True, slots=True)
class RuleSignal:
    """One characteristic observed in one operation."""

    rule: str
    operation_kind: OperationKind
    target: str | None
    statement_index: int
    detail: str

    def as_report(self):
        return {
            "rule": self.rule,
            "operation": str(self.operation_kind),
            "target": self.target,
            "statement_index": self.statement_index,
            "detail": self.detail,
        }


#: Operation kinds that remove declared structure.
_DESTRUCTIVE_KINDS = frozenset({
    OperationKind.DROP_TABLE,
    OperationKind.DROP_COLUMN,
    OperationKind.TRUNCATE,
    OperationKind.DROP_INDEX,
})

#: Type-changing operations whose conversion safety is unverified.
_TYPE_CHANGE_KINDS = frozenset({
    OperationKind.ALTER_COLUMN_TYPE,
})

_RENAME_KINDS = frozenset({
    OperationKind.RENAME_COLUMN,
    OperationKind.RENAME_OBJECT,
})

_NULLABILITY_KINDS = frozenset({
    OperationKind.SET_NOT_NULL,
    OperationKind.DROP_NOT_NULL,
})

_DEFAULT_KINDS = frozenset({
    OperationKind.SET_DEFAULT,
    OperationKind.DROP_DEFAULT,
})

_CONSTRAINT_KINDS = frozenset({
    OperationKind.ADD_CONSTRAINT,
    OperationKind.DROP_CONSTRAINT,
    OperationKind.VALIDATE_CONSTRAINT,
})

_SECURITY_KINDS = frozenset({
    OperationKind.GRANT,
    OperationKind.REVOKE,
    OperationKind.CREATE_POLICY,
    OperationKind.ALTER_POLICY,
    OperationKind.DROP_POLICY,
    OperationKind.ENABLE_RLS,
    OperationKind.DISABLE_RLS,
    OperationKind.FORCE_RLS,
    OperationKind.NO_FORCE_RLS,
})

#: Rules whose meaning may depend on the PostgreSQL server version. Kept as
#: a documented set so the report can name them even when the version is
#: unknown.
VERSION_SENSITIVE_RULES = MappingProxyType({
    "add_column_rewrite_possible": "PG11+ constant default",
    "type_change_rewrite_possible": "PG11+ metadata-only cases",
    "set_not_null_scan_possible": "PG12+ scan avoidance",
    "reindex_concurrent_available": "PG12+",
})


def evaluate(record):
    """Return the rule signals for one operation record."""

    signals = []

    def add(rule, detail):
        signals.append(RuleSignal(
            rule=rule,
            operation_kind=record.kind,
            target=record.target,
            statement_index=(
                record.evidence.statement_index
                if record.evidence is not None else -1
            ),
            detail=detail,
        ))

    kind = record.kind

    if kind in _DESTRUCTIVE_KINDS or record.has(
        OperationCategory.DESTRUCTIVE
    ):
        add("declared_removal", "object or data removal is declared")

    if kind == OperationKind.UPDATE and _affects_all(record):
        add("update_without_where", "UPDATE declares no WHERE clause")

    if kind == OperationKind.DELETE and _affects_all(record):
        add("delete_without_where", "DELETE declares no WHERE clause")

    if kind == OperationKind.TRUNCATE:
        add("truncate_table", "TRUNCATE empties the table")

    if kind in _TYPE_CHANGE_KINDS:
        add("type_change", "declared column type changes")
        add(
            "type_change_rewrite_possible",
            "conversion and rewrite are not verified",
        )

    if kind in _RENAME_KINDS:
        add("object_renamed", "dependent references may break")

    if kind in _NULLABILITY_KINDS:
        add("nullability_change", "column nullability is redefined")

    if kind in _DEFAULT_KINDS:
        add("default_change", "column default is redefined")

    if kind in _CONSTRAINT_KINDS:
        add("constraint_change", "constraint definition changes")

    if record.has(OperationCategory.CONSTRAINT) and any(
        item == "not_valid_deferred_validation"
        for item in record.unknowns
    ):
        add(
            "constraint_not_valid",
            "existing rows are not validated until VALIDATE",
        )

    if record.has(OperationCategory.INDEX):
        add("index_change", "index structure changes")

    if kind in _SECURITY_KINDS:
        add("security_change", "declared security configuration changes")

    if _transaction_incompatible(record):
        add(
            "transaction_incompatible",
            "operation cannot run inside a transaction block",
        )

    if any(
        item == "conditional_on_expression" for item in record.potential_effects
    ):
        add(
            "conditional_operation",
            "effect depends on a predicate that is not evaluated",
        )

    if record.unknowns:
        add(
            "effect_depends_on_unknowns",
            "declared effect depends on unverified information",
        )

    return tuple(signals)


def _affects_all(record):
    return any(
        item == "affects_all_rows_declared"
        for item in record.potential_effects
    )


def _transaction_incompatible(record):
    if record.kind == OperationKind.VACUUM:
        return True

    return any(
        "concurrent_requires_outside_transaction" in item
        for item in record.unknowns
    )


__all__ = [
    "VERSION_SENSITIVE_RULES",
    "RuleSignal",
    "evaluate",
]
