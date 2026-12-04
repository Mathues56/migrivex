"""Developer Experience contracts (Phase 01).

Immutable records for the local diagnostics surface: environment checks,
capability discovery, project detection and cache inspection. Nothing here
executes SQL, contacts a database, reads credentials or sends telemetry.

The states are deliberately explicit. ``PASS`` means the check ran and its
evidence supports the claim; ``SKIPPED`` means it did not run and the reason
is recorded. A check is never reported as ``PASS`` because a module merely
imported.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class DevError(ValueError):
    """A Developer Experience contract was violated."""


class CheckState(StrEnum):
    """Outcome of one diagnostic check."""

    PASS = "pass"
    WARNING = "warning"
    FAIL = "fail"
    SKIPPED = "skipped"
    NOT_APPLICABLE = "not_applicable"


class CheckCategory(StrEnum):
    """Grouping used by the human report."""

    RUNTIME = "runtime"
    PACKAGE = "package"
    ENGINE = "engine"
    TOOLING = "tooling"
    PROJECT = "project"
    CACHE = "cache"
    DISTRIBUTION = "distribution"


class EngineAvailability(StrEnum):
    """How much is known about one engine.

    ``IMPORTED`` only means the module imported; it is never evidence that
    the engine runs correctly.
    """

    IMPORTED = "imported"
    FUNCTIONAL = "functional"
    UNAVAILABLE = "unavailable"
    NOT_CHECKED = "not_checked"


@dataclass(frozen=True, slots=True)
class CheckResult:
    """One diagnostic finding."""

    check_id: str
    category: CheckCategory
    state: CheckState
    summary: str
    evidence: tuple[tuple[str, str], ...] = ()
    recommendation: str | None = None

    def __post_init__(self):
        if not isinstance(self.check_id, str) or not self.check_id:
            raise DevError("Check id required")

        if not isinstance(self.summary, str) or not self.summary:
            raise DevError("Check summary required")

        if not isinstance(self.category, CheckCategory):
            raise DevError("CheckCategory required")

        if not isinstance(self.state, CheckState):
            raise DevError("CheckState required")

        if not isinstance(self.evidence, tuple):
            raise DevError("Evidence must be a tuple")

    def as_report(self):
        return {
            "id": self.check_id,
            "category": str(self.category),
            "state": str(self.state),
            "summary": self.summary,
            "evidence": [
                {"name": name, "value": value}
                for name, value in self.evidence
            ],
            "recommendation": self.recommendation,
        }


@dataclass(frozen=True, slots=True)
class DoctorReport:
    """The doctor envelope."""

    checks: tuple[CheckResult, ...]
    scope: str = "local"
    deep: bool = False
    limitations: tuple[str, ...] = ()

    def as_report(self):
        counts = {str(state): 0 for state in CheckState}

        for check in self.checks:
            counts[str(check.state)] += 1

        return {
            "tool": "migrivex",
            "command": "doctor",
            "scope": self.scope,
            "deep": self.deep,
            "status": self._status(counts),
            "counts": counts,
            "checks": [check.as_report() for check in self.checks],
            "limitations": list(self.limitations),
            "network_accessed": False,
            "credentials_collected": False,
            "telemetry_sent": False,
            "sql_executed": False,
            "database_modified": False,
        }

    def _status(self, counts):
        if counts[str(CheckState.FAIL)]:
            return "fail"

        if counts[str(CheckState.WARNING)]:
            return "warning"

        return "pass"


@dataclass(frozen=True, slots=True)
class OptionalDependency:
    """A dependency that is optional for the core install."""

    name: str
    purpose: str
    available: bool
    required: bool = False

    def as_report(self):
        return {
            "name": self.name,
            "purpose": self.purpose,
            "available": self.available,
            "required": self.required,
        }


@dataclass(frozen=True, slots=True)
class EngineCapability:
    """One engine as discovered from the installed package."""

    key: str
    name: str
    module: str
    entry_point: str
    availability: EngineAvailability
    commands: tuple[str, ...] = ()
    mcp_tools: tuple[str, ...] = ()

    def as_report(self):
        return {
            "key": self.key,
            "name": self.name,
            "module": self.module,
            "entry_point": self.entry_point,
            "availability": str(self.availability),
            "commands": list(self.commands),
            "mcp_tools": list(self.mcp_tools),
        }


@dataclass(frozen=True, slots=True)
class CapabilityReport:
    """The info envelope, derived from live interfaces."""

    version: str
    python_version: str
    engines: tuple[EngineCapability, ...]
    commands: tuple[str, ...]
    mcp_tools: tuple[str, ...]
    optional_dependencies: tuple[OptionalDependency, ...] = ()
    contracts: tuple[tuple[str, str], ...] = ()
    limitations: tuple[str, ...] = ()

    def as_report(self):
        return {
            "tool": "migrivex",
            "command": "info",
            "version": self.version,
            "python_version": self.python_version,
            "engines": [engine.as_report() for engine in self.engines],
            "commands": list(self.commands),
            "mcp_tools": list(self.mcp_tools),
            "optional_dependencies": [
                dep.as_report() for dep in self.optional_dependencies
            ],
            "contracts": [
                {"name": name, "version": value}
                for name, value in self.contracts
            ],
            "limitations": list(self.limitations),
            "network_accessed": False,
            "sql_executed": False,
            "database_modified": False,
        }


@dataclass(frozen=True, slots=True)
class DetectedProject:
    """A project layout discovered on disk (evidence-backed)."""

    root: str
    kind: str
    migration_directories: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    config_present: bool = False

    def as_report(self):
        return {
            "root": self.root,
            "kind": self.kind,
            "migration_directories": list(self.migration_directories),
            "evidence": list(self.evidence),
            "config_present": self.config_present,
        }


@dataclass(frozen=True, slots=True)
class InitPlan:
    """A proposed, non-applied initialization change."""

    project: DetectedProject
    config_path: str
    config_contents: str
    created: bool
    reason: str | None = None
    applied: bool = False

    def as_report(self):
        return {
            "project": self.project.as_report(),
            "config_path": self.config_path,
            "config_contents": self.config_contents,
            "would_create": self.created,
            "applied": self.applied,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class CacheSummary:
    """Read-only description of the on-disk cache."""

    available: bool
    location: str | None = None
    record_count: int = 0
    total_bytes: int = 0
    schema_versions: tuple[int, ...] = ()
    compatible: bool = True
    integrity: str = "unknown"
    reasons: tuple[str, ...] = ()

    def as_report(self):
        return {
            "available": self.available,
            "location": self.location,
            "records": self.record_count,
            "total_bytes": self.total_bytes,
            "schema_versions": list(self.schema_versions),
            "compatible": self.compatible,
            "integrity": self.integrity,
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True, slots=True)
class ConfigReport:
    """The validated state of a ``migrivex.json`` file.

    ``found`` says the file exists; ``valid`` says it parsed and matched the
    contract. A found-but-invalid file is reported honestly rather than
    repaired or ignored.
    """

    found: bool
    path: str
    project_kind: str | None = None
    schema_version: int | None = None
    migration_directories: tuple[tuple[str, bool], ...] = ()
    valid: bool = False
    reason: str | None = None

    def as_report(self):
        return {
            "tool": "migrivex",
            "command": "config",
            "found": self.found,
            "path": self.path,
            "project_kind": self.project_kind,
            "schema_version": self.schema_version,
            "migration_directories": [
                {"path": path, "exists": exists}
                for path, exists in self.migration_directories
            ],
            "valid": self.valid,
            "reason": self.reason,
            "network_accessed": False,
            "credentials_collected": False,
            "telemetry_sent": False,
            "sql_executed": False,
            "database_modified": False,
        }


@dataclass(frozen=True, slots=True)
class DistributionInfo:
    """Installed distribution metadata, read from installed files only."""

    name: str
    version: str
    requires_python: str | None = None
    entry_points: tuple[tuple[str, str], ...] = ()
    dependencies: tuple[str, ...] = ()
    optional_dependencies: tuple[str, ...] = ()
    license: str | None = None
    metadata_ok: bool = True
    reasons: tuple[str, ...] = field(default_factory=tuple)

    def as_report(self):
        return {
            "name": self.name,
            "version": self.version,
            "requires_python": self.requires_python,
            "entry_points": [
                {"name": name, "target": target}
                for name, target in self.entry_points
            ],
            "dependencies": list(self.dependencies),
            "optional_dependencies": list(self.optional_dependencies),
            "license": self.license,
            "metadata_ok": self.metadata_ok,
            "reasons": list(self.reasons),
        }


__all__ = [
    "CacheSummary",
    "CapabilityReport",
    "CheckCategory",
    "CheckResult",
    "CheckState",
    "ConfigReport",
    "DetectedProject",
    "DevError",
    "DistributionInfo",
    "DoctorReport",
    "EngineAvailability",
    "EngineCapability",
    "InitPlan",
    "OptionalDependency",
]
