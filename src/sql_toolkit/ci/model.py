"""Immutable contracts for the Migrivex CI layer (Phase 04).

The CI layer is deliberately small and honest about what it knows. It never
infers live database state, never turns a hypothesis into a confirmed fact,
and never presents a partial analysis as a safety approval.

Two independent axes are kept for every finding:

- :class:`Severity` — the consequence class if the finding is real.
- confidence — how firmly the finding is established, reusing the engine's
  own vocabulary rather than inventing a new one.

The outcome (:class:`CiOutcome`) is the *policy* result, which is distinct
from "an analysis ran" and from "findings were present".
"""

from dataclasses import dataclass, field
from enum import StrEnum


class CiError(ValueError):
    """A CI request or value is malformed."""


class ChangeKind(StrEnum):
    """How a migration file changed between two revisions."""

    ADDED = "added"
    MODIFIED = "modified"
    REMOVED = "removed"
    RENAMED = "renamed"


class Severity(StrEnum):
    """Consequence class, ordered by relevance.

    The order is for choosing the highest observed severity and for policy
    thresholds only. It is never summed or turned into a score.
    """

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"

    @property
    def rank(self):
        return _SEVERITY_ORDER[self]


_SEVERITY_ORDER = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}


class PolicyMode(StrEnum):
    """What the run does with the findings it observed.

    ``REPORT_ONLY`` never fails on findings; it fails only on an operational
    error or an invalid configuration. The two ``fail-on-*`` modes fail when a
    finding at or above the threshold is observed. None of them ever treat a
    partial analysis as approval.
    """

    REPORT_ONLY = "report-only"
    FAIL_ON_HIGH = "fail-on-high"
    FAIL_ON_CRITICAL = "fail-on-critical"


class CiOutcome(StrEnum):
    """The stable, documented result of one run.

    Each value maps to a fixed exit code in :mod:`engine`. They are separate
    so a consumer can tell "analysis completed and passed" apart from
    "analysis was partial" and from "policy was violated".
    """

    PASSED = "passed"
    POLICY_VIOLATION = "policy-violation"
    PARTIAL = "partial"
    SETUP_ERROR = "setup-error"
    USAGE_ERROR = "usage-error"


@dataclass(frozen=True, slots=True)
class FindingLocation:
    """A concrete, verifiable location for a finding.

    ``path`` is repository-relative and always uses ``/`` separators. ``line``
    and ``column`` are 1-based. A location with ``line == 0`` means the
    finding could not be tied to a line and must not be rendered as if it
    were.
    """

    path: str
    line: int = 0
    column: int = 0

    def __post_init__(self):
        if not isinstance(self.path, str) or not self.path:
            raise CiError("Finding location path required")

        if "\\" in self.path:
            raise CiError("Finding location path must use / separators")

        if self.path.startswith("/") or ".." in self.path.split("/"):
            raise CiError("Finding location path must be repository-relative")

        if type(self.line) is not int or self.line < 0:
            raise CiError("Invalid finding line")

        if type(self.column) is not int or self.column < 0:
            raise CiError("Invalid finding column")

    @property
    def has_line(self):
        return self.line >= 1

    def as_report(self):
        return {
            "path": self.path,
            "line": self.line,
            "column": self.column,
        }


@dataclass(frozen=True, slots=True)
class Finding:
    """One CI finding derived from an engine result.

    ``fingerprint`` is a deterministic identifier derived from the structural
    identity of the finding, so two runs over the same input yield the same
    value and two different findings never share one.
    """

    rule_id: str
    severity: Severity
    confidence: str
    message: str
    subject: str = ""
    dimension: str = ""
    location: FindingLocation | None = None
    fingerprint: str = ""

    def __post_init__(self):
        if not isinstance(self.rule_id, str) or not self.rule_id:
            raise CiError("Finding rule_id required")

        if not isinstance(self.severity, Severity):
            raise CiError("Finding severity must be a Severity")

        if not isinstance(self.message, str) or not self.message:
            raise CiError("Finding message required")

        if self.location is not None and not isinstance(
            self.location, FindingLocation,
        ):
            raise CiError("Invalid finding location")

    def as_report(self):
        return {
            "rule_id": self.rule_id,
            "severity": str(self.severity),
            "confidence": self.confidence,
            "message": self.message,
            "subject": self.subject,
            "dimension": self.dimension,
            "location": (
                None if self.location is None else self.location.as_report()
            ),
            "fingerprint": self.fingerprint,
        }


@dataclass(frozen=True, slots=True)
class ChangedMigration:
    """One migration file the change set touches, with its content per side.

    ``content`` is the head-side text (``None`` when the file was removed).
    ``base_content`` is the base-side text (``None`` when the file was added).
    The content is never executed; it is data.
    """

    path: str
    kind: ChangeKind
    content: str | None = None
    base_content: str | None = None
    old_path: str | None = None

    def __post_init__(self):
        if not isinstance(self.path, str) or not self.path:
            raise CiError("Changed migration path required")

        if not isinstance(self.kind, ChangeKind):
            raise CiError("Changed migration kind must be a ChangeKind")

        if self.kind == ChangeKind.RENAMED and (
            not isinstance(self.old_path, str) or not self.old_path
        ):
            raise CiError("Renamed migration requires old_path")

        if self.content is not None and not isinstance(self.content, str):
            raise CiError("Changed migration content must be text")

        if self.base_content is not None and not isinstance(
            self.base_content, str,
        ):
            raise CiError("Changed migration base_content must be text")

    def as_report(self):
        return {
            "path": self.path,
            "kind": str(self.kind),
            "old_path": self.old_path,
            "head_bytes": (
                None if self.content is None
                else len(self.content.encode("utf-8"))
            ),
            "base_bytes": (
                None if self.base_content is None
                else len(self.base_content.encode("utf-8"))
            ),
        }


@dataclass(frozen=True, slots=True)
class ChangeSet:
    """The result of comparing two revisions over the authorized directories.

    ``complete`` is ``False`` when the history could not be fully walked (for
    example a shallow clone without the base commit); the reasons are kept so
    a caller can state the limitation instead of implying a full comparison.
    """

    base: str
    head: str
    migration_directory: str
    changes: tuple[ChangedMigration, ...] = ()
    complete: bool = True
    reasons: tuple[str, ...] = ()
    shallow: bool = False

    def __post_init__(self):
        for name in ("base", "head", "migration_directory"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                raise CiError(f"ChangeSet {name} required")

        if not isinstance(self.changes, tuple):
            raise CiError("ChangeSet changes must be immutable")

        if self.complete and self.reasons:
            raise CiError("A complete change set cannot have reasons")

        if not self.complete and not self.reasons:
            raise CiError("An incomplete change set requires a reason")

    def of_kind(self, kind):
        return tuple(item for item in self.changes if item.kind == kind)

    @property
    def added(self):
        return self.of_kind(ChangeKind.ADDED)

    @property
    def modified(self):
        return self.of_kind(ChangeKind.MODIFIED)

    @property
    def removed(self):
        return self.of_kind(ChangeKind.REMOVED)

    @property
    def renamed(self):
        return self.of_kind(ChangeKind.RENAMED)

    def as_report(self):
        return {
            "base": self.base,
            "head": self.head,
            "migration_directory": self.migration_directory,
            "changes": [item.as_report() for item in self.changes],
            "added": len(self.added),
            "modified": len(self.modified),
            "removed": len(self.removed),
            "renamed": len(self.renamed),
            "complete": self.complete,
            "reasons": list(self.reasons),
            "shallow": self.shallow,
        }


@dataclass(frozen=True, slots=True)
class CiResult:
    """The complete result of one CI run, ready to serialize.

    ``status`` distinguishes a completed analysis (``ok``/``partial``) from a
    blocked one; ``outcome`` carries the policy verdict. Findings, coverage
    and the checked revisions are preserved verbatim so a consumer never has
    to guess.
    """

    base: str
    head: str
    policy: PolicyMode
    outcome: CiOutcome
    status: str
    findings: tuple[Finding, ...] = ()
    changed: tuple[ChangedMigration, ...] = ()
    coverage_complete: bool = False
    highest_observed_severity: Severity | None = None
    limitations: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    severity_counts: dict = field(default_factory=dict)
    reason: str | None = None

    def __post_init__(self):
        if not isinstance(self.policy, PolicyMode):
            raise CiError("CiResult policy must be a PolicyMode")

        if not isinstance(self.outcome, CiOutcome):
            raise CiError("CiResult outcome must be a CiOutcome")

        if self.status not in ("ok", "partial", "blocked"):
            raise CiError("CiResult status must be ok, partial or blocked")

        for name in ("findings", "changed", "limitations", "reasons"):
            if not isinstance(getattr(self, name), tuple):
                raise CiError(f"CiResult {name} must be immutable")

        if self.highest_observed_severity is not None and not isinstance(
            self.highest_observed_severity, Severity,
        ):
            raise CiError("Invalid highest_observed_severity")

    def as_report(self):
        return {
            "tool": "migrivex-ci",
            "policy": str(self.policy),
            "outcome": str(self.outcome),
            "status": self.status,
            "base": self.base,
            "head": self.head,
            "reason": self.reason,
            "changed": [item.as_report() for item in self.changed],
            "findings": [item.as_report() for item in self.findings],
            "finding_count": len(self.findings),
            "severity_counts": dict(self.severity_counts),
            "coverage_complete": self.coverage_complete,
            "highest_observed_severity": (
                None if self.highest_observed_severity is None
                else str(self.highest_observed_severity)
            ),
            "limitations": list(self.limitations),
            "reasons": list(self.reasons),
            "sql_executed": False,
            "database_modified": False,
            "database_connected": False,
        }


__all__ = [
    "ChangeKind",
    "ChangeSet",
    "ChangedMigration",
    "CiError",
    "CiOutcome",
    "CiResult",
    "Finding",
    "FindingLocation",
    "PolicyMode",
    "Severity",
]
