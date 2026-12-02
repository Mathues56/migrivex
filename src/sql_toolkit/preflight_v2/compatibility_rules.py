"""Apply compatibility rules to one classified operation.

Each function here takes the current operation, the previous declared state
of its target (from Core 01, already advanced to this operation's position),
the relevant impact results (from Core 03) and the PostgreSQL version
context, and returns findings. Nothing is executed or evaluated; unknowns are
propagated, never filled in by assumption.
"""

from .compatibility_catalog import get_rule
from .compatibility_model import (
    CompatibilityDimension,
    CompatibilityEvidence,
    CompatibilityFinding,
    CompatibilityKnowledge,
    CompatibilityStatus,
)
from .operation_model import OperationKind
from .type_compatibility import compare_types

D_ = CompatibilityDimension


def _finding(rule_id, *, operation, dimension, status, knowledge,
             message, conditions=(), limitations=(), evidence=(),
             type_compatibility=None):
    rule = get_rule(rule_id)

    if rule is None:
        raise ValueError(f"Unknown rule: {rule_id}")

    merged_limits = tuple(limitations) or rule.limitations

    return CompatibilityFinding(
        rule_id=rule_id,
        dimension=dimension,
        status=status,
        knowledge=knowledge,
        operation_kind=str(operation.kind),
        target=operation.target,
        statement_index=(
            operation.evidence.statement_index
            if operation.evidence is not None else -1
        ),
        message=message,
        conditions=tuple(conditions),
        limitations=merged_limits,
        evidence=tuple(evidence),
        type_compatibility=type_compatibility,
    )


def _operation_evidence(operation, origin="candidate"):
    evidence = operation.evidence

    if evidence is None:
        return ()

    return (
        CompatibilityEvidence(
            file=evidence.file,
            line=evidence.line,
            column=evidence.column,
            statement_kind=evidence.statement_type,
            origin=origin,
        ),
    )


def _prior_evidence(column_state):
    evidence = getattr(column_state, "evidence", None) if column_state else None

    if evidence is None:
        return ()

    line = getattr(evidence, "line", None)
    column = getattr(evidence, "column", None)

    if not line or not column:
        return ()

    return (
        CompatibilityEvidence(
            file=getattr(evidence, "file", "?"),
            line=line,
            column=column,
            statement_kind=getattr(evidence, "statement_type", None),
            origin="historical",
        ),
    )


# ---------------------------------------------------------------------------
# type changes
# ---------------------------------------------------------------------------

def evaluate_type_change(operation, column_state, *, postgres_version):
    """Findings for ``ALTER COLUMN TYPE`` against the previous declared type."""

    findings = []

    previous = None

    if column_state is not None and column_state.type is not None:
        previous = column_state.type.label()

    if column_state is None:
        findings.append(_finding(
            "COMP-STATE-UNKNOWN",
            operation=operation,
            dimension=D_.STRUCTURAL,
            status=CompatibilityStatus.UNKNOWN,
            knowledge=CompatibilityKnowledge.INCONCLUSIVE,
            message="Previous declared column state is unknown.",
            conditions=("previous_state_unknown",),
            evidence=_operation_evidence(operation),
        ))

    comparison = compare_types(
        previous,
        operation.declared_type,
        postgres_version=postgres_version,
        using=operation.explicit_conversion,
    )

    findings.append(_type_finding(operation, comparison))

    if operation.explicit_conversion:
        findings.append(_finding(
            "COMP-TYPE-USING",
            operation=operation,
            dimension=D_.TYPE_CONVERSION,
            status=CompatibilityStatus.DECLARED_CONTRACT_CHANGED,
            knowledge=CompatibilityKnowledge.INFERRED,
            message="An explicit USING expression is declared.",
            conditions=("using_clause_declared",),
            limitations=(
                ("The USING expression is not evaluated; success is not "
                "assumed."),
            ),
            evidence=_operation_evidence(operation),
            type_compatibility=comparison,
        ))

    if comparison.status in (
        CompatibilityStatus.UNSUPPORTED,
        CompatibilityStatus.UNKNOWN,
    ) and comparison.unknowns and (
        "user_defined_type" in comparison.unknowns
        or "unknown_type" in comparison.unknowns
    ):
        findings.append(_finding(
            "COMP-TYPE-UNRESOLVED",
            operation=operation,
            dimension=D_.TYPE_CONVERSION,
            status=CompatibilityStatus.UNSUPPORTED,
            knowledge=CompatibilityKnowledge.UNKNOWN,
            message="A declared type could not be resolved statically.",
            conditions=("type_not_builtin",),
            evidence=_operation_evidence(operation),
            type_compatibility=comparison,
        ))

    return findings


def _type_finding(operation, comparison):
    status = comparison.status

    if status == CompatibilityStatus.COMPATIBLE_WITHIN_MODEL:
        rule = "COMP-TYPE-WIDEN"
        message = (
            "Declared type conversion is compatible within the model; "
            "existing data is not verified."
        )
    elif status == CompatibilityStatus.POTENTIALLY_INCOMPATIBLE:
        rule = "COMP-TYPE-NARROW"
        message = (
            "Proposed type may not accommodate existing values; conversion "
            "may fail."
        )
    elif status == CompatibilityStatus.EXPLICIT_CONVERSION_REQUIRED:
        rule = "COMP-TYPE-CROSS"
        message = (
            "No documented safe conversion; an explicit conversion is "
            "likely required."
        )
    elif status == CompatibilityStatus.DECLARED_CONTRACT_CHANGED:
        rule = "COMP-TYPE-CROSS"
        message = (
            "Declared contract changed with an explicit conversion; outcome "
            "is not verified."
        )
    elif status == CompatibilityStatus.UNSUPPORTED:
        rule = "COMP-TYPE-UNRESOLVED"
        message = "Type is not statically resolvable."
    elif status == CompatibilityStatus.UNKNOWN:
        rule = "COMP-TYPE-MODIFIER"
        message = "Type relationship cannot be determined conservatively."
    else:
        return _finding(
            "COMP-TYPE-MODIFIER",
            operation=operation,
            dimension=D_.TYPE_CONVERSION,
            status=CompatibilityStatus.NOT_APPLICABLE,
            knowledge=CompatibilityKnowledge.KNOWN,
            message="Declared type is unchanged.",
            evidence=_operation_evidence(operation),
            type_compatibility=comparison,
        )

    return _finding(
        rule,
        operation=operation,
        dimension=D_.TYPE_CONVERSION,
        status=status,
        knowledge=comparison.knowledge,
        message=message,
        conditions=comparison.conditions,
        evidence=_operation_evidence(operation),
        type_compatibility=comparison,
    )


# ---------------------------------------------------------------------------
# structural / nullability / default
# ---------------------------------------------------------------------------

def evaluate_structural(operation, column_state, *, impact_specific=None,
                        impact_table=None):
    """Findings for add/drop/rename/nullability/default/object operations."""

    kind = operation.kind
    findings = []

    if kind == OperationKind.ADD_COLUMN:
        findings.append(_finding(
            "COMP-COLUMN-ADD",
            operation=operation,
            dimension=D_.STRUCTURAL,
            status=CompatibilityStatus.COMPATIBLE_WITHIN_MODEL,
            knowledge=CompatibilityKnowledge.INFERRED,
            message="Column addition is structurally additive.",
            conditions=("additive_change", "backfill_cost_unknown"),
            evidence=_operation_evidence(operation),
        ))

    elif kind == OperationKind.DROP_COLUMN:
        findings.append(_finding(
            "COMP-COLUMN-DROP",
            operation=operation,
            dimension=D_.STRUCTURAL,
            status=CompatibilityStatus.DECLARED_CONTRACT_CHANGED,
            knowledge=CompatibilityKnowledge.KNOWN,
            message="Column removal changes the declared contract.",
            conditions=("removal",),
            evidence=_operation_evidence(operation),
        ))

    elif kind == OperationKind.RENAME_COLUMN:
        findings.append(_finding(
            "COMP-COLUMN-RENAME",
            operation=operation,
            dimension=D_.STRUCTURAL,
            status=CompatibilityStatus.DECLARED_CONTRACT_CHANGED,
            knowledge=CompatibilityKnowledge.KNOWN,
            message="Column rename breaks references by the old name.",
            conditions=("declared_rename",),
            evidence=_operation_evidence(operation),
        ))

    elif kind == OperationKind.SET_NOT_NULL:
        findings.append(_finding(
            "COMP-NULL-SET",
            operation=operation,
            dimension=D_.DATA,
            status=CompatibilityStatus.POTENTIALLY_INCOMPATIBLE,
            knowledge=CompatibilityKnowledge.INCONCLUSIVE,
            message="SET NOT NULL fails if existing NULLs remain.",
            conditions=(
                "structural_restriction_added",
                "existing_nulls_not_verified",
            ),
            evidence=_operation_evidence(operation),
        ))

    elif kind == OperationKind.DROP_NOT_NULL:
        findings.append(_finding(
            "COMP-NULL-DROP",
            operation=operation,
            dimension=D_.STRUCTURAL,
            status=CompatibilityStatus.DECLARED_CONTRACT_CHANGED,
            knowledge=CompatibilityKnowledge.KNOWN,
            message="NOT NULL removal relaxes the declared contract.",
            conditions=("declared_contract_relaxed",),
            evidence=_operation_evidence(operation),
        ))

    elif kind == OperationKind.SET_DEFAULT:
        findings.append(_finding(
            "COMP-DEFAULT-SET",
            operation=operation,
            dimension=D_.STRUCTURAL,
            status=CompatibilityStatus.DECLARED_CONTRACT_CHANGED,
            knowledge=CompatibilityKnowledge.INFERRED,
            message="Default changed; existing rows are not rewritten.",
            conditions=("default_changed", "expression_not_evaluated"),
            evidence=_operation_evidence(operation),
        ))

    elif kind == OperationKind.DROP_DEFAULT:
        findings.append(_finding(
            "COMP-DEFAULT-DROP",
            operation=operation,
            dimension=D_.STRUCTURAL,
            status=CompatibilityStatus.DECLARED_CONTRACT_CHANGED,
            knowledge=CompatibilityKnowledge.INFERRED,
            message="Default removed; inserts may now require the value.",
            conditions=("default_removed",),
            evidence=_operation_evidence(operation),
        ))

    elif kind == OperationKind.DROP_TABLE:
        findings.append(_finding(
            "COMP-OBJECT-DROP-TABLE",
            operation=operation,
            dimension=D_.STRUCTURAL,
            status=CompatibilityStatus.DECLARED_CONTRACT_CHANGED,
            knowledge=CompatibilityKnowledge.KNOWN,
            message="Table removal changes the declared contract.",
            conditions=("object_removal",),
            evidence=_operation_evidence(operation),
        ))

    elif kind == OperationKind.RENAME_OBJECT:
        findings.append(_finding(
            "COMP-OBJECT-RENAME",
            operation=operation,
            dimension=D_.STRUCTURAL,
            status=CompatibilityStatus.DECLARED_CONTRACT_CHANGED,
            knowledge=CompatibilityKnowledge.KNOWN,
            message="Object rename breaks references by the old name.",
            conditions=("declared_rename",),
            evidence=_operation_evidence(operation),
        ))

    # Dependent-object dimension from Core 03 results (no re-investigation).
    findings.extend(
        _dependency_findings(
            operation, impact_specific, impact_table
        )
    )

    return findings


def _dependency_findings(operation, impact_specific, impact_table):
    findings = []

    if impact_specific:
        findings.append(_finding(
            "COMP-DEPENDENCY-DIRECT",
            operation=operation,
            dimension=D_.DEPENDENT_OBJECTS,
            status=CompatibilityStatus.POTENTIALLY_INCOMPATIBLE,
            knowledge=CompatibilityKnowledge.INFERRED,
            message=(
                "Column-level dependencies reference the changed column."
            ),
            conditions=("direct_dependency_found",),
            limitations=(
                "A declared dependency is not a proven failure.",
            ),
        ))

    if impact_table:
        findings.append(_finding(
            "COMP-DEPENDENCY-TABLE-LEVEL",
            operation=operation,
            dimension=D_.DEPENDENT_OBJECTS,
            status=CompatibilityStatus.UNKNOWN,
            knowledge=CompatibilityKnowledge.INCONCLUSIVE,
            message=(
                "Only table-level dependency evidence exists; column-level "
                "incompatibility cannot be concluded."
            ),
            conditions=("table_level_dependency_only",),
        ))

    return findings


def external_contract_finding(operation, structural_changed):
    """Potential external-consumer risk for a declared contract change."""

    if not structural_changed:
        return None

    return _finding(
        "COMP-EXTERNAL-CONTRACT",
        operation=operation,
        dimension=D_.EXTERNAL_APPLICATIONS,
        status=CompatibilityStatus.POTENTIALLY_INCOMPATIBLE,
        knowledge=CompatibilityKnowledge.INCONCLUSIVE,
        message=(
            "Declared structural contract changed; external consumers may "
            "break."
        ),
        conditions=("application_code_not_analyzed",),
    )


def version_finding(operation, postgres_version):
    if postgres_version is not None:
        return None

    return _finding(
        "COMP-VERSION-UNKNOWN",
        operation=operation,
        dimension=D_.POSTGRES_VERSION,
        status=CompatibilityStatus.UNKNOWN,
        knowledge=CompatibilityKnowledge.UNKNOWN,
        message="PostgreSQL server version is unknown; version-specific "
                "behaviour is not applied.",
        conditions=("server_version_unknown",),
    )


__all__ = [
    "evaluate_structural",
    "evaluate_type_change",
    "external_contract_finding",
    "version_finding",
]
