"""Context Assembly contracts (Context Optimizer V3, Core 08).

An assembled result is a *bounded view* for an agent, not the internal
reports. It says what it contains, what it could not establish, and what it
never verified. ``COMPLETE_WITHIN_MODEL`` means every section the task
required fit and was verified against the emitted bytes; it does **not** mean
the model knows everything about the PostgreSQL schema, nor that any live
database was inspected.

Nothing here executes SQL or connects to a database.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .limits import TaskV3Error


class ContextStatus(StrEnum):
    COMPLETE_WITHIN_MODEL = "complete_within_model"
    PARTIAL = "partial"
    EMPTY = "empty"
    INVALID_REQUEST = "invalid_request"
    RESOURCE_LIMIT = "resource_limit"
    TOKENIZER_UNAVAILABLE = "tokenizer_unavailable"


class SectionKind(StrEnum):
    TASK = "task"
    TARGETS = "targets"
    STRUCTURAL = "structural"
    DEPENDENCIES = "dependencies"
    SECURITY = "security"
    INTEGRITY = "integrity"
    MIGRATION = "migration"
    HISTORICAL = "historical"
    EVIDENCE = "evidence"
    UNMET = "unmet"
    COVERAGE = "coverage"
    LIMITATIONS = "limitations"
    RESOURCES = "resources"


#: Sections that must never be dropped from a completed result.
MANDATORY_SECTIONS = frozenset({
    SectionKind.TASK,
    SectionKind.COVERAGE,
    SectionKind.LIMITATIONS,
})


@dataclass(frozen=True, slots=True)
class ContextRequest:
    """A validated request: text or structured, plus options."""

    request: str | dict
    project: str

    def __post_init__(self):
        if isinstance(self.request, str):
            if not self.request.strip():
                raise TaskV3Error("Request text required")
        elif isinstance(self.request, dict):
            if not self.request:
                raise TaskV3Error("Structured request required")
        else:
            raise TaskV3Error("Request must be text or an object")

        if not isinstance(self.project, str) or not self.project:
            raise TaskV3Error("Project required")


@dataclass(frozen=True, slots=True)
class ContextOptions:
    """Optional settings for one assembly run."""

    token_budget: int = 4096
    max_output_bytes: int = 200000
    count_mode: str = "estimated"
    use_cache: bool = False
    cache_root: str | None = None
    enable_security: bool = False
    enable_preflight: bool = False
    enable_recovery: bool = True
    max_work: int = 2000000

    def __post_init__(self):
        if type(self.token_budget) is not int or self.token_budget < 1:
            raise TaskV3Error("Invalid token budget")

        if type(self.max_output_bytes) is not int or self.max_output_bytes < 1:
            raise TaskV3Error("Invalid output byte limit")

        if self.count_mode not in ("estimated", "exact", "byte_only"):
            raise TaskV3Error("Invalid count mode")

        for name in ("use_cache", "enable_security", "enable_preflight",
                     "enable_recovery"):
            if type(getattr(self, name)) is not bool:
                raise TaskV3Error(f"Invalid {name} flag")

        if self.max_work < 1:
            raise TaskV3Error("Invalid max work")


@dataclass(frozen=True, slots=True)
class ContextLimits:
    """Global limits shared by every stage of one assembly run."""

    max_files: int = 10000
    max_input_bytes: int = 256 * 1024 * 1024
    max_units: int = 20000
    max_facts: int = 100000
    max_work: int = 2000000
    max_output_bytes: int = 200000
    max_recovery_attempts: int = 2
    max_sections: int = 13

    def __post_init__(self):
        for name in (
            "max_files", "max_input_bytes", "max_units", "max_facts",
            "max_work", "max_output_bytes", "max_recovery_attempts",
            "max_sections",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid context limit: {name}")

        if self.max_output_bytes < 1 or self.max_units < 1:
            raise TaskV3Error("Context limits must be positive")


@dataclass(frozen=True, slots=True)
class ContextReference:
    """A pointer to where a fact was declared."""

    file: str
    line: int
    column: int

    def __post_init__(self):
        if not isinstance(self.file, str) or not self.file:
            raise TaskV3Error("Reference file required")

        for name in ("line", "column"):
            value = getattr(self, name)

            if type(value) is not int or value < 1:
                raise TaskV3Error(f"Invalid reference {name}")

    def as_report(self):
        return {"file": self.file, "line": self.line, "column": self.column}


@dataclass(frozen=True, slots=True)
class ContextSection:
    """One section of the assembled context."""

    kind: SectionKind
    title: str
    items: tuple[str, ...] = ()
    references: tuple[ContextReference, ...] = ()
    complete: bool = True

    def __post_init__(self):
        if not isinstance(self.kind, SectionKind):
            raise TaskV3Error("SectionKind required")

        if not isinstance(self.title, str) or not self.title:
            raise TaskV3Error("Section title required")

        if not isinstance(self.items, tuple) or not all(
            isinstance(item, str) for item in self.items
        ):
            raise TaskV3Error("Section items must be strings")

        if not isinstance(self.references, tuple) or not all(
            isinstance(item, ContextReference)
            for item in self.references
        ):
            raise TaskV3Error("Section references must be ContextReference")

        if type(self.complete) is not bool:
            raise TaskV3Error("Invalid section completeness")

    def byte_size(self):
        return len(
            "\n".join(self.items).encode("utf-8")
        )


@dataclass(frozen=True, slots=True)
class ContextMetadata:
    """Identity of the run: what was analyzed and how."""

    project: str
    intents: tuple[str, ...] = ()
    targets: tuple[str, ...] = ()
    files: int = 0
    count_mode: str = "estimated"
    cache_used: bool = False

    def as_report(self):
        return {
            "project": self.project,
            "intents": list(self.intents),
            "targets": list(self.targets),
            "files": self.files,
            "count_mode": self.count_mode,
            "cache_used": self.cache_used,
        }


@dataclass(frozen=True, slots=True)
class ContextCoverage:
    """What the assembled context covers, and where it does not."""

    complete: bool
    reasons: tuple[str, ...] = ()
    dimensions: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise TaskV3Error("Invalid coverage completeness")

        if self.complete and self.reasons:
            raise TaskV3Error("Complete coverage cannot carry a reason")

        if not self.complete and not self.reasons:
            raise TaskV3Error("Incomplete coverage requires a reason")

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "dimensions": dict(self.dimensions),
        }


@dataclass(frozen=True, slots=True)
class ContextStatistics:
    """Measured sizes of the run, with modes stated."""

    output_bytes: int = 0
    output_characters: int = 0
    original_bytes: int = 0
    selected_tokens: int | None = None
    token_mode: str = "estimated"
    token_limit_verified: bool = False
    provider_equivalent: bool = False

    def __post_init__(self):
        for name in (
            "output_bytes", "output_characters", "original_bytes",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid statistic: {name}")

        if self.selected_tokens is not None and (
            type(self.selected_tokens) is not int or self.selected_tokens < 0
        ):
            raise TaskV3Error("Invalid token statistic")

    def byte_reduction(self):
        if self.original_bytes <= 0:
            return None

        if self.output_bytes >= self.original_bytes:
            return 0.0

        return 1 - self.output_bytes / self.original_bytes

    def as_report(self):
        return {
            "output_bytes": self.output_bytes,
            "output_characters": self.output_characters,
            "original_bytes": self.original_bytes,
            "selected_tokens": self.selected_tokens,
            "token_mode": self.token_mode,
            "token_limit_verified": self.token_limit_verified,
            "provider_equivalent": self.provider_equivalent,
            "byte_reduction": self.byte_reduction(),
        }


@dataclass(frozen=True, slots=True)
class ContextDecision:
    """One recorded decision, with the stage that made it."""

    stage: str
    decision: str
    reason: str

    def __post_init__(self):
        for name in ("stage", "decision", "reason"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise TaskV3Error(f"Decision {name} required")

    def as_report(self):
        return {
            "stage": self.stage,
            "decision": self.decision,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class ContextResult:
    """The assembled, verified context delivered to a consumer."""

    status: ContextStatus
    metadata: ContextMetadata
    sections: tuple[ContextSection, ...]
    coverage: ContextCoverage
    statistics: ContextStatistics
    requirements: tuple[tuple[str, str], ...] = ()
    decisions: tuple[ContextDecision, ...] = ()
    limitations: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)
    recovery: tuple[dict, ...] = ()
    duration_ms: int = 0

    def __post_init__(self):
        if not isinstance(self.status, ContextStatus):
            raise TaskV3Error("ContextStatus required")

        if not isinstance(self.metadata, ContextMetadata):
            raise TaskV3Error("ContextMetadata required")

        if not isinstance(self.sections, tuple) or not all(
            isinstance(item, ContextSection) for item in self.sections
        ):
            raise TaskV3Error("Invalid sections")

        if not isinstance(self.coverage, ContextCoverage):
            raise TaskV3Error("ContextCoverage required")

        if not isinstance(self.statistics, ContextStatistics):
            raise TaskV3Error("ContextStatistics required")

    def section(self, kind):
        for item in self.sections:
            if item.kind is kind:
                return item

        return None

    def as_report(self):
        return {
            "status": str(self.status),
            "metadata": self.metadata.as_report(),
            "sections": [
                {
                    "kind": str(item.kind),
                    "title": item.title,
                    "items": list(item.items),
                    "references": [
                        ref.as_report() for ref in item.references
                    ],
                    "complete": item.complete,
                }
                for item in self.sections
            ],
            "coverage": self.coverage.as_report(),
            "statistics": self.statistics.as_report(),
            "requirements": [
                {"id": item[0], "status": item[1]}
                for item in self.requirements
            ],
            "decisions": [item.as_report() for item in self.decisions],
            "limitations": list(self.limitations),
            "resources": dict(self.resources),
            "recovery": [dict(item) for item in self.recovery],
            "duration_ms": self.duration_ms,
        }


__all__ = [
    "MANDATORY_SECTIONS",
    "ContextCoverage",
    "ContextDecision",
    "ContextLimits",
    "ContextMetadata",
    "ContextOptions",
    "ContextReference",
    "ContextRequest",
    "ContextResult",
    "ContextSection",
    "ContextStatistics",
    "ContextStatus",
    "SectionKind",
]
