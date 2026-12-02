"""Immutable contracts for the Risk & Diagnostic Core (Core 08).

A preflight finding answers one question: *what consequence of this candidate
migration is supported by evidence from the seven upstream cores, and how
firmly is it established?* It never estimates a probability, never sums
severities into a score and never presents the observed classification as a
bound.

Two independent axes are kept:

- :class:`RiskSeverity` — the consequence if the finding is real.
- :class:`RiskConfidence` — how the finding is established.

A destructive statement with no evidence is ``UNKNOWN`` confidence. That is
not a low severity: it is an admission that the consequence is not known.
``CRITICAL`` therefore requires direct evidence of an irreversible or
data-losing consequence, not merely a destructive keyword, an unknown
operation or a large dependent count.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class RiskV2Error(ValueError):
    """A risk or diagnostic value is malformed."""


class RiskSeverity(StrEnum):
    """The consequence class of one finding, ordered by relevance.

    The ordering is for choosing the highest observed severity only. It is
    never summed, averaged or converted to a numeric score.
    """

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"


class RiskConfidence(StrEnum):
    """How firmly a finding is established by static evidence.

    ``STATIC_EVIDENCE`` means the upstream core that produced the fact
    derived it from the parsed text. ``INFERRED`` means the fact follows from
    a documented rule plus declared state but was not directly observed.
    ``UNKNOWN`` means the analysis could not establish the fact; it never
    means "safe".
    """

    STATIC_EVIDENCE = "STATIC_EVIDENCE"
    INFERRED = "INFERRED"
    UNKNOWN = "UNKNOWN"


class RiskDimension(StrEnum):
    """The dimension one finding belongs to.

    A finding has exactly one primary dimension so correlation and
    deduplication never merge different objects.
    """

    STRUCTURAL = "STRUCTURAL"
    DATA_LOSS = "DATA_LOSS"
    COMPATIBILITY = "COMPATIBILITY"
    DEPENDENCY = "DEPENDENCY"
    INTEGRITY = "INTEGRITY"
    SECURITY = "SECURITY"
    AVAILABILITY = "AVAILABILITY"
    TRANSACTION = "TRANSACTION"
    OPERATIONAL = "OPERATIONAL"
    COVERAGE = "COVERAGE"


class DiagnosticState(StrEnum):
    """How complete one analysis domain was.

    ``NOT_RUN`` is distinct from ``UNKNOWN``: the first means the core was
    not invoked at all (for example because the shared budget was exhausted),
    the second means it ran but could not establish the state.
    """

    COMPLETE_WITHIN_MODEL = "COMPLETE_WITHIN_MODEL"
    PARTIAL = "PARTIAL"
    UNKNOWN = "UNKNOWN"
    UNSUPPORTED = "UNSUPPORTED"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    NOT_RUN = "NOT_RUN"


#: The domains the coverage contract reports on, in fixed order.
COVERAGE_DOMAINS = (
    "ast",
    "structural_state",
    "operations",
    "dependencies",
    "compatibility",
    "integrity",
    "locks",
    "security",
    "diagnostics",
    "serialization",
)

#: The seven upstream cores, in engine order.
CORE_NAMES = (
    "migration_state",
    "operation_intelligence",
    "dependency_graph",
    "impact",
    "compatibility",
    "integrity",
    "lock",
    "security_impact",
)


@dataclass(frozen=True, slots=True)
class RiskEvidence:
    """Where a finding was supported, and by which upstream rule.

    No SQL bodies, credentials or sensitive values are stored. ``origin_rule``
    preserves the upstream rule identifier verbatim; Core 08 never renames or
    renumbers it.
    """

    file: str
    line: int
    column: int
    origin_rule: str
    origin_core: str
    statement_kind: str | None = None
    offset: int | None = None
    origin: str = "candidate"
    generation: int | None = None
    target: str | None = None

    def __post_init__(self):
        if not isinstance(self.file, str) or not self.file:
            raise RiskV2Error("Evidence file required")

        if type(self.line) is not int or self.line < 1:
            raise RiskV2Error("Invalid evidence line")

        if type(self.column) is not int or self.column < 1:
            raise RiskV2Error("Invalid evidence column")

        if self.offset is not None and (
            type(self.offset) is not int or self.offset < 0
        ):
            raise RiskV2Error("Invalid evidence offset")

        if not isinstance(self.origin_rule, str) or not self.origin_rule:
            raise RiskV2Error("Evidence origin rule required")

        if self.origin_core not in CORE_NAMES:
            raise RiskV2Error("Invalid evidence origin core")

        if self.origin not in ("historical", "candidate"):
            raise RiskV2Error("Invalid evidence origin")

        if self.generation is not None and (
            type(self.generation) is not int or self.generation < 1
        ):
            raise RiskV2Error("Invalid evidence generation")

        if self.statement_kind is not None and (
            not isinstance(self.statement_kind, str)
            or not self.statement_kind
        ):
            raise RiskV2Error("Invalid statement kind")

        if self.target is not None and (
            not isinstance(self.target, str) or not self.target
        ):
            raise RiskV2Error("Invalid evidence target")

    def identity_key(self):
        return (
            self.file,
            self.line,
            self.column,
            self.origin,
            self.origin_rule,
            self.origin_core,
            self.generation,
        )

    def as_report(self):
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "offset": self.offset,
            "statement_kind": self.statement_kind,
            "origin": self.origin,
            "origin_rule": self.origin_rule,
            "origin_core": self.origin_core,
            "generation": self.generation,
            "target": self.target,
        }


@dataclass(frozen=True, slots=True)
class RiskRecommendation:
    """One contextual, verifiable next step.

    A recommendation never contains corrective SQL, never claims a migration
    is safe and never suggests disabling a security mechanism.
    """

    action: str
    rationale: str
    verification: str

    def __post_init__(self):
        for name in ("action", "rationale", "verification"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise RiskV2Error(f"Recommendation {name} required")

    def as_report(self):
        return {
            "action": self.action,
            "rationale": self.rationale,
            "verification": self.verification,
        }


@dataclass(frozen=True, slots=True)
class RiskFinding:
    """One consolidated preflight finding.

    ``finding_id`` is a deterministic identifier derived from the structural
    identity of the finding, so two runs over the same input always produce
    the same identifier and two different objects never share one.
    """

    finding_id: str
    rule_id: str
    dimension: RiskDimension
    severity: RiskSeverity
    confidence: RiskConfidence
    subject: str
    statement_index: int
    message: str
    consequence: str
    evidence: tuple[RiskEvidence, ...] = ()
    recommendations: tuple[RiskRecommendation, ...] = ()
    origin_rules: tuple[str, ...] = ()
    origin_cores: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()
    unknowns: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.finding_id, str) or not self.finding_id:
            raise RiskV2Error("Finding id required")

        if not isinstance(self.rule_id, str) or not self.rule_id:
            raise RiskV2Error("Rule id required")

        if not isinstance(self.rule_id, str) or not self.rule_id.startswith(
            "PREFLIGHT-"
        ):
            raise RiskV2Error("Rule id must be a PREFLIGHT identifier")

        for name, kind in (
            ("dimension", RiskDimension),
            ("severity", RiskSeverity),
            ("confidence", RiskConfidence),
        ):
            if not isinstance(getattr(self, name), kind):
                raise RiskV2Error(f"Invalid {name}")

        if not isinstance(self.subject, str) or not self.subject:
            raise RiskV2Error("Subject required")

        if not isinstance(self.message, str) or not self.message:
            raise RiskV2Error("Message required")

        if not isinstance(self.consequence, str) or not self.consequence:
            raise RiskV2Error("Consequence required")

        if type(self.statement_index) is not int:
            raise RiskV2Error("Invalid statement index")

        for name in (
            "evidence", "recommendations", "origin_rules", "origin_cores",
            "conditions", "unknowns", "limitations",
        ):
            if not isinstance(getattr(self, name), tuple):
                raise RiskV2Error(f"{name} must be immutable")

        if not all(
            isinstance(item, RiskEvidence) for item in self.evidence
        ):
            raise RiskV2Error("Invalid evidence")

        if not all(
            isinstance(item, RiskRecommendation)
            for item in self.recommendations
        ):
            raise RiskV2Error("Invalid recommendations")

        for name in (
            "origin_rules", "origin_cores", "conditions", "unknowns",
            "limitations",
        ):
            if not all(
                isinstance(item, str) and item
                for item in getattr(self, name)
            ):
                raise RiskV2Error(f"Invalid {name}")

        if not self.evidence:
            raise RiskV2Error("A finding requires evidence")

    def identity_key(self):
        """Structural identity used for deduplication.

        Deliberately excludes severity and confidence: two observations of the
        same structural fact differ only in strength, and are consolidated by
        keeping the strongest. It includes the dimension, subject, statement,
        consequence class and the sorted evidence, so different objects are
        never merged.
        """

        return (
            self.rule_id,
            str(self.dimension),
            self.subject,
            self.statement_index,
            self.consequence,
            tuple(sorted(item.identity_key() for item in self.evidence)),
        )

    def as_report(self):
        return {
            "finding_id": self.finding_id,
            "rule_id": self.rule_id,
            "dimension": str(self.dimension),
            "severity": str(self.severity),
            "confidence": str(self.confidence),
            "subject": self.subject,
            "statement_index": self.statement_index,
            "message": self.message,
            "consequence": self.consequence,
            "origin_rules": list(self.origin_rules),
            "origin_cores": list(self.origin_cores),
            "conditions": list(self.conditions),
            "unknowns": list(self.unknowns),
            "limitations": list(self.limitations),
            "recommendations": [
                item.as_report() for item in self.recommendations
            ],
            "evidence": [item.as_report() for item in self.evidence],
        }


@dataclass(frozen=True, slots=True)
class DiagnosticSource:
    """Whether one upstream core ran and how it reported completeness."""

    core: str
    ran: bool
    complete: bool
    reasons: tuple[str, ...] = ()
    duration_ms: int = 0
    resources: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.core not in CORE_NAMES:
            raise RiskV2Error("Invalid diagnostic core")

        if type(self.ran) is not bool or type(self.complete) is not bool:
            raise RiskV2Error("Invalid diagnostic source flags")

        if self.ran and not self.complete and not self.reasons:
            raise RiskV2Error("Incomplete source requires a reason")

        if not self.ran and (self.complete or self.reasons):
            raise RiskV2Error("Unexecuted source cannot report completeness")

        for name in ("reasons",):
            if not isinstance(getattr(self, name), tuple):
                raise RiskV2Error(f"{name} must be immutable")

        if type(self.duration_ms) is not int or self.duration_ms < 0:
            raise RiskV2Error("Invalid duration")

    def as_report(self):
        return {
            "core": self.core,
            "ran": self.ran,
            "complete": self.complete,
            "reasons": list(self.reasons),
            "duration_ms": self.duration_ms,
            "resources": self.resources,
        }


@dataclass(frozen=True, slots=True)
class DiagnosticCoverage:
    """Explicit per-domain coverage contract.

    Absence of findings in a domain is never reported as proof of absence of
    risk, and a truncated domain is never reported as complete.
    """

    domain: str
    state: DiagnosticState
    reasons: tuple[str, ...] = ()
    findings: int = 0

    def __post_init__(self):
        if self.domain not in COVERAGE_DOMAINS:
            raise RiskV2Error("Invalid coverage domain")

        if not isinstance(self.state, DiagnosticState):
            raise RiskV2Error("Invalid coverage state")

        if not isinstance(self.reasons, tuple):
            raise RiskV2Error("Reasons must be immutable")

        if self.state in (
            DiagnosticState.COMPLETE_WITHIN_MODEL,
            DiagnosticState.NOT_APPLICABLE,
        ) and self.reasons:
            raise RiskV2Error("Conflicting coverage state")

        if self.state in (
            DiagnosticState.PARTIAL,
            DiagnosticState.UNKNOWN,
            DiagnosticState.UNSUPPORTED,
            DiagnosticState.NOT_RUN,
        ) and not self.reasons:
            raise RiskV2Error("Incomplete coverage requires a reason")

        if type(self.findings) is not int or self.findings < 0:
            raise RiskV2Error("Invalid coverage finding count")

    def as_report(self):
        return {
            "domain": self.domain,
            "state": str(self.state),
            "reasons": list(self.reasons),
            "findings": self.findings,
        }


@dataclass(frozen=True, slots=True)
class DiagnosticLimits:
    """One global budget for a whole preflight analysis.

    Every field is an admission limit: it caps how many of that thing may be
    *examined*, not how many the analysis is allowed to see. The orchestrator
    owns the ledger and charges each core after it runs, so the same budget is
    never restarted per core.
    """

    max_files: int = 2000
    max_bytes: int = 32 * 1024 * 1024
    max_declarations: int = 100000
    max_operations: int = 20000
    max_objects: int = 50000
    max_nodes: int = 200000
    max_edges: int = 200000
    max_comparisons: int = 200000
    max_rules: int = 200000
    max_evidence: int = 200000
    max_findings: int = 20000
    max_work: int = 500000
    max_cores: int = 8
    max_response_bytes: int = 200000

    def __post_init__(self):
        for name in (
            "max_files", "max_bytes", "max_declarations", "max_operations",
            "max_objects", "max_nodes", "max_edges", "max_comparisons",
            "max_rules", "max_evidence", "max_findings", "max_work",
            "max_cores", "max_response_bytes",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise RiskV2Error(f"Invalid limit: {name}")

        if not 1 <= self.max_cores <= 8:
            raise RiskV2Error("max_cores must be between 1 and 8")


@dataclass(frozen=True, slots=True)
class PreflightResult:
    """The consolidated preflight result.

    ``highest_observed_severity`` is the maximum severity among the findings.
    It is explicitly an *observed* classification: when coverage is
    incomplete it is **not an upper bound** on the risk of the migration.
    """

    findings: tuple[RiskFinding, ...] = ()
    coverage: tuple[DiagnosticCoverage, ...] = ()
    sources: tuple[DiagnosticSource, ...] = ()
    resources: dict = field(default_factory=dict)
    limitations: tuple[str, ...] = ()
    criticals: int = 0
    sql_executed: bool = False
    database_modified: bool = False
    live_database_verified: bool = False
    independent_audit_performed: bool = False

    def __post_init__(self):
        for name in ("findings", "coverage", "sources", "limitations"):
            value = getattr(self, name)

            if not isinstance(value, tuple):
                raise RiskV2Error(f"{name} must be immutable")

        if not all(
            isinstance(item, RiskFinding) for item in self.findings
        ):
            raise RiskV2Error("Invalid findings")

        if not all(
            isinstance(item, DiagnosticCoverage) for item in self.coverage
        ):
            raise RiskV2Error("Invalid coverage")

        if not all(
            isinstance(item, DiagnosticSource) for item in self.sources
        ):
            raise RiskV2Error("Invalid sources")

        for name in (
            "sql_executed", "database_modified", "live_database_verified",
            "independent_audit_performed",
        ):
            if getattr(self, name) is not False:
                raise RiskV2Error(
                    f"{name} must be False: this core never executes SQL"
                )

        if type(self.criticals) is not int or self.criticals < 0:
            raise RiskV2Error("Invalid critical count")

    # -- derived -----------------------------------------------------------

    def severity_counts(self):
        counts = {str(item): 0 for item in RiskSeverity}

        for finding in self.findings:
            counts[str(finding.severity)] += 1

        return counts

    def highest_observed_severity(self):
        """The maximum severity present, or ``None`` when there is none.

        This is a maximum, never a sum and never a probability.
        """

        order = {str(item): index for index, item in enumerate(RiskSeverity)}
        best = None
        best_index = None

        for finding in self.findings:
            index = order[str(finding.severity)]

            if best_index is None or index < best_index:
                best_index = index
                best = finding.severity

        return best

    def coverage_complete(self):
        return all(
            item.state
            in (
                DiagnosticState.COMPLETE_WITHIN_MODEL,
                DiagnosticState.NOT_APPLICABLE,
            )
            for item in self.coverage
        )

    def coverage_state(self, domain):
        for item in self.coverage:
            if item.domain == domain:
                return item.state

        raise RiskV2Error(f"Unknown coverage domain: {domain}")

    def for_dimension(self, dimension):
        return tuple(
            item for item in self.findings
            if item.dimension == dimension
        )

    def summary(self):
        return {
            "findings": len(self.findings),
            "critical": self.severity_counts()["CRITICAL"],
            "high": self.severity_counts()["HIGH"],
            "medium": self.severity_counts()["MEDIUM"],
            "low": self.severity_counts()["LOW"],
            "info": self.severity_counts()["INFO"],
            "coverage_complete": self.coverage_complete(),
            "domains_reported": len(self.coverage),
        }

    def to_payload(self):
        highest = self.highest_observed_severity()
        complete = self.coverage_complete()

        return {
            "schema_version": "1.0",
            "engine": "migration_preflight_v2",
            "scope": "historical_migrations",
            "status": "ok" if complete else "partial",
            "highest_observed_severity": (
                None if highest is None else str(highest)
            ),
            "highest_observed_severity_is_upper_bound": False,
            "coverage_complete": complete,
            "coverage": [item.as_report() for item in self.coverage],
            "sources": [item.as_report() for item in self.sources],
            "summary": self.summary(),
            "findings": [item.as_report() for item in self.findings],
            "resource_usage": self.resources,
            "limitations": list(self.limitations),
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
            "independent_audit_performed": False,
        }


__all__ = [
    "CORE_NAMES",
    "COVERAGE_DOMAINS",
    "DiagnosticCoverage",
    "DiagnosticLimits",
    "DiagnosticSource",
    "DiagnosticState",
    "PreflightResult",
    "RiskConfidence",
    "RiskDimension",
    "RiskEvidence",
    "RiskFinding",
    "RiskRecommendation",
    "RiskSeverity",
    "RiskV2Error",
]
