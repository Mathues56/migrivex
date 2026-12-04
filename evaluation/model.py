"""Immutable records for the evaluation framework.

Every record is explicit about what it does and does not claim. In particular:

- A :class:`GroundTruthLabel` carries a :class:`TruthStatus` so an expectation
  is never presented as confirmed reference truth when it is not.
- A :class:`Metric` carries its sample count and can be ``None`` (not
  applicable) rather than a fabricated zero.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class Tier(StrEnum):
    """Dataset category. Real and synthetic tiers are never aggregated."""

    A = "A"  # small real projects/examples
    B = "B"  # intermediate real complexity
    C = "C"  # broad SQL history, complex relations
    D = "D"  # synthetic stress / limitation / failure scenarios


class SourceKind(StrEnum):
    """Whether a dataset is real upstream material or ours."""

    REAL = "real"
    SYNTHETIC = "synthetic"


class TruthStatus(StrEnum):
    """How firm a ground-truth label is.

    ``CONFIRMED`` is checked against an independent anchor (a specification, a
    manual review, a verifiable fixture, or a second parser's output).
    ``PARTIAL`` covers only part of the evaluated fact. ``UNVERIFIED`` is a
    documented expectation, never to be reported as truth. ``NOT_EVALUABLE``
    marks a case static analysis cannot decide.
    """

    CONFIRMED = "confirmed"
    PARTIAL = "partial"
    UNVERIFIED = "unverified"
    NOT_EVALUABLE = "not-evaluable"


class DefectClass(StrEnum):
    """Classification of a problem discovered during evaluation."""

    ENGINE = "engine-defect"
    EVALUATION = "evaluation-defect"
    GROUND_TRUTH = "ground-truth-defect"
    UNSUPPORTED = "unsupported-capability"
    DATASET = "dataset-incompatibility"
    ENVIRONMENT = "environmental-limitation"


@dataclass(frozen=True, slots=True)
class DatasetManifest:
    """A pinned, licensed dataset the framework may evaluate.

    ``files`` and ``bytes`` are the counts of the migration files actually
    evaluated; ``sha256`` is a content hash of the concatenated, sorted files
    so a run can prove it saw the same bytes as a prior run.
    """

    name: str
    source_kind: SourceKind
    tier: Tier
    url: str
    license: str
    commit: str
    directories: tuple[str, ...]
    ordering: str
    sql_characteristics: tuple[str, ...]
    limitations: tuple[str, ...]
    files: int
    bytes: int
    sha256: str
    notes: str = ""

    def __post_init__(self):
        if not self.name or not isinstance(self.name, str):
            raise ValueError("Dataset name required")
        if not isinstance(self.source_kind, SourceKind):
            raise ValueError("source_kind must be SourceKind")
        if not isinstance(self.tier, Tier):
            raise ValueError("tier must be Tier")
        if self.files < 0 or self.bytes < 0:
            raise ValueError("file/byte counts must be non-negative")
        if len(self.sha256) != 64:
            raise ValueError("sha256 must be a hex digest")

    def as_report(self):
        return {
            "name": self.name,
            "source_kind": str(self.source_kind),
            "tier": str(self.tier),
            "url": self.url,
            "license": self.license,
            "commit": self.commit,
            "directories": list(self.directories),
            "ordering": self.ordering,
            "sql_characteristics": list(self.sql_characteristics),
            "limitations": list(self.limitations),
            "files": self.files,
            "bytes": self.bytes,
            "sha256": self.sha256,
            "notes": self.notes,
        }


@dataclass(frozen=True, slots=True)
class GroundTruthLabel:
    """One expected fact, with its firmness and the case it belongs to.

    ``case`` names the evaluation case (for example ``"AST-TABLE-001"``).
    ``expected`` is the fact in a form the metric layer compares. ``kind``
    labels the fact family (``object``, ``edge``, ``finding``, ...).
    """

    case: str
    kind: str
    expected: object
    status: TruthStatus
    note: str = ""

    def __post_init__(self):
        if not self.case or not isinstance(self.case, str):
            raise ValueError("Ground truth case required")
        if not self.kind or not isinstance(self.kind, str):
            raise ValueError("Ground truth kind required")
        if not isinstance(self.status, TruthStatus):
            raise ValueError("status must be TruthStatus")

    def as_report(self):
        return {
            "case": self.case,
            "kind": self.kind,
            "expected": self.expected,
            "status": str(self.status),
            "note": self.note,
        }


@dataclass(frozen=True, slots=True)
class Metric:
    """A single metric with its sample count.

    ``value`` is ``None`` when the metric is not applicable (for example a
    precision with an empty denominator). That is deliberately distinct from
    ``0.0``.
    """

    name: str
    value: float | None
    samples: int
    detail: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.name:
            raise ValueError("Metric name required")
        if self.samples < 0:
            raise ValueError("sample count must be non-negative")
        if self.value is not None and not isinstance(self.value, (int, float)):
            raise ValueError("metric value must be numeric or None")

    @property
    def applicable(self):
        return self.value is not None

    def as_report(self):
        return {
            "name": self.name,
            "value": self.value,
            "applicable": self.applicable,
            "samples": self.samples,
            "detail": dict(self.detail),
        }


@dataclass(frozen=True, slots=True)
class EngineObservation:
    """Raw observation produced by one runner for one dataset/case.

    ``facts`` is runner-specific structured output the metric layer consumes.
    ``error`` is set (and ``ok`` false) when the runner failed; a failure is
    recorded and classified, never silently turned into a pass.
    """

    engine: str
    dataset: str
    ok: bool
    facts: dict = field(default_factory=dict)
    error: str | None = None
    defect_class: DefectClass | None = None
    elapsed_ms: float | None = None

    def as_report(self):
        return {
            "engine": self.engine,
            "dataset": self.dataset,
            "ok": self.ok,
            "facts": dict(self.facts),
            "error": self.error,
            "defect_class": (
                None if self.defect_class is None else str(self.defect_class)
            ),
            "elapsed_ms": self.elapsed_ms,
        }


@dataclass(frozen=True, slots=True)
class Scenario:
    """A synthetic or targeted evaluation scenario.

    ``migrations`` maps filename to SQL text. ``expectations`` are the labels
    the runner is checked against.
    """

    name: str
    description: str
    migrations: tuple[tuple[str, str], ...]
    expectations: tuple[GroundTruthLabel, ...]
    tags: tuple[str, ...] = ()

    def as_report(self):
        return {
            "name": self.name,
            "description": self.description,
            "migrations": [name for name, _ in self.migrations],
            "expectations": [item.as_report() for item in self.expectations],
            "tags": list(self.tags),
        }


__all__ = [
    "DatasetManifest",
    "DefectClass",
    "EngineObservation",
    "GroundTruthLabel",
    "Metric",
    "Scenario",
    "SourceKind",
    "Tier",
    "TruthStatus",
]
