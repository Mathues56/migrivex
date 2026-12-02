"""Immutable contracts for Security Impact Intelligence (Core 07).

A security impact record answers a different question than the Motor 03
security diagnostics it consumes: *what did this candidate migration do to
the declared security posture, and how does the result compare with the
historical posture?* It never re-derives a security finding, never assigns a
consolidated severity and never claims effective permissions, tenant
isolation or live database state.

Motor 03 severity, when present, is carried as metadata only. Absence of
findings is never proof of security.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class SecurityImpactV2Error(ValueError):
    """A security-impact value is malformed."""


class SecurityImpactDirection(StrEnum):
    """The direction of the declared security change, if any.

    ``UNKNOWN`` means the direction could not be established from declared
    text; it is never a stand-in for "safe".
    """

    POTENTIAL_WEAKENING = "POTENTIAL_WEAKENING"
    POTENTIAL_STRENGTHENING = "POTENTIAL_STRENGTHENING"
    SECURITY_CONTRACT_CHANGED = "SECURITY_CONTRACT_CHANGED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    UNKNOWN = "UNKNOWN"


class SecurityImpactComparison(StrEnum):
    """How a Motor 03 diagnostic compares between both snapshots."""

    NEW_POTENTIAL_RISK = "NEW_POTENTIAL_RISK"
    EXISTING_POTENTIAL_RISK = "EXISTING_POTENTIAL_RISK"
    CHANGED_FINDING = "CHANGED_FINDING"
    NO_LONGER_OBSERVED = "NO_LONGER_OBSERVED"
    INCONCLUSIVE_COMPARISON = "INCONCLUSIVE_COMPARISON"


class SecurityImpactKnowledge(StrEnum):
    """How firmly one correlation conclusion is established."""

    KNOWN = "known"
    INFERRED = "inferred"
    INCONCLUSIVE = "inconclusive"
    UNKNOWN = "unknown"


class SecurityImpactOrigin(StrEnum):
    HISTORICAL = "historical"
    CANDIDATE = "candidate"


@dataclass(frozen=True, slots=True)
class SecurityImpactEvidence:
    """Where a correlated fact was declared.

    ``motor03_rule`` / ``motor03_source`` record the Motor 03 diagnostic the
    evidence came from, when it came from one. No SQL bodies, credentials or
    sensitive values are ever stored.
    """

    file: str
    line: int
    column: int
    statement_kind: str | None = None
    offset: int | None = None
    origin: str = "historical"
    motor03_rule: str | None = None
    motor03_source: str | None = None
    generation: int | None = None

    def __post_init__(self):
        if not isinstance(self.file, str) or not self.file:
            raise SecurityImpactV2Error("Evidence file required")

        if self.generation is not None and (
            type(self.generation) is not int or self.generation < 1
        ):
            raise SecurityImpactV2Error("Invalid evidence generation")

        if type(self.line) is not int or self.line < 1:
            raise SecurityImpactV2Error("Invalid evidence line")

        if type(self.column) is not int or self.column < 1:
            raise SecurityImpactV2Error("Invalid evidence column")

        if self.offset is not None and (
            type(self.offset) is not int or self.offset < 0
        ):
            raise SecurityImpactV2Error("Invalid evidence offset")

        if self.origin not in ("historical", "candidate"):
            raise SecurityImpactV2Error("Invalid evidence origin")

        if self.statement_kind is not None and (
            not isinstance(self.statement_kind, str)
            or not self.statement_kind
        ):
            raise SecurityImpactV2Error("Invalid statement kind")

    def as_report(self):
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "offset": self.offset,
            "statement_kind": self.statement_kind,
            "origin": self.origin,
            "motor03_rule": self.motor03_rule,
            "motor03_source": self.motor03_source,
            "generation": self.generation,
        }


@dataclass(frozen=True, slots=True)
class SecurityImpactFinding:
    """One correlated security-impact conclusion.

    ``severity`` is never set here. ``motor03_severity`` preserves the
    original Motor 03 severity as metadata only, so a reader can trace the
    source without this core inventing a consolidated severity.
    """

    rule_id: str
    dimension: str
    direction: SecurityImpactDirection
    knowledge: SecurityImpactKnowledge
    subject: str
    statement_index: int
    message: str
    comparison: SecurityImpactComparison | None = None
    motor03_rule: str | None = None
    motor03_severity: str | None = None
    conditions: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    evidence: tuple[SecurityImpactEvidence, ...] = ()
    dependencies: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.rule_id, str) or not self.rule_id:
            raise SecurityImpactV2Error("Rule id required")

        if not isinstance(self.dimension, str) or not self.dimension:
            raise SecurityImpactV2Error("Dimension required")

        if not isinstance(
            self.direction, SecurityImpactDirection
        ):
            raise SecurityImpactV2Error("Invalid direction")

        if not isinstance(
            self.knowledge, SecurityImpactKnowledge
        ):
            raise SecurityImpactV2Error("Invalid knowledge")

        if (
            self.comparison is not None
            and not isinstance(
                self.comparison, SecurityImpactComparison
            )
        ):
            raise SecurityImpactV2Error("Invalid comparison")

        if not isinstance(self.subject, str) or not self.subject:
            raise SecurityImpactV2Error("Subject required")

        if not isinstance(self.message, str) or not self.message:
            raise SecurityImpactV2Error("Message required")

        if type(self.statement_index) is not int:
            raise SecurityImpactV2Error("Invalid statement index")

        for name in (
            "conditions", "limitations", "evidence", "dependencies",
        ):
            value = getattr(self, name)

            if not isinstance(value, tuple):
                raise SecurityImpactV2Error(
                    f"{name} must be immutable"
                )

        if not all(
            isinstance(item, str) for item in self.conditions
        ):
            raise SecurityImpactV2Error("Invalid conditions")

        if not all(
            isinstance(item, str) for item in self.limitations
        ):
            raise SecurityImpactV2Error("Invalid limitations")

        if not all(
            isinstance(item, str) and item
            for item in self.dependencies
        ):
            raise SecurityImpactV2Error("Invalid dependencies")

        if not all(
            isinstance(item, SecurityImpactEvidence)
            for item in self.evidence
        ):
            raise SecurityImpactV2Error("Invalid evidence")

    def identity_key(self):
        """Stable comparison key for one finding."""

        return (
            self.rule_id,
            self.dimension,
            self.subject,
            tuple(
                sorted(
                    (
                        item.file,
                        item.line,
                        item.column,
                        item.origin,
                        item.motor03_rule or "",
                    )
                    for item in self.evidence
                )
            ),
        )

    def as_report(self):
        return {
            "rule_id": self.rule_id,
            "dimension": self.dimension,
            "direction": str(self.direction),
            "knowledge": str(self.knowledge),
            "comparison": (
                None if self.comparison is None
                else str(self.comparison)
            ),
            "subject": self.subject,
            "statement_index": self.statement_index,
            "message": self.message,
            "motor03_rule": self.motor03_rule,
            "motor03_severity": self.motor03_severity,
            "conditions": list(self.conditions),
            "limitations": list(self.limitations),
            "dependencies": list(self.dependencies),
            "evidence": [item.as_report() for item in self.evidence],
        }


@dataclass(frozen=True, slots=True)
class SecurityImpactLimits:
    """One shared budget for a whole security-impact analysis.

    The same instance sizes the Motor 03 adapter work and the Core 07
    correlation work; it is never restarted per snapshot or per rule.
    """

    max_files: int = 2000
    max_bytes: int = 32 * 1024 * 1024
    max_operations: int = 20000
    max_relations: int = 200000
    max_objects: int = 50000
    max_policies: int = 50000
    max_comparisons: int = 200000
    max_rules: int = 200000
    max_evidence: int = 200000
    max_findings: int = 200000
    max_snapshots: int = 2
    max_work: int = 500000

    def __post_init__(self):
        for name in (
            "max_files", "max_bytes", "max_operations", "max_relations",
            "max_objects", "max_policies", "max_comparisons", "max_rules",
            "max_evidence", "max_findings", "max_snapshots", "max_work",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise SecurityImpactV2Error(f"Invalid limit: {name}")


@dataclass(frozen=True, slots=True)
class SecuritySnapshotSummary:
    """Small, non-leaking summary of one Motor 03 snapshot."""

    role: str
    status: str
    complete: bool
    reasons: tuple[str, ...] = ()
    files_received: int = 0
    files_analyzed: int = 0
    statements_seen: int = 0
    statements_applied: int = 0
    analysis_work_reserved: int = 0
    diagnostics_examined: int = 0
    findings_observed: int = 0
    sources: tuple[str, ...] = ()

    def __post_init__(self):
        if self.role not in ("historical", "proposed"):
            raise SecurityImpactV2Error("Invalid snapshot role")

        if type(self.complete) is not bool:
            raise SecurityImpactV2Error(
                "Invalid snapshot completeness"
            )

        if self.complete and self.reasons:
            raise SecurityImpactV2Error(
                "Conflicting snapshot coverage"
            )

    def comparable_source(self, source):
        """Whether ``source`` may be compared within this snapshot.

        Motor 03 prefixes a missing or failed source with its own name
        (``<source>:source_missing``, ``<source>:incomplete``, ...). A
        snapshot that is incomplete for an *unrelated* reason — for example
        Supabase runtime configuration — still allows a complete source to
        be compared, while a missing source never does.
        """

        prefix = f"{source}:"

        if not any(
            reason.startswith(prefix) for reason in self.reasons
        ):
            return source in self.sources

        return False

    def as_report(self):
        return {
            "role": self.role,
            "status": self.status,
            "complete": self.complete,
            "reasons": list(self.reasons),
            "files_received": self.files_received,
            "files_analyzed": self.files_analyzed,
            "statements_seen": self.statements_seen,
            "statements_applied": self.statements_applied,
            "analysis_work_reserved": self.analysis_work_reserved,
            "diagnostics_examined": self.diagnostics_examined,
            "findings_observed": self.findings_observed,
            "sources": list(self.sources),
        }


@dataclass(frozen=True, slots=True)
class SecurityImpactCoverage:
    """Explicit statement of how complete the analysis was."""

    complete: bool
    reasons: tuple[str, ...] = ()
    snapshots_complete: int = 0
    snapshots_attempted: int = 0
    operations_examined: int = 0

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise SecurityImpactV2Error(
                "Invalid coverage completeness"
            )

        if not isinstance(self.reasons, tuple):
            raise SecurityImpactV2Error("Reasons must be immutable")

        if self.complete and self.reasons:
            raise SecurityImpactV2Error(
                "Conflicting coverage state"
            )

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "snapshots_complete": self.snapshots_complete,
            "snapshots_attempted": self.snapshots_attempted,
            "operations_examined": self.operations_examined,
        }


@dataclass(frozen=True, slots=True)
class SecurityImpactReport:
    findings: tuple[SecurityImpactFinding, ...] = ()
    comparisons: tuple[SecurityImpactFinding, ...] = ()
    coverage: SecurityImpactCoverage | None = None
    historical: SecuritySnapshotSummary | None = None
    proposed: SecuritySnapshotSummary | None = None
    resources: dict = field(default_factory=dict)
    sql_executed: bool = False
    database_modified: bool = False
    live_database_verified: bool = False
    effective_permissions_verified: bool = False
    tenant_isolation_verified: bool = False

    def __post_init__(self):
        for name in ("findings", "comparisons"):
            value = getattr(self, name)

            if not isinstance(value, tuple):
                raise SecurityImpactV2Error(
                    f"{name} must be immutable"
                )

            if not all(
                isinstance(item, SecurityImpactFinding)
                for item in value
            ):
                raise SecurityImpactV2Error(f"Invalid {name}")

    @property
    def truncated(self):
        return (
            self.coverage is not None and not self.coverage.complete
        )

    def findings_for(self, rule_id):
        return tuple(
            item for item in self.findings
            if item.rule_id == rule_id
        )

    def comparison_counts(self):
        counts = {}

        for item in self.comparisons:
            key = str(item.comparison)

            counts[key] = counts.get(key, 0) + 1

        return counts

    def to_payload(self):
        """JSON-ready summary. Never claims live or effective state."""

        return {
            "tool": "sql-toolkit-security-impact",
            "scope": "historical_migrations",
            "snapshots": {
                "historical": (
                    None if self.historical is None
                    else self.historical.as_report()
                ),
                "proposed": (
                    None if self.proposed is None
                    else self.proposed.as_report()
                ),
            },
            "findings": [
                item.as_report() for item in self.findings
            ],
            "comparisons": [
                item.as_report() for item in self.comparisons
            ],
            "comparison_counts": self.comparison_counts(),
            "coverage": (
                None if self.coverage is None
                else self.coverage.as_report()
            ),
            "resources": self.resources,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
            "effective_permissions_verified": False,
            "tenant_isolation_verified": False,
        }


__all__ = [
    "SecurityImpactComparison",
    "SecurityImpactCoverage",
    "SecurityImpactDirection",
    "SecurityImpactEvidence",
    "SecurityImpactFinding",
    "SecurityImpactKnowledge",
    "SecurityImpactLimits",
    "SecurityImpactOrigin",
    "SecurityImpactReport",
    "SecurityImpactV2Error",
    "SecuritySnapshotSummary",
]
