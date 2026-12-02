"""Context Correlation contracts (Engine 06, Core 04).

Correlation relates a reported error to facts the earlier engines already
established. It never re-derives a fact, never builds a second graph or
parser, and never treats a lexical match as an identity match.

Every matched fact is labelled by how sure the match is. ``EXACT_MATCH``
means an identity resolved exactly; ``PARTIAL_MATCH`` means only part of the
identity is known; ``AMBIGUOUS`` means more than one admitted object fits.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .limits import ErrorV2Error


class CorrelationStatus(StrEnum):
    EXACT_MATCH = "exact_match"
    PARTIAL_MATCH = "partial_match"
    AMBIGUOUS = "ambiguous"
    UNRESOLVED = "unresolved"
    CONTRADICTED = "contradicted"
    UNSUPPORTED = "unsupported"
    NOT_RUN = "not_run"


class CorrelationSource(StrEnum):
    """Which engine a fact came from."""

    AST = "ast"
    GRAPH = "graph"
    SECURITY = "security"
    PREFLIGHT = "preflight"
    CONTEXT = "context"
    SUPPLIED = "supplied"


#: Dimensions that are reported separately, never merged.
CORRELATION_DIMENSIONS = (
    "ast",
    "graph",
    "security",
    "preflight",
    "context",
)


@dataclass(frozen=True, slots=True)
class CorrelationTarget:
    """The identity a correlation is about."""

    text: str
    kind: str | None = None
    schema: str | None = None
    name: str | None = None
    subobject: str | None = None
    generation: int | None = None
    quoted: bool = False

    def __post_init__(self):
        if not isinstance(self.text, str) or not self.text:
            raise ErrorV2Error("Correlation target text required")

    def qualified(self):
        parts = [self.schema, self.name]

        if self.subobject is not None:
            parts.append(self.subobject)

        return ".".join(part for part in parts if part)

    def as_report(self):
        return {"target": self.qualified() or self.text}

    def identity_key(self):
        return (
            self.kind or "",
            self.schema or "",
            self.name or self.text,
            self.subobject or "",
            -1 if self.generation is None else self.generation,
            self.quoted,
        )


@dataclass(frozen=True, slots=True)
class CorrelationFact:
    """One fact one engine established about a target."""

    source: CorrelationSource
    statement: str
    detail: str = ""
    reference: tuple | None = None

    def __post_init__(self):
        if not isinstance(self.source, CorrelationSource):
            raise ErrorV2Error("CorrelationSource required")

        if not isinstance(self.statement, str) or not self.statement:
            raise ErrorV2Error("Correlation fact statement required")

    def as_report(self):
        return {
            "source": str(self.source),
            "statement": self.statement,
            "detail": self.detail,
            "reference": (
                None if self.reference is None
                else list(self.reference)
            ),
        }


@dataclass(frozen=True, slots=True)
class CorrelationEvidence:
    """A fact tied to the match status it produced."""

    fact: CorrelationFact
    status: CorrelationStatus
    reason: str

    def as_report(self):
        return {
            **self.fact.as_report(),
            "status": str(self.status),
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class CorrelationMatch:
    """Per-dimension correlation result for one target."""

    dimension: str
    target: CorrelationTarget
    status: CorrelationStatus
    reason: str
    facts: tuple[CorrelationFact, ...] = ()

    def __post_init__(self):
        if not isinstance(self.status, CorrelationStatus):
            raise ErrorV2Error("CorrelationStatus required")

        if not isinstance(self.facts, tuple) or not all(
            isinstance(item, CorrelationFact) for item in self.facts
        ):
            raise ErrorV2Error("Invalid correlation facts")

    def as_report(self):
        return {
            "dimension": self.dimension,
            "target": self.target.qualified() or self.target.text,
            "status": str(self.status),
            "reason": self.reason,
            "facts": [item.as_report() for item in self.facts],
        }


@dataclass(frozen=True, slots=True)
class CorrelationLimits:
    """Bounds for one correlation run."""

    max_targets: int = 32
    max_facts: int = 256
    max_nodes: int = 20000
    max_edges: int = 20000
    max_comparisons: int = 100000
    max_work: int = 200000

    def __post_init__(self):
        for name in (
            "max_targets", "max_facts", "max_nodes", "max_edges",
            "max_comparisons", "max_work",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise ErrorV2Error(f"Invalid correlation limit: {name}")


@dataclass(frozen=True, slots=True)
class CorrelationCoverage:
    """Per-dimension coverage, never a single percentage."""

    complete: bool
    reasons: tuple[str, ...] = ()
    dimensions: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise ErrorV2Error("Invalid correlation completeness")

        if self.complete and self.reasons:
            raise ErrorV2Error("Complete coverage cannot carry a reason")

        if not self.complete and not self.reasons:
            raise ErrorV2Error("Incomplete coverage requires a reason")

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "dimensions": dict(self.dimensions),
        }


@dataclass(frozen=True, slots=True)
class CorrelationReport:
    """The Core 04 envelope."""

    sqlstate: str | None
    targets: tuple[CorrelationTarget, ...]
    matches: tuple[CorrelationMatch, ...]
    coverage: CorrelationCoverage
    sources_consulted: tuple[str, ...] = ()
    sources_not_run: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.targets, tuple) or not all(
            isinstance(item, CorrelationTarget) for item in self.targets
        ):
            raise ErrorV2Error("Invalid correlation targets")

        if not isinstance(self.matches, tuple) or not all(
            isinstance(item, CorrelationMatch) for item in self.matches
        ):
            raise ErrorV2Error("Invalid correlation matches")

        if not isinstance(self.coverage, CorrelationCoverage):
            raise ErrorV2Error("CorrelationCoverage required")

    def to_payload(self):
        return {
            "core": "context_correlation",
            "sqlstate": self.sqlstate,
            "targets": [
                item.as_report() if hasattr(item, "as_report")
                else item.qualified()
                for item in self.targets
            ],
            "matches": [item.as_report() for item in self.matches],
            "coverage": self.coverage.as_report(),
            "sources_consulted": list(self.sources_consulted),
            "sources_not_run": list(self.sources_not_run),
            "limitations": list(self.limitations),
            "resources": dict(self.resources),
            "live_database_verified": False,
            "sql_executed": False,
            "database_modified": False,
        }


__all__ = [
    "CORRELATION_DIMENSIONS",
    "CorrelationCoverage",
    "CorrelationEvidence",
    "CorrelationFact",
    "CorrelationLimits",
    "CorrelationMatch",
    "CorrelationReport",
    "CorrelationSource",
    "CorrelationStatus",
    "CorrelationTarget",
]
