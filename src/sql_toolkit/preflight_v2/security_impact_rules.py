"""Correlation rules for Security Impact Intelligence (Core 07).

Every function here *correlates* facts that already exist — Motor 03
diagnostics, Core 02 operations and, when supplied, Core 01/03/05/06
reports. None of them re-analyzes SQL, re-implements a security check or
manufactures a vulnerability. When a correlation cannot be established the
result is an explicit ``INCONCLUSIVE`` finding, never silence.
"""

from dataclasses import dataclass

from ..security_v2.change_model import ChangeDirection
from ..security_v2.diagnostic_model import DiagnosticEntry
from .operation_model import OperationKind, TransactionContext
from .security_impact_catalog import LIMITATIONS, get_rule
from .security_impact_model import (
    SecurityImpactDirection,
    SecurityImpactKnowledge,
)

#: Motor 03 change direction -> Core 07 direction.
_CHANGE_DIRECTIONS = {
    ChangeDirection.POTENTIAL_WEAKENING: (
        SecurityImpactDirection.POTENTIAL_WEAKENING
    ),
    ChangeDirection.POTENTIAL_STRENGTHENING: (
        SecurityImpactDirection.POTENTIAL_STRENGTHENING
    ),
    ChangeDirection.REVIEW_REQUIRED: (
        SecurityImpactDirection.REVIEW_REQUIRED
    ),
}

#: Motor 03 change rule -> Core 07 correlation rule for non-RLS statements.
_CHANGE_CORRELATION = {
    "SEC-CHANGE-004": "SECIMPACT-POLICY-103",
    "SEC-CHANGE-005": "SECIMPACT-POLICY-104",
    "SEC-CHANGE-006": "SECIMPACT-POLICY-102",
    "SEC-CHANGE-007": "SECIMPACT-POLICY-102",
    "SEC-CHANGE-008": "SECIMPACT-POLICY-102",
    "SEC-CHANGE-009": "SECIMPACT-POLICY-102",
    "SEC-CHANGE-010": "SECIMPACT-AUTH-105",
    "SEC-CHANGE-011": "SECIMPACT-AUTH-105",
    "SEC-CHANGE-012": "SECIMPACT-AUTH-105",
    "SEC-CHANGE-013": "SECIMPACT-AUTH-104",
    "SEC-CHANGE-014": "SECIMPACT-AUTH-103",
    "SEC-CHANGE-015": "SECIMPACT-AUTH-101",
    "SEC-CHANGE-016": "SECIMPACT-AUTH-102",
    "SEC-CHANGE-017": "SECIMPACT-FUNCTION-101",
    "SEC-CHANGE-018": "SECIMPACT-FUNCTION-102",
    "SEC-CHANGE-019": "SECIMPACT-VIEW-101",
    "SEC-CHANGE-020": "SECIMPACT-VIEW-101",
    "SEC-CHANGE-021": "SECIMPACT-FUNCTION-104",
}

#: Operations that carry a declared security contract of their own.
SECURITY_OPERATIONS = frozenset({
    OperationKind.ENABLE_RLS,
    OperationKind.DISABLE_RLS,
    OperationKind.FORCE_RLS,
    OperationKind.NO_FORCE_RLS,
    OperationKind.CREATE_POLICY,
    OperationKind.ALTER_POLICY,
    OperationKind.DROP_POLICY,
    OperationKind.GRANT,
    OperationKind.REVOKE,
})

#: Structural changes that only matter here when they touch an object that
#: already carried a declared security contract.
_STRUCTURAL_SECURITY_KINDS = frozenset({
    OperationKind.DROP_TABLE,
    OperationKind.DROP_COLUMN,
    OperationKind.ALTER_COLUMN_TYPE,
    OperationKind.RENAME_OBJECT,
    OperationKind.RENAME_COLUMN,
    OperationKind.DROP_CONSTRAINT,
    OperationKind.DROP_NOT_NULL,
})


@dataclass(frozen=True, slots=True)
class Correlation:
    """One correlated conclusion, before budgeting and evidence assembly."""

    rule_id: str
    direction: SecurityImpactDirection
    knowledge: SecurityImpactKnowledge
    subject: str
    message: str
    motor03_rule: str | None = None
    motor03_severity: str | None = None
    conditions: tuple[str, ...] = ()
    limitations: tuple[str, ...] = LIMITATIONS
    dependencies: tuple[str, ...] = ()
    motor03_evidence: tuple[DiagnosticEntry, ...] = ()


def _limitations(rule_id):
    rule = get_rule(rule_id)

    if rule is None:
        raise ValueError(f"Unknown security impact rule: {rule_id}")

    return rule.limitations


def _correlation(rule_id, direction, knowledge, subject, message, **kwargs):
    return Correlation(
        rule_id=rule_id,
        direction=direction,
        knowledge=knowledge,
        subject=subject,
        message=message,
        limitations=_limitations(rule_id),
        **kwargs,
    )


# ---------------------------------------------------------------------------
# indexes over a Motor 03 snapshot
# ---------------------------------------------------------------------------

def location_index(entries):
    """Map every evidence location to the entries declared there."""

    index = {}

    for entry in entries:
        for evidence in entry.finding.evidence:
            key = (evidence.file, evidence.line, evidence.column)
            index.setdefault(key, []).append(entry)

    return {
        key: tuple(sorted(items, key=_entry_order))
        for key, items in index.items()
    }


def _entry_order(entry):
    # A declared *change* is the most specific statement-level fact, so it
    # sorts first; then observations, deterministically by rule id.
    return (
        0 if str(entry.source) == "change" else 1,
        entry.finding.rule_id,
        entry.finding.message,
    )


def entries_at(index, operation):
    evidence = operation.evidence

    if evidence is None:
        return ()

    return index.get(
        (evidence.file, evidence.line, evidence.column), ()
    )


def change_at(index, operation):
    """The declaration-level Motor 03 change for ``operation``, if any."""

    for entry in entries_at(index, operation):
        if str(entry.source) == "change":
            return entry

    return None


def security_relations(entries):
    """Relations with a declared security state, from Motor 03 entries."""

    relations = {}

    for entry in entries:
        finding = entry.finding
        identity = finding.identity

        if identity.kind != "table" or not identity.schema:
            continue

        key = (identity.schema, identity.name)

        relations.setdefault(key, set()).add(finding.rule_id)

    return {key: tuple(sorted(value)) for key, value in relations.items()}


def security_objects(entries):
    """Functions and views with declared security options."""

    objects = {}

    for entry in entries:
        finding = entry.finding
        identity = finding.identity

        if identity.kind not in (
            "function", "view", "materialized_view"
        ):
            continue

        if not identity.schema:
            continue

        key = (identity.kind, identity.schema, identity.name)

        objects.setdefault(key, set()).add(finding.rule_id)

    return {key: tuple(sorted(value)) for key, value in objects.items()}


# ---------------------------------------------------------------------------
# correlation for one candidate operation
# ---------------------------------------------------------------------------

def operation_subject(operation, entry=None):
    """The subject of a correlation.

    A Motor 03 change names the object it changed, which is more precise
    than a Core 02 target for statements such as ``GRANT`` whose target the
    classifier does not resolve.
    """

    if entry is not None:
        identity = entry.finding.identity

        if identity.schema:
            return f"{identity.kind}:{identity.schema}.{identity.name}"

        return f"{identity.kind}:{identity.name}"

    return (
        operation.target
        or operation.target_identity
        or operation.ast_type
    )


def correlate(
    operation,
    *,
    proposed_index,
    historical_relations,
    historical_objects,
    integrity=None,
    impact=None,
    lock=None,
    context=None,
):
    """Yield :class:`Correlation` values for one candidate operation."""

    yield from _declare_correlations(
        operation, proposed_index, context
    )

    yield from _object_declaration_correlations(
        operation, proposed_index
    )

    yield from _structural_correlations(
        operation, historical_relations, historical_objects, impact
    )

    yield from _integrity_correlations(operation, integrity)

    yield from _transaction_correlations(operation, lock)


#: Core 02 classifies these declarations as ``OTHER_DDL`` without a target,
#: so the declared object is recovered from the Motor 03 diagnostic that the
#: same statement produced.
_OBJECT_DECLARATIONS = frozenset({
    "CreateFunctionStmt",
    "ViewStmt",
    "CreateTableAsStmt",
})

#: Dropped-object security rule per object kind.
_DROP_OBJECT_RULE = {
    "function": "SECIMPACT-FUNCTION-103",
    "view": "SECIMPACT-VIEW-102",
    "materialized_view": "SECIMPACT-VIEW-102",
}

_OBJECT_RULES = {
    "SEC-FUNC-001": "SECIMPACT-FUNCTION-101",
    "SEC-FUNC-002": "SECIMPACT-FUNCTION-102",
    # SEC-FUNC-003 records an *explicit* search_path that still needs a
    # trust review; that is not the "no explicit path" condition of 102.
    "SEC-FUNC-003": "SECIMPACT-FUNCTION-104",
    "SEC-VIEW-001": "SECIMPACT-VIEW-101",
    "SEC-VIEW-002": "SECIMPACT-VIEW-101",
    "SEC-CHANGE-017": "SECIMPACT-FUNCTION-101",
    "SEC-CHANGE-018": "SECIMPACT-FUNCTION-102",
    "SEC-CHANGE-021": "SECIMPACT-FUNCTION-104",
    "SEC-CHANGE-019": "SECIMPACT-VIEW-101",
    "SEC-CHANGE-020": "SECIMPACT-VIEW-101",
}


def _object_declaration_correlations(operation, proposed_index):
    if operation.kind is OperationKind.OTHER_DDL:
        if operation.ast_type not in _OBJECT_DECLARATIONS:
            return

    elif operation.kind is not OperationKind.UNRECOGNIZED:
        return

    entries = entries_at(proposed_index, operation)

    mapped = {}

    for entry in entries:
        rule_id = _OBJECT_RULES.get(entry.finding.rule_id)

        if rule_id is None:
            continue

        mapped.setdefault(rule_id, []).append(entry)

    for rule_id in sorted(mapped):
        group = tuple(mapped[rule_id])

        reference = group[0]

        yield _correlation(
            rule_id,
            _CHANGE_DIRECTIONS.get(
                reference.direction,
                SecurityImpactDirection.REVIEW_REQUIRED,
            ),
            SecurityImpactKnowledge.KNOWN,
            operation_subject(operation, reference),
            (
                f"{reference.finding.message} (Motor 03 "
                f"{reference.finding.rule_id})"
            ),
            motor03_rule=reference.finding.rule_id,
            motor03_severity=str(reference.finding.severity),
            conditions=(
                f"operation:{operation.kind}",
                f"ast:{operation.ast_type}",
            ),
            motor03_evidence=group,
        )


def _declare_correlations(operation, proposed_index, context):
    kind = operation.kind
    entry = change_at(proposed_index, operation)

    declared = {
        OperationKind.ENABLE_RLS: (
            "SECIMPACT-RLS-101",
            SecurityImpactDirection.POTENTIAL_STRENGTHENING,
            "Row level security is declared enabled.",
        ),
        OperationKind.DISABLE_RLS: (
            "SECIMPACT-RLS-102",
            SecurityImpactDirection.POTENTIAL_WEAKENING,
            "Row level security is declared disabled.",
        ),
        OperationKind.FORCE_RLS: (
            "SECIMPACT-RLS-103",
            SecurityImpactDirection.POTENTIAL_STRENGTHENING,
            "Forced row level security is declared.",
        ),
        OperationKind.NO_FORCE_RLS: (
            "SECIMPACT-RLS-104",
            SecurityImpactDirection.POTENTIAL_WEAKENING,
            "Forced row level security is declared removed.",
        ),
        OperationKind.CREATE_POLICY: (
            "SECIMPACT-POLICY-101",
            SecurityImpactDirection.REVIEW_REQUIRED,
            "A policy is declared.",
        ),
        OperationKind.ALTER_POLICY: (
            "SECIMPACT-POLICY-102",
            SecurityImpactDirection.REVIEW_REQUIRED,
            "A policy declaration is altered.",
        ),
        OperationKind.DROP_POLICY: (
            "SECIMPACT-POLICY-104",
            SecurityImpactDirection.REVIEW_REQUIRED,
            "A policy is declared removed.",
        ),
        OperationKind.GRANT: (
            None,
            SecurityImpactDirection.REVIEW_REQUIRED,
            "A privilege grant is declared.",
        ),
        OperationKind.REVOKE: (
            None,
            SecurityImpactDirection.REVIEW_REQUIRED,
            "A privilege revocation is declared.",
        ),
    }

    if kind not in declared:
        # Core 02 did not classify the statement as a security operation,
        # but Motor 03 may still have observed a declared security change
        # there. That is a correlation, not a duplicate: the finding names
        # both the Motor 03 rule and the Core 02 operation.
        if entry is not None and str(entry.source) == "change":
            mapped = _CHANGE_CORRELATION.get(entry.finding.rule_id)

            if mapped is not None:
                yield _correlation(
                    mapped,
                    _CHANGE_DIRECTIONS.get(
                        entry.direction,
                        SecurityImpactDirection.REVIEW_REQUIRED,
                    ),
                    SecurityImpactKnowledge.KNOWN,
                    operation_subject(operation, entry),
                    entry.finding.message,
                    motor03_rule=entry.finding.rule_id,
                    motor03_severity=str(entry.finding.severity),
                    conditions=(
                        f"operation:{kind}",
                        "declared_change",
                        "core02_kind_unclassified",
                    ),
                    motor03_evidence=entries_at(
                        proposed_index, operation
                    ),
                )

                if context is not None and context.is_supabase:
                    yield from _supabase_correlations(
                        operation,
                        context,
                        _CHANGE_DIRECTIONS.get(
                            entry.direction,
                            SecurityImpactDirection.REVIEW_REQUIRED,
                        ),
                    )

        return

    rule_id, direction, message = declared[kind]

    if entry is not None and str(entry.source) == "change":
        mapped = _CHANGE_CORRELATION.get(entry.finding.rule_id)

        rule_id = mapped or rule_id

        direction = _CHANGE_DIRECTIONS.get(
            entry.direction, direction
        )

        message = f"{message} {entry.finding.message}"

    if rule_id is None:
        # GRANT/REVOKE with no Motor 03 change at this statement: the
        # statement was declared but its privilege effect was not
        # established by Motor 03.
        yield _correlation(
            "SECIMPACT-AUTH-103" if kind is OperationKind.REVOKE
            else "SECIMPACT-AUTH-102",
            SecurityImpactDirection.UNKNOWN,
            SecurityImpactKnowledge.INCONCLUSIVE,
            operation_subject(operation),
            (
                "A privilege change is declared, but Motor 03 produced no "
                "change diagnostic for this statement."
            ),
            conditions=(
                "motor03_change_absent",
                f"operation:{kind}",
            ),
            motor03_evidence=entries_at(proposed_index, operation),
        )
        return

    yield _correlation(
        rule_id,
        direction,
        SecurityImpactKnowledge.KNOWN,
        operation_subject(operation, entry),
        message,
        motor03_rule=(
            None if entry is None else entry.finding.rule_id
        ),
        motor03_severity=(
            None if entry is None else str(entry.finding.severity)
        ),
        conditions=(
            f"operation:{kind}",
            "declared_change",
        ),
        dependencies=(
            ()
            if operation.target is None
            else (operation.target,)
        ),
        motor03_evidence=entries_at(proposed_index, operation),
    )

    if context is not None and context.is_supabase:
        yield from _supabase_correlations(
            operation, context, direction
        )


def _supabase_correlations(operation, context, direction):
    target = operation.target or operation.target_identity

    if not target or "." not in target:
        return

    schema, _, table = target.partition(".")

    exposed = context.schema_exposed(schema)

    if exposed is True:
        yield _correlation(
            "SECIMPACT-SUPABASE-101",
            direction,
            SecurityImpactKnowledge.INFERRED,
            target,
            (
                "The changed relation is declared in a schema the supplied "
                "Supabase context exposes to its API."
            ),
            conditions=("supabase_context_supplied", "schema_exposed"),
            dependencies=(table,),
        )

    elif exposed is None:
        yield _correlation(
            "SECIMPACT-SUPABASE-101",
            direction,
            SecurityImpactKnowledge.INCONCLUSIVE,
            target,
            (
                "Supabase API exposure of this schema is declared unknown; "
                "effective exposure is not claimed."
            ),
            conditions=("supabase_context_supplied", "exposure_unknown"),
            dependencies=(table,),
        )


def _structural_correlations(operation, relations, objects, impact):
    kind = operation.kind

    if kind == OperationKind.DROP_TABLE and operation.target is not None:
        key = _relation_key(operation.target)

        if key is not None and key in relations:
            yield _correlation(
                "SECIMPACT-STRUCTURAL-001",
                SecurityImpactDirection.SECURITY_CONTRACT_CHANGED,
                SecurityImpactKnowledge.KNOWN,
                operation.target,
                (
                    "The dropped relation carried declared security "
                    "declarations."
                ),
                conditions=("drop_table", "declared_security_state"),
                dependencies=relations[key],
            )

    elif kind in (
        OperationKind.DROP_COLUMN, OperationKind.ALTER_COLUMN_TYPE
    ):
        relation = _relation_of_column(operation.target)

        if relation is not None and relation in relations:
            rule_id = (
                "SECIMPACT-STRUCTURAL-002"
                if kind == OperationKind.DROP_COLUMN
                else "SECIMPACT-STRUCTURAL-003"
            )

            yield _correlation(
                rule_id,
                SecurityImpactDirection.SECURITY_CONTRACT_CHANGED,
                SecurityImpactKnowledge.INCONCLUSIVE,
                operation.target,
                (
                    "The column change touches a relation with declared "
                    "policies; policy expression validity is not evaluated."
                ),
                conditions=(
                    f"operation:{kind}",
                    "policies_declared",
                    "column_level_evidence_insufficient",
                ),
                dependencies=relations[relation],
            )

    elif kind in (OperationKind.RENAME_OBJECT, OperationKind.RENAME_COLUMN):
        target = (
            operation.target_identity or operation.target
        )

        key = None if target is None else _relation_key(target)

        if key is not None and key in relations:
            yield _correlation(
                "SECIMPACT-STRUCTURAL-004",
                SecurityImpactDirection.SECURITY_CONTRACT_CHANGED,
                SecurityImpactKnowledge.KNOWN,
                target,
                (
                    "A rename touches a relation that carried declared "
                    "security state."
                ),
                conditions=("rename", "declared_security_state"),
                dependencies=relations[key],
            )

    elif operation.ast_type == "DropStmt" and operation.target:
        for (object_kind, schema, name), declared_rules in objects.items():
            if operation.target in (
                f"{schema}.{name}", f"{schema}.{name}()", name
            ):
                yield _correlation(
                    _DROP_OBJECT_RULE[object_kind],
                    SecurityImpactDirection.SECURITY_CONTRACT_CHANGED,
                    SecurityImpactKnowledge.KNOWN,
                    f"{object_kind}:{schema}.{name}",
                    (
                        "The dropped object carried declared security "
                        "options."
                    ),
                    conditions=("drop_declared_object", object_kind),
                    dependencies=declared_rules,
                )

    elif (
        operation.ast_type == "DropStmt"
        and operation.target is None
        and operation.kind in (
            OperationKind.OTHER_DDL,
            OperationKind.UNRECOGNIZED,
        )
    ):
        # Core 02 does not resolve the identity of a dropped function. If
        # the analyzed text declares any function with security options,
        # the drop may remove one of them; that is recorded as an
        # inconclusive structural change rather than skipped.
        functions = tuple(
            f"{schema}.{name}"
            for (object_kind, schema, name) in sorted(objects)
            if object_kind == "function"
        )

        if functions:
            yield _correlation(
                _DROP_OBJECT_RULE["function"],
                SecurityImpactDirection.SECURITY_CONTRACT_CHANGED,
                SecurityImpactKnowledge.INCONCLUSIVE,
                "function:unresolved",
                (
                    "A function drop is declared and the text also declares "
                    "functions with security options; the dropped function's "
                    "identity is not resolved."
                ),
                conditions=(
                    "drop_declared_object",
                    "dropped_function_identity_unresolved",
                ),
                dependencies=functions[:16],
            )

    if impact is not None and operation.evidence is not None:
        statement_index = operation.evidence.statement_index

        for item in getattr(impact, "impacts", ()):
            if item.statement_index != statement_index:
                continue

            if not (item.direct or item.transitive):
                continue

            dependencies = tuple(
                sorted({
                    relationship.identity
                    for relationship in (*item.direct, *item.transitive)
                })
            )

            yield _correlation(
                "SECIMPACT-STRUCTURAL-006",
                SecurityImpactDirection.REVIEW_REQUIRED,
                SecurityImpactKnowledge.INFERRED,
                operation_subject(operation),
                (
                    "Core 03 reported declared dependents of this target; "
                    "breakage is not asserted."
                ),
                conditions=("declared_dependency",),
                dependencies=dependencies[:16],
            )

            break


def _integrity_correlations(operation, integrity):
    kind = operation.kind

    if kind == OperationKind.DROP_NOT_NULL:
        yield _correlation(
            "SECIMPACT-INTEGRITY-003",
            SecurityImpactDirection.SECURITY_CONTRACT_CHANGED,
            SecurityImpactKnowledge.KNOWN,
            operation_subject(operation),
            (
                "A NOT NULL restriction is declared removed; this is not an "
                "authorization boundary."
            ),
            conditions=("drop_not_null",),
            dependencies=(
                ()
                if operation.target is None
                else (operation.target,)
            ),
        )
        return

    if kind != OperationKind.DROP_CONSTRAINT or integrity is None:
        return

    key = (
        None
        if operation.target is None
        else _relation_key(operation.target)
    )

    if key is None:
        return

    # Core 05's *findings* record what the declared history contained, so a
    # constraint that the candidate removed is still visible here. Active
    # constraint state alone would hide exactly the removal under analysis.
    declared = tuple(
        item for item in getattr(integrity, "findings", ())
        if isinstance(item.target, str)
        and _relation_key(item.target) == key
        and item.rule_id in (
            "INT-FK-DECLARED",
            "INT-UNIQUE-DECLARED",
            "INT-PK-DECLARED",
            "INT-NULL-DECLARED",
        )
    )

    active = tuple(
        item for item in getattr(integrity, "constraints", ())
        if (item.schema, item.table) == key
    )

    declared_rules = {item.rule_id for item in declared}

    if "INT-FK-DECLARED" in declared_rules:
        yield _correlation(
            "SECIMPACT-INTEGRITY-001",
            SecurityImpactDirection.SECURITY_CONTRACT_CHANGED,
            SecurityImpactKnowledge.INCONCLUSIVE,
            operation.target,
            (
                "A constraint on a relation with declared foreign keys is "
                "removed; which constraint is removed is not established, "
                "and a foreign key is not an authorization boundary."
            ),
            conditions=("drop_constraint", "foreign_key_declared"),
            dependencies=_constraint_labels(active),
        )

    if declared_rules & {"INT-UNIQUE-DECLARED", "INT-PK-DECLARED"}:
        yield _correlation(
            "SECIMPACT-INTEGRITY-002",
            SecurityImpactDirection.SECURITY_CONTRACT_CHANGED,
            SecurityImpactKnowledge.INCONCLUSIVE,
            operation.target,
            (
                "A constraint on a relation with a declared unique or "
                "primary key is removed; uniqueness is not tenant isolation."
            ),
            conditions=("drop_constraint", "unique_declared"),
            dependencies=_constraint_labels(active),
        )


def _constraint_labels(constraints):
    return tuple(
        sorted(
            (
                f"{item.schema}.{item.table}."
                f"{item.name or '<unnamed>'}:{item.kind}"
            )
            for item in constraints
        )
    )[:16]


def _transaction_correlations(operation, lock):
    kind = operation.kind

    declared_security = (
        kind in SECURITY_OPERATIONS
        or "security" in {
            str(category) for category in operation.categories
        }
    )

    structurally_security_relevant = kind in _STRUCTURAL_SECURITY_KINDS

    if not (declared_security or structurally_security_relevant):
        return

    if declared_security and (
        operation.transaction == TransactionContext.INSIDE_BLOCK
    ):
        yield _correlation(
            "SECIMPACT-TRANSACTION-001",
            SecurityImpactDirection.REVIEW_REQUIRED,
            SecurityImpactKnowledge.KNOWN,
            operation_subject(operation),
            (
                "The security-related change is declared inside a "
                "transaction block; the intermediate state is not observed."
            ),
            conditions=("inside_declared_block",),
        )

    elif (
        declared_security
        and operation.transaction == TransactionContext.UNKNOWN
        and kind
        in (
            OperationKind.ENABLE_RLS,
            OperationKind.DISABLE_RLS,
            OperationKind.FORCE_RLS,
            OperationKind.NO_FORCE_RLS,
            OperationKind.CREATE_POLICY,
            OperationKind.ALTER_POLICY,
            OperationKind.DROP_POLICY,
        )
    ):
        # A privilege grant or revocation names its own declared target; an
        # RLS/policy change alters how existing rows are filtered, so an
        # unknown execution context is worth recording there.
        yield _correlation(
            "SECIMPACT-TRANSACTION-003",
            SecurityImpactDirection.UNKNOWN,
            SecurityImpactKnowledge.UNKNOWN,
            operation_subject(operation),
            (
                "The execution context of this security-related change is "
                "unknown; the absence of BEGIN proves nothing."
            ),
            conditions=("transaction_context_unknown",),
        )

    if lock is None:
        return

    statement_index = (
        -1
        if operation.evidence is None
        else operation.evidence.statement_index
    )

    for item in getattr(lock, "operations", ()):
        if item.statement_index != statement_index:
            continue

        if not item.requirements and not item.signals:
            continue

        yield _correlation(
            "SECIMPACT-TRANSACTION-002",
            SecurityImpactDirection.REVIEW_REQUIRED,
            SecurityImpactKnowledge.INFERRED,
            operation_subject(operation),
            (
                "Core 06 reported declared lock requirements for this "
                "security-related change; a lock is not an incident."
            ),
            conditions=("lock_requirements_declared",),
            dependencies=tuple(
                sorted({
                    requirement.target
                    for requirement in item.requirements
                })
            )[:16],
        )

        break


def _relation_key(qualified):
    if not isinstance(qualified, str) or "." not in qualified:
        return None

    schema, _, name = qualified.partition(".")

    if not schema or not name:
        return None

    return (schema, name)


def _relation_of_column(qualified):
    if not isinstance(qualified, str):
        return None

    parts = qualified.split(".")

    if len(parts) < 3:
        return None

    return (".".join(parts[:-2]), parts[-2])


__all__ = [
    "SECURITY_OPERATIONS",
    "Correlation",
    "change_at",
    "correlate",
    "entries_at",
    "location_index",
    "operation_subject",
    "security_objects",
    "security_relations",
]
