"""Immutable contracts for static lock and execution-risk analysis.

Nothing here reports an observed lock. Every requirement is what the
documented PostgreSQL behaviour says an operation *may* take under stated
conditions. No duration, latency or downtime is estimated.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class LockV2Error(ValueError):
    """A lock value is malformed."""


class LockMode(StrEnum):
    """PostgreSQL table-level lock modes (see LOCK_MATRIX.md)."""

    ACCESS_SHARE = "ACCESS_SHARE"
    ROW_SHARE = "ROW_SHARE"
    ROW_EXCLUSIVE = "ROW_EXCLUSIVE"
    SHARE_UPDATE_EXCLUSIVE = "SHARE_UPDATE_EXCLUSIVE"
    SHARE = "SHARE"
    SHARE_ROW_EXCLUSIVE = "SHARE_ROW_EXCLUSIVE"
    EXCLUSIVE = "EXCLUSIVE"
    ACCESS_EXCLUSIVE = "ACCESS_EXCLUSIVE"
    #: Row-level, advisory and other lock categories are not table modes and
    #: must never be tested against the table conflict matrix.
    ROW_LEVEL = "ROW_LEVEL"
    ADVISORY = "ADVISORY"
    UNKNOWN = "UNKNOWN"


class LockScope(StrEnum):
    TABLE = "table"
    ROW = "row"
    ADVISORY = "advisory"
    UNKNOWN = "unknown"


class LockKnowledge(StrEnum):
    DOCUMENTED = "documented"
    INFERRED = "inferred"
    INCONCLUSIVE = "inconclusive"
    UNKNOWN = "unknown"


class RewriteStatus(StrEnum):
    REWRITE_REQUIRED_WITHIN_MODEL = "rewrite_required_within_model"
    REWRITE_POSSIBLE = "rewrite_possible"
    REWRITE_NOT_REQUIRED_WITHIN_MODEL = "rewrite_not_required_within_model"
    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"


class ScanStatus(StrEnum):
    SCAN_REQUIRED_WITHIN_MODEL = "scan_required_within_model"
    SCAN_POSSIBLE = "scan_possible"
    SCAN_NOT_REQUIRED_WITHIN_MODEL = "scan_not_required_within_model"
    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class LockEvidence:
    file: str
    line: int
    column: int
    statement_kind: str | None
    origin: str = "candidate"

    def __post_init__(self):
        if not isinstance(self.file, str) or not self.file:
            raise LockV2Error("Evidence file required")

        if type(self.line) is not int or self.line < 1:
            raise LockV2Error("Invalid evidence line")

        if type(self.column) is not int or self.column < 1:
            raise LockV2Error("Invalid evidence column")

    def as_report(self):
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "statement_kind": self.statement_kind,
            "origin": self.origin,
        }


@dataclass(frozen=True, slots=True)
class LockRequirement:
    """One lock an operation may acquire on one object."""

    mode: LockMode
    scope: LockScope
    target: str | None
    conditions: tuple[str, ...] = ()
    knowledge: LockKnowledge = LockKnowledge.DOCUMENTED
    limitations: tuple[str, ...] = ()
    evidence: tuple[LockEvidence, ...] = ()

    def __post_init__(self):
        if not isinstance(self.mode, LockMode):
            raise LockV2Error("Invalid lock mode")

        if not isinstance(self.scope, LockScope):
            raise LockV2Error("Invalid lock scope")

        if not isinstance(self.conditions, tuple):
            raise LockV2Error("Conditions must be immutable")

    def as_report(self):
        return {
            "mode": str(self.mode),
            "scope": str(self.scope),
            "target": self.target,
            "conditions": list(self.conditions),
            "knowledge": str(self.knowledge),
            "limitations": list(self.limitations),
            "evidence": [item.as_report() for item in self.evidence],
        }


@dataclass(frozen=True, slots=True)
class LockConflict:
    """A documented conflict between two table-lock modes."""

    held: LockMode
    requested: LockMode
    blocks_reads: bool
    blocks_writes: bool

    def as_report(self):
        return {
            "held": str(self.held),
            "requested": str(self.requested),
            "blocks_reads": self.blocks_reads,
            "blocks_writes": self.blocks_writes,
        }


@dataclass(frozen=True, slots=True)
class RewriteRequirement:
    status: RewriteStatus
    reason: str
    conditions: tuple[str, ...] = ()
    knowledge: LockKnowledge = LockKnowledge.INFERRED
    limitations: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.status, RewriteStatus):
            raise LockV2Error("Invalid rewrite status")

    def as_report(self):
        return {
            "status": str(self.status),
            "reason": self.reason,
            "conditions": list(self.conditions),
            "knowledge": str(self.knowledge),
            "limitations": list(self.limitations),
        }


@dataclass(frozen=True, slots=True)
class ScanRequirement:
    status: ScanStatus
    reason: str
    conditions: tuple[str, ...] = ()
    knowledge: LockKnowledge = LockKnowledge.INFERRED
    limitations: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.status, ScanStatus):
            raise LockV2Error("Invalid scan status")

    def as_report(self):
        return {
            "status": str(self.status),
            "reason": self.reason,
            "conditions": list(self.conditions),
            "knowledge": str(self.knowledge),
            "limitations": list(self.limitations),
        }


@dataclass(frozen=True, slots=True)
class ExecutionRiskSignal:
    """One non-severity risk characteristic observed for one operation."""

    rule_id: str
    operation_kind: str
    target: str | None
    statement_index: int
    message: str
    dimension: str
    conditions: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    evidence: tuple[LockEvidence, ...] = ()

    def __post_init__(self):
        if not isinstance(self.rule_id, str) or not self.rule_id:
            raise LockV2Error("Rule id required")

        if not isinstance(self.conditions, tuple):
            raise LockV2Error("Conditions must be immutable")

        if not isinstance(self.limitations, tuple):
            raise LockV2Error("Limitations must be immutable")

    def as_report(self):
        return {
            "rule_id": self.rule_id,
            "operation": self.operation_kind,
            "target": self.target,
            "statement_index": self.statement_index,
            "message": self.message,
            "dimension": self.dimension,
            "conditions": list(self.conditions),
            "limitations": list(self.limitations),
            "evidence": [item.as_report() for item in self.evidence],
        }


@dataclass(frozen=True, slots=True)
class LockLimits:
    max_operations: int = 20000
    max_targets: int = 20000
    max_rules: int = 200000
    max_comparisons: int = 200000
    max_relations: int = 200000
    max_evidence: int = 200000
    max_findings: int = 200000
    max_work: int = 500000

    def __post_init__(self):
        for name in (
            "max_operations", "max_targets", "max_rules", "max_comparisons",
            "max_relations", "max_evidence", "max_findings", "max_work",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise LockV2Error(f"Invalid limit: {name}")


@dataclass(frozen=True, slots=True)
class LockCoverage:
    complete: bool
    reasons: tuple[str, ...] = ()
    operations_examined: int = 0

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise LockV2Error("Invalid coverage completeness")

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "operations_examined": self.operations_examined,
        }


@dataclass(frozen=True, slots=True)
class OperationLockAnalysis:
    """Lock requirements, rewrite/scan status and signals for one operation."""

    operation_kind: str
    target: str | None
    statement_index: int
    requirements: tuple[LockRequirement, ...] = ()
    rewrite: RewriteRequirement | None = None
    scan: ScanRequirement | None = None
    signals: tuple[ExecutionRiskSignal, ...] = ()
    transaction: str = "unknown"
    transaction_incompatible: bool = False
    unknowns: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.requirements, tuple):
            raise LockV2Error("Requirements must be immutable")

        if not isinstance(self.signals, tuple):
            raise LockV2Error("Signals must be immutable")

    def modes(self):
        return tuple(
            requirement.mode for requirement in self.requirements
            if requirement.scope == LockScope.TABLE
        )

    def as_report(self):
        return {
            "operation": self.operation_kind,
            "target": self.target,
            "statement_index": self.statement_index,
            "transaction": self.transaction,
            "transaction_incompatible": self.transaction_incompatible,
            "requirements": [
                item.as_report() for item in self.requirements
            ],
            "rewrite": (
                None if self.rewrite is None else self.rewrite.as_report()
            ),
            "scan": None if self.scan is None else self.scan.as_report(),
            "signals": [item.as_report() for item in self.signals],
            "unknowns": list(self.unknowns),
        }


@dataclass(frozen=True, slots=True)
class LockReport:
    operations: tuple[OperationLockAnalysis, ...] = ()
    coverage: LockCoverage | None = None
    resources: dict = field(default_factory=dict)
    timeouts: tuple[dict, ...] = ()
    skipped_operations: int = 0
    sql_executed: bool = False
    database_modified: bool = False
    lock_observed: bool = False
    live_database_verified: bool = False
    duration_estimated: bool = False

    def __post_init__(self):
        if not isinstance(self.operations, tuple):
            raise LockV2Error("Operations must be immutable")

    @property
    def truncated(self):
        return self.coverage is not None and not self.coverage.complete

    def to_payload(self):
        return {
            "tool": "sql-toolkit-lock-execution-risk",
            "scope": "historical_migrations",
            "operations": [item.as_report() for item in self.operations],
            "operations_skipped": self.skipped_operations,
            "timeouts": list(self.timeouts),
            "coverage": (
                None if self.coverage is None
                else self.coverage.as_report()
            ),
            "resources": self.resources,
            "sql_executed": False,
            "database_modified": False,
            "lock_observed": False,
            "live_database_verified": False,
            "duration_estimated": False,
        }


__all__ = [
    "ExecutionRiskSignal",
    "LockConflict",
    "LockCoverage",
    "LockEvidence",
    "LockKnowledge",
    "LockLimits",
    "LockMode",
    "LockReport",
    "LockRequirement",
    "LockScope",
    "LockV2Error",
    "OperationLockAnalysis",
    "RewriteRequirement",
    "RewriteStatus",
    "ScanRequirement",
    "ScanStatus",
]
