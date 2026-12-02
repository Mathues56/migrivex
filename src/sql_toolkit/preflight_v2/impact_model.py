"""Immutable contracts for dependency impact investigation.

An impact record separates what the graph *declares* (a dependency edge)
from what it *cannot* establish (whether the dependent will actually break,
and whether column-level precision is available). Declared dependency is
never presented as proven failure.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class ImpactV2Error(ValueError):
    """An impact value is malformed."""


@dataclass(frozen=True, slots=True)
class ImpactLimits:
    """Global, shared budget for one impact investigation.

    One budget spans every operation in an analysis; it is never restarted
    per target.
    """

    max_operations: int = 20000
    max_targets: int = 20000
    max_nodes: int = 100000
    max_edges: int = 200000
    max_paths: int = 2000
    max_evidence: int = 200000
    max_results: int = 50000
    max_work: int = 500000
    max_depth: int = 8

    def __post_init__(self):
        for name in (
            "max_operations", "max_targets", "max_nodes", "max_edges",
            "max_paths", "max_evidence", "max_results", "max_work",
            "max_depth",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise ImpactV2Error(f"Invalid impact limit: {name}")


class ImpactKind(StrEnum):
    """The nature of the impact found for one operation target."""

    DIRECT_DEPENDENCY = "direct_dependency"
    TRANSITIVE_DEPENDENCY = "transitive_dependency"
    DECLARED_REFERENCE = "declared_reference"
    POTENTIAL_STRUCTURAL_IMPACT = "potential_structural_impact"
    UNKNOWN_IMPACT = "unknown_impact"
    NO_KNOWN_DEPENDENTS = "no_known_dependents"


class ImpactKnowledge(StrEnum):
    """How firmly the impact conclusion is established."""

    KNOWN = "known"
    INFERRED = "inferred"
    INCONCLUSIVE = "inconclusive"
    UNKNOWN = "unknown"


class ImpactLevel(StrEnum):
    """At what granularity a relationship applies."""

    COLUMN = "column"
    TABLE = "table"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ImpactEvidence:
    """Where one relationship was declared, and which side it came from.

    ``origin`` is ``"historical"`` for edges read from past migrations and
    ``"candidate"`` for anything read from the migration under analysis.
    """

    file: str
    line: int
    column: int
    statement_kind: str | None
    relation: str
    origin: str = "historical"

    def __post_init__(self):
        if not isinstance(self.file, str) or not self.file:
            raise ImpactV2Error("Evidence file required")

        if type(self.line) is not int or self.line < 1:
            raise ImpactV2Error("Invalid evidence line")

        if type(self.column) is not int or self.column < 1:
            raise ImpactV2Error("Invalid evidence column")

        if self.origin not in ("historical", "candidate"):
            raise ImpactV2Error("Invalid evidence origin")

    def as_report(self):
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "statement_kind": self.statement_kind,
            "relation": self.relation,
            "origin": self.origin,
        }


@dataclass(frozen=True, slots=True)
class ImpactRelationship:
    """One declared dependency of the target on (or by) another object."""

    identity: str
    kind: str
    relation: str
    level: ImpactLevel
    evidence: tuple[ImpactEvidence, ...] = ()
    knowledge: ImpactKnowledge = ImpactKnowledge.KNOWN

    def __post_init__(self):
        if not isinstance(self.identity, str) or not self.identity:
            raise ImpactV2Error("Relationship identity required")

        if not isinstance(self.level, ImpactLevel):
            raise ImpactV2Error("Invalid impact level")

        if not isinstance(self.evidence, tuple):
            raise ImpactV2Error("Evidence must be immutable")

        if not all(
            isinstance(item, ImpactEvidence) for item in self.evidence
        ):
            raise ImpactV2Error("Invalid evidence")

    def as_report(self):
        return {
            "identity": self.identity,
            "kind": self.kind,
            "relation": self.relation,
            "level": str(self.level),
            "knowledge": str(self.knowledge),
            "evidence": [item.as_report() for item in self.evidence],
        }


@dataclass(frozen=True, slots=True)
class ImpactPath:
    nodes: tuple[str, ...]
    depth: int
    evidence: tuple[ImpactEvidence, ...] = ()

    def __post_init__(self):
        if not isinstance(self.nodes, tuple) or len(self.nodes) < 2:
            raise ImpactV2Error("Path needs at least two nodes")

        if type(self.depth) is not int or self.depth < 1:
            raise ImpactV2Error("Invalid path depth")

    def as_report(self):
        return {
            "nodes": list(self.nodes),
            "depth": self.depth,
            "evidence": [item.as_report() for item in self.evidence],
        }


@dataclass(frozen=True, slots=True)
class ImpactCoverage:
    """Explicit statement of how complete one investigation was."""

    complete: bool
    reasons: tuple[str, ...] = ()
    examined_nodes: int = 0
    examined_edges: int = 0
    truncated: bool = False

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise ImpactV2Error("Invalid coverage completeness")

        if not isinstance(self.reasons, tuple):
            raise ImpactV2Error("Reasons must be immutable")

    def as_report(self):
        return {
            "complete": self.complete,
            "truncated": self.truncated,
            "reasons": list(self.reasons),
            "examined_nodes": self.examined_nodes,
            "examined_edges": self.examined_edges,
        }


@dataclass(frozen=True, slots=True)
class OperationImpact:
    """The impact investigation for one operation (or one of its targets)."""

    operation_kind: str
    target: str | None
    statement_index: int
    impact_kind: ImpactKind
    knowledge: ImpactKnowledge
    resolved: bool
    direct: tuple[ImpactRelationship, ...] = ()
    transitive: tuple[ImpactRelationship, ...] = ()
    paths: tuple[ImpactPath, ...] = ()
    unknowns: tuple[str, ...] = ()
    coverage: ImpactCoverage | None = None
    cascade: str | None = None
    restrict: bool = False

    def __post_init__(self):
        if not isinstance(self.impact_kind, ImpactKind):
            raise ImpactV2Error("ImpactKind required")

        if not isinstance(self.knowledge, ImpactKnowledge):
            raise ImpactV2Error("Invalid impact knowledge")

        if type(self.resolved) is not bool:
            raise ImpactV2Error("Invalid resolved flag")

        for name in ("direct", "transitive", "paths", "unknowns"):
            value = getattr(self, name)

            if not isinstance(value, tuple):
                raise ImpactV2Error(f"{name} must be immutable")

    def as_report(self):
        return {
            "operation": self.operation_kind,
            "target": self.target,
            "statement_index": self.statement_index,
            "impact_kind": str(self.impact_kind),
            "knowledge": str(self.knowledge),
            "resolved": self.resolved,
            "cascade": self.cascade,
            "restrict": self.restrict,
            "direct": [item.as_report() for item in self.direct],
            "transitive": [item.as_report() for item in self.transitive],
            "paths": [item.as_report() for item in self.paths],
            "unknowns": list(self.unknowns),
            "coverage": (
                None if self.coverage is None else self.coverage.as_report()
            ),
        }


@dataclass(frozen=True, slots=True)
class ImpactReport:
    impacts: tuple[OperationImpact, ...] = ()
    coverage: ImpactCoverage | None = None
    reasons: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)
    skipped_operations: int = 0
    sql_executed: bool = False
    database_modified: bool = False
    live_database_verified: bool = False
    effective_schema_verified: bool = False

    def __post_init__(self):
        if not isinstance(self.impacts, tuple):
            raise ImpactV2Error("Impacts must be immutable")

        if not all(
            isinstance(item, OperationImpact) for item in self.impacts
        ):
            raise ImpactV2Error("Invalid impacts")

        if not isinstance(self.reasons, tuple):
            raise ImpactV2Error("Reasons must be immutable")

    @property
    def truncated(self):
        return self.coverage is not None and not self.coverage.complete

    def targets_with_dependents(self):
        return tuple(
            item for item in self.impacts
            if item.direct or item.transitive
        )

    def to_payload(self):
        return {
            "tool": "sql-toolkit-impact-analysis",
            "scope": "historical_migrations",
            "operations_investigated": len(self.impacts),
            "operations_skipped": self.skipped_operations,
            "targets_with_dependents": len(
                self.targets_with_dependents()
            ),
            "impacts": [item.as_report() for item in self.impacts],
            "coverage": (
                None if self.coverage is None
                else self.coverage.as_report()
            ),
            "reasons": list(self.reasons),
            "resources": self.resources,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
            "effective_schema_verified": False,
        }


__all__ = [
    "ImpactCoverage",
    "ImpactEvidence",
    "ImpactKind",
    "ImpactKnowledge",
    "ImpactLevel",
    "ImpactLimits",
    "ImpactPath",
    "ImpactRelationship",
    "ImpactReport",
    "ImpactV2Error",
    "OperationImpact",
]
