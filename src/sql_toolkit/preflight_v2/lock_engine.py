"""Lock & Execution Risk engine.

For each classified operation this engine reports:

- the table-level lock modes the documented behaviour says it may take,
- whether those modes can block concurrent reads or writes,
- rewrite and scan status,
- declared transaction-context and CONCURRENTLY incompatibility,
- declared timeout settings,

using a single shared budget. It never observes a lock, never estimates a
duration, and never assigns severity.

When a Core 05 :class:`IntegrityReport` is supplied, the engine enriches
foreign-key and constraint operations with the declared constraint facts
(actual constraint kind, validation state, referenced table) and records any
disagreement between Core 02 flags and Core 05 state as an explicit unknown
instead of silently preferring one core.
"""

from .execution_risk import (
    concurrent_requires_outside_transaction,
    timeout_signal,
)
from .limits import build_impact_budget
from .lock_matrix import MATRIX, blocks_reads, blocks_writes
from .lock_model import (
    ExecutionRiskSignal,
    LockCoverage,
    LockEvidence,
    LockKnowledge,
    LockLimits,
    LockMode,
    LockReport,
    LockRequirement,
    LockScope,
    OperationLockAnalysis,
    ScanStatus,
)
from .lock_rules import requirements_for
from .operation_model import OperationKind, TransactionContext
from .rewrite_analysis import rewrite_for, scan_for

#: Operations that acquire locks worth investigating.
_LOCK_RELEVANT = frozenset({
    OperationKind.CREATE_TABLE,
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
    OperationKind.VALIDATE_CONSTRAINT,
    OperationKind.CREATE_INDEX,
    OperationKind.DROP_INDEX,
    OperationKind.REINDEX,
    OperationKind.VACUUM,
    OperationKind.ANALYZE,
    OperationKind.REFRESH_MATERIALIZED_VIEW,
    OperationKind.INSERT,
    OperationKind.UPDATE,
    OperationKind.DELETE,
    OperationKind.LOCK_TABLE,
})


class LockEngine:
    def __init__(self, limits=None):
        self.limits = LockLimits() if limits is None else limits

        if not isinstance(self.limits, LockLimits):
            raise TypeError("LockLimits required")

    def analyze(self, operations, *, postgres_version=None, integrity=None):
        """Analyze Core 02 operation records in declared order.

        ``integrity`` is an optional Core 05 :class:`IntegrityReport` for the
        same text. It is used only to enrich constraint operations and to
        record disagreement between the cores; it never overrides a
        documented lock fact.
        """

        budget = build_impact_budget(self.limits)

        analyses = []
        timeouts = []
        reasons = set()
        examined = 0

        index_by_statement = _index_integrity(integrity)

        for operation in operations:

            if not budget.reserve("operations"):
                reasons.add("operations_limit")
                break

            examined += 1

            if not budget.reserve("work"):
                reasons.add("work_limit")
                break

            index = _statement_index(operation)

            # Timeouts are captured regardless of lock relevance.
            signal = timeout_signal(operation, index)

            if signal is not None:
                if not budget.reserve("evidence"):
                    reasons.add("evidence_limit")
                    break

                timeouts.append(signal)

            if operation.kind not in _LOCK_RELEVANT:
                continue

            analysis = self._analyze_one(
                operation, index, postgres_version, budget, reasons,
                index_by_statement,
            )

            if analysis is None:
                break

            analyses.append(analysis)

        coverage = LockCoverage(
            complete=not reasons,
            reasons=tuple(sorted(reasons)),
            operations_examined=examined,
        )

        return LockReport(
            operations=tuple(analyses),
            coverage=coverage,
            resources=budget.snapshot(),
            timeouts=tuple(timeouts),
            skipped_operations=max(0, len(operations) - examined),
        )

    # -- one operation --------------------------------------------------

    def _analyze_one(self, operation, index, postgres_version, budget,
                     reasons, index_by_statement=None):
        requirements = requirements_for(
            operation, postgres_version=postgres_version
        )

        integrity_state = _integrity_for(operation, index_by_statement or {})

        integrity_unknowns = []

        if integrity_state is not None:
            requirements, integrity_unknowns = _merge_integrity(
                operation, requirements, integrity_state, postgres_version
            )

        if not budget.reserve_many(
            rules=1, targets=len(requirements) or 1
        ):
            if budget.remaining("rules") < 1:
                reasons.add("rules_limit")
            else:
                reasons.add("targets_limit")
            return None

        signals = []

        def add(rule_id, message, dimension, conditions=(),
                limitations=()):
            if not budget.reserve_many(rules=1, findings=1):
                reasons.add("findings_limit")
                return

            signals.append(ExecutionRiskSignal(
                rule_id=rule_id,
                operation_kind=str(operation.kind),
                target=operation.target,
                statement_index=index,
                message=message,
                dimension=dimension,
                conditions=tuple(conditions),
                limitations=tuple(limitations),
            ))

        for requirement in requirements:
            if requirement.scope != LockScope.TABLE:
                continue

            if requirement.mode == LockMode.UNKNOWN:
                add(
                    "LOCK-CONFLICT-READS",
                    "Required lock mode is unknown; blocking is unknown.",
                    "lock",
                    ("unknown_lock_mode",),
                )
                continue

            # A newly created table has no pre-existing concurrent access,
            # so a lock on *that* table cannot block anything. Related
            # objects (for example a foreign key's referenced table) are not
            # new and are evaluated normally.
            if (
                operation.kind == OperationKind.CREATE_TABLE
                and requirement.target == operation.target
            ):
                continue

            if not budget.reserve("comparisons"):
                reasons.add("comparisons_limit")
                break

            if blocks_reads(requirement.mode):
                add(
                    "LOCK-CONFLICT-READS",
                    f"{requirement.mode} can block concurrent reads.",
                    "conflict",
                    ("mode_conflicts_with_access_share",),
                )

            if not budget.reserve("comparisons"):
                reasons.add("comparisons_limit")
                break

            if blocks_writes(requirement.mode):
                add(
                    "LOCK-CONFLICT-WRITES",
                    f"{requirement.mode} can block concurrent writes.",
                    "conflict",
                    ("mode_conflicts_with_row_exclusive",),
                )

        rewrite = rewrite_for(
            operation, postgres_version=postgres_version
        )
        scan = scan_for(operation, postgres_version=postgres_version)

        incompatible = False

        if (
            concurrent_requires_outside_transaction(operation)
            and operation.transaction == TransactionContext.INSIDE_BLOCK
        ):
            incompatible = True
            add(
                "LOCK-TRANSACTION-CONCURRENT",
                "CONCURRENTLY cannot run inside a transaction block.",
                "transaction",
                ("inside_declared_block", "concurrently_declared"),
            )

        if operation.transaction == TransactionContext.INSIDE_BLOCK:
            add(
                "LOCK-TRANSACTION-RETENTION",
                "Locks are held until the declared transaction ends.",
                "transaction",
                ("inside_declared_block",),
                ("Transaction end is not observed.",),
            )

        unknowns = []

        if operation.transaction == TransactionContext.UNKNOWN:
            unknowns.append("transaction_context_unknown")

        if postgres_version is None:
            unknowns.append("server_version_unknown")

        if rewrite is not None and rewrite.status.value == "unknown":
            unknowns.append("rewrite_unknown")

        if scan is not None and scan.status == ScanStatus.UNKNOWN:
            unknowns.append("scan_unknown")

        unknowns.extend(integrity_unknowns)

        return OperationLockAnalysis(
            operation_kind=str(operation.kind),
            target=operation.target,
            statement_index=index,
            requirements=tuple(requirements),
            rewrite=rewrite,
            scan=scan,
            signals=tuple(signals),
            transaction=str(operation.transaction),
            transaction_incompatible=incompatible,
            unknowns=tuple(unknowns),
        )


def _statement_index(operation):
    evidence = operation.evidence

    return -1 if evidence is None else evidence.statement_index


def _index_integrity(integrity):
    """Map ``(target, statement_index)`` -> declared constraints.

    Core 05 constraints carry an evidence location; a constraint is keyed by
    the Core 02 target under the same evidence line so the two cores are
    joined without assuming an ordinal relationship.
    """

    if integrity is None:
        return {}

    by_statement = {}

    for constraint in getattr(integrity, "constraints", ()):
        evidence = getattr(constraint, "evidence", None)

        if evidence is None or not constraint.active:
            continue

        key = (evidence.file, evidence.line, evidence.column)
        by_statement.setdefault(key, []).append(constraint)

    return by_statement


def _integrity_for(operation, index_by_statement):
    evidence = operation.evidence

    if evidence is None:
        return ()

    return tuple(
        index_by_statement.get(
            (evidence.file, evidence.line, evidence.column), ()
        )
    )


def _merge_integrity(operation, requirements, integrity_state,
                     postgres_version):
    """Enrich lock requirements with Core 05 declared constraint facts.

    Returns ``(requirements, unknowns)``. The documented lock rules are
    never replaced; this only adds a requirement when Core 05 proves the
    operation declares a foreign key (which Core 02 might not have flagged),
    and records agreement or disagreement as unknowns.
    """

    unknowns = []

    constraints = [
        item for item in integrity_state
        if getattr(item, "kind", None) is not None
    ]

    foreign_keys = [
        item for item in constraints
        if str(getattr(item, "kind", "")) == "FOREIGN_KEY"
    ]

    flagged_fk = (
        "constraint:foreign_key" in operation.flags
    )

    if foreign_keys and not flagged_fk:
        unknowns.append("fk_flag_disagreement")
    elif flagged_fk and not foreign_keys:
        unknowns.append("fk_state_disagreement")

    if not foreign_keys:
        return requirements, unknowns

    present = {
        (requirement.target, requirement.mode) for requirement in requirements
    }

    extra = []

    for item in foreign_keys:
        referenced = item.referenced_table

        if not referenced:
            continue

        target = (
            f"{item.referenced_schema}.{referenced}"
            if item.referenced_schema else referenced
        )

        key = (target, LockMode.SHARE_ROW_EXCLUSIVE)

        if key in present:
            continue

        present.add(key)
        extra.append(LockRequirement(
            mode=LockMode.SHARE_ROW_EXCLUSIVE,
            scope=LockScope.TABLE,
            target=target,
            conditions=("referenced_table_lock", "foreign_key",
                        "core05_confirmed"),
            knowledge=LockKnowledge.DOCUMENTED,
            limitations=(
                ("A static requirement, not an observed lock; duration and "
                 "contention are not estimated."),
            ),
            evidence=_lock_evidence(operation),
        ))

    return (*requirements, *extra), unknowns


def _lock_evidence(operation):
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


def conflicting_modes(mode):
    """Public helper: table modes conflicting with ``mode`` in the matrix."""

    return tuple(
        requested
        for (held, requested) in MATRIX
        if held == mode and MATRIX[(held, requested)]
    )


__all__ = [
    "LockEngine",
    "conflicting_modes",
]
