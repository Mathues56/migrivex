"""Operation Intelligence engine.

Classifies every statement of a migration set, tracks declared transaction
context explicitly, applies version-gated notes only when a server version
is supplied, and optionally enriches ``ALTER COLUMN TYPE`` operations with
the historical declared type from the Core 01 state. Enrichment never
invents a type: if the prior state is unknown, the unknown is kept.

Nothing here executes SQL or asserts an effect on a live database.
"""

from dataclasses import dataclass, replace

from pglast import parse_sql
from pglast.parser import ParseError

from ..source_location import SourceLocator
from .ast_adapter import MAX_PARSER_INPUT_BYTES
from .limits import MigrationLimits, build_budget
from .operation_classifier import (
    classify_statement,
    is_block_close,
    is_block_open,
)
from .operation_model import (
    OperationEvidence,
    OperationKind,
    OperationReport,
    TransactionContext,
)


def _bomless(source):
    return source[1:] if source.startswith("﻿") else source


@dataclass(frozen=True, slots=True)
class _TransactionState:
    inside: TransactionContext = TransactionContext.UNKNOWN


class OperationEngine:
    """Classify operations across an ordered migration set."""

    def __init__(self, limits=None):
        self.limits = MigrationLimits() if limits is None else limits

        if not isinstance(self.limits, MigrationLimits):
            raise TypeError("MigrationLimits required")

    # -- public API -----------------------------------------------------

    def analyze(self, migrations, *, postgres_version=None, state=None):
        """Classify ``migrations`` (an ordered ``(filename, source)`` list).

        ``postgres_version`` is an integer server version (for example
        ``150000``) or ``None``. When ``None``, version-gated notes are
        withheld. ``state`` is an optional Core 01 :class:`SchemaState` used
        to attach the previously declared type to type-changing operations.
        """

        migrations = _normalize(migrations)
        budget = build_budget(self.limits)

        _validate_version(postgres_version)

        operations = []
        reasons = set()
        parse_failed = False
        seen = 0
        transaction = TransactionContext.UNKNOWN
        seen_names = set()

        for filename, source in migrations:

            if filename in seen_names:
                reasons.add("duplicate_migration_filename")
                break

            seen_names.add(filename)

            if not budget.reserve("files"):
                reasons.add("file_limit")
                break

            if not isinstance(source, str):
                reasons.add("invalid_source")
                break

            text = _bomless(source)

            if len(text) > MAX_PARSER_INPUT_BYTES:
                reasons.add("parser_input_limit")
                break

            try:
                statements = parse_sql(text)
            except ParseError:
                parse_failed = True
                reasons.add("parse_error")
                break

            locator = SourceLocator(text)

            for raw in statements:

                if not budget.reserve_many(declarations=1, work=1):
                    if budget.remaining("declarations") < 1:
                        reasons.add("declaration_limit")
                    else:
                        reasons.add("work_limit")
                    break

                evidence = _evidence(
                    filename, raw, locator, seen, budget
                )

                if evidence is None:
                    reasons.add("evidence_limit")
                    break

                stmt = raw.stmt
                kind_name = _enum_name(getattr(stmt, "kind", None))

                context = _statement_context(
                    kind_name, transaction
                )

                records = classify_statement(
                    stmt, evidence,
                    postgres_version=postgres_version,
                    transaction=context,
                )

                for record in records:
                    # Reserve per classified operation, plus one target when
                    # the operation names one. Reserved before the record is
                    # added, so a limit never yields a partial result set.
                    reservations = {"operations": 1}

                    if record.target is not None:
                        reservations["targets"] = 1

                    if not budget.reserve_many(**reservations):
                        if budget.remaining("operations") < 1:
                            reasons.add("operations_limit")
                        else:
                            reasons.add("targets_limit")
                        break

                    enriched = self._enrich(record, state, budget)

                    if enriched is None:
                        reasons.add("operations_limit")
                        break

                    operations.append(enriched)
                    seen += 1

                transaction = _advance_transaction(
                    kind_name, transaction
                )

        if not operations and not reasons:
            reasons.add("no_operations")

        return OperationReport(
            operations=tuple(operations),
            parse_failed=parse_failed,
            statements_seen=seen,
            reasons=tuple(sorted(reasons)),
            complete=not reasons,
            resources=budget.snapshot(),
        )

    # -- enrichment -----------------------------------------------------

    def _enrich(self, record, state, budget):
        """Attach the previously declared type when it is known."""

        if record.kind != OperationKind.ALTER_COLUMN_TYPE or state is None:
            return record

        column_type, known, reason = _previous_type(
            state, record.target
        )

        if not known:
            return replace(
                record,
                unknowns=(*record.unknowns, reason),
            )

        return replace(
            record,
            declared_changes=(*record.declared_changes, f"previous_declared_type:{column_type}"),
        )


def annotation_for_type_change(record, state):
    """Public helper: describe a type change without assuming success."""

    previous, known, reason = _previous_type(state, record.target)

    return {
        "target": record.target,
        "previous_declared_type": previous if known else None,
        "prior_state_known": known,
        "prior_state_reason": None if known else reason,
        "structural_change": "identified",
        "conversion_compatibility": "not_verified",
        "table_rewrite": "not_verified",
        "effective_database_state": "not_verified",
    }


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _normalize(migrations):
    if migrations is None:
        return ()

    normalized = []

    for item in migrations:
        if not isinstance(item, tuple) or len(item) != 2:
            raise ValueError("Migrations must be (filename, source)")

        filename, source = item

        if not isinstance(filename, str) or not filename:
            raise ValueError("Migration filename required")

        normalized.append((filename, source))

    return tuple(normalized)


def _validate_version(version):
    if version is None:
        return

    if type(version) is not int or version < 100000:
        raise ValueError("Invalid postgres version")


def _evidence(filename, raw, locator, index, budget):
    if not budget.reserve("evidence"):
        return None

    location = locator.for_statement(raw)

    return OperationEvidence(
        file=filename,
        line=location["line"],
        column=location["column"],
        offset=location["offset"],
        statement_type=type(raw.stmt).__name__,
        statement_index=index,
    )


def _enum_name(value):
    return getattr(value, "name", None)


def _statement_context(kind_name, current):
    """The declared transaction context in effect for a statement.

    Unknown until the text itself proves otherwise: a ``BEGIN`` is outside
    any block it opens, and nothing assumes an external runner's wrapping.
    """

    if (
        kind_name is not None
        and is_block_open(kind_name)
        and current == TransactionContext.UNKNOWN
    ):
        return TransactionContext.OUTSIDE_BLOCK

    return current


def _advance_transaction(kind_name, current):
    if is_block_open(kind_name):
        return TransactionContext.INSIDE_BLOCK

    if is_block_close(kind_name):
        return TransactionContext.OUTSIDE_BLOCK

    return current


def _previous_type(state, target):
    """Look up the previously declared type of ``target`` in Core 01 state.

    ``target`` is ``schema.table.column`` (or ``table.column``). Returns
    ``(type_label, known, reason)``. Never invents a type: anything not
    found in the analyzed history is reported as unknown.
    """

    if not target:
        return None, False, "previous_state_target_unqualified"

    parts = target.split(".")

    if len(parts) < 2:
        return None, False, "previous_state_target_unqualified"

    column = parts[-1]
    table = parts[-2]
    schema = ".".join(parts[:-2]) if len(parts) > 2 else None

    if schema is None:
        return None, False, "previous_state_schema_not_stated"

    from .model import ObjectIdentity

    table_state = state.table(
        ObjectIdentity(kind="table", schema=schema, name=table)
    )

    if table_state is None or not table_state.active:
        return None, False, "previous_state_object_unknown"

    column_state = table_state.column(column)

    if column_state is None:
        return None, False, "previous_state_column_unknown"

    if column_state.type is None:
        return None, False, "previous_state_type_unknown"

    return column_state.type.label(), True, None


__all__ = [
    "OperationEngine",
    "annotation_for_type_change",
]
