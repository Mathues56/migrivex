"""Immutable contracts for Context Optimizer V3, Core 03 (Context Graph).

Core 03 *expands* a ranking into related context. It never returns context to
an agent (that is Core 08), never compresses and never counts tokens.

Two facts are kept strictly apart here:

- a **structural relationship** is what the analyzed migrations declare about
  two objects (a foreign key, a policy attached to a table, a view reading a
  table);
- a **requirement** is what the request says it needs.

Discovering a relationship therefore never turns it into a mandatory
dependency. Mandatory status only comes from a Core 01 requirement whose
priority is ``MANDATORY``.
"""

from dataclasses import dataclass, field

from .limits import TaskV3Error

#: Why a unit is part of the expanded graph.
EXPANSION_REASONS = (
    "explicit_target",
    "mandatory_context",
    "ranked_candidate",
    "structural_relationship",
    "task_requirement",
    "dependency_path",
    "external_report",
)

#: Where an expansion seed came from.
SEED_ORIGINS = (
    "explicit_target",
    "mandatory_context",
    "ranked_candidate",
    "task_requirement",
)

#: Accepted expansion directions, in stable order.
DIRECTION_VALUES = (
    "dependencies",
    "dependents",
    "bidirectional",
    "none",
    "unknown",
)


@dataclass(frozen=True, slots=True)
class ExpansionDirection:
    """Edge direction chosen for one expansion.

    ``DEPENDENCIES`` follows the graph forward: what the seed depends on.
    ``DEPENDENTS`` follows it backward: what depends on the seed. The two are
    never interchanged silently, and the chosen direction is in the report.
    """

    value: str

    def __post_init__(self):
        if self.value not in DIRECTION_VALUES:
            raise TaskV3Error(f"Invalid expansion direction: {self.value}")

    def __str__(self):
        return self.value

    def graph_directions(self):
        """Graph traversal directions to run, in stable order."""

        if self.value == "dependencies":
            return ("forward",)

        if self.value == "dependents":
            return ("reverse",)

        if self.value == "bidirectional":
            return ("forward", "reverse")

        return ()

    def as_report(self):
        return self.value


@dataclass(frozen=True, slots=True)
class ExpansionPolicy:
    """One deterministic expansion rule, chosen by task intent.

    ``relations`` are Motor 02 relation names. A relation name that does not
    exist in the graph simply matches nothing; no edge type is invented.
    """

    name: str
    direction: ExpansionDirection
    relations: tuple[str, ...]
    max_depth: int
    description: str = ""

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise TaskV3Error("Expansion policy name required")

        if not isinstance(self.direction, ExpansionDirection):
            raise TaskV3Error("ExpansionDirection required")

        if not isinstance(self.relations, tuple) or not all(
            isinstance(item, str) and item for item in self.relations
        ):
            raise TaskV3Error("Expansion relations must be immutable strings")

        if type(self.max_depth) is not int or self.max_depth < 0:
            raise TaskV3Error("Invalid expansion depth")

    def as_report(self):
        return {
            "name": self.name,
            "direction": str(self.direction),
            "relations": list(self.relations),
            "max_depth": self.max_depth,
            "description": self.description,
        }


@dataclass(frozen=True, slots=True)
class ExpansionSeed:
    """One object expansion starts from."""

    identity_key: tuple
    origin: str
    score: float | None = None
    mandatory: bool = False
    depth: int = 0

    def __post_init__(self):
        if not isinstance(self.identity_key, tuple):
            raise TaskV3Error("Seed identity key required")

        if self.origin not in SEED_ORIGINS:
            raise TaskV3Error(f"Invalid seed origin: {self.origin}")

        if self.score is not None:
            if not isinstance(self.score, float):
                raise TaskV3Error("Seed score must be a float")

            if self.score != self.score:
                raise TaskV3Error("Seed score must be finite")

        if type(self.mandatory) is not bool:
            raise TaskV3Error("Invalid seed mandatory flag")

        if type(self.depth) is not int or self.depth < 0:
            raise TaskV3Error("Invalid seed depth")

    def as_report(self):
        return {
            "identity_key": list(self.identity_key),
            "origin": self.origin,
            "score": self.score,
            "mandatory": self.mandatory,
            "depth": self.depth,
        }


@dataclass(frozen=True, slots=True)
class ContextRelationship:
    """One relationship actually present in the analyzed graph."""

    source_key: tuple
    target_key: tuple
    relation: str
    category: str
    resolution_status: str
    evidence: tuple = ()
    direction: str = "structural"
    origin: str = "dependency_graph"

    def __post_init__(self):
        if not isinstance(self.source_key, tuple):
            raise TaskV3Error("Relationship source key required")

        if not isinstance(self.target_key, tuple):
            raise TaskV3Error("Relationship target key required")

        for name in ("relation", "category", "resolution_status", "origin"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise TaskV3Error(f"Invalid relationship {name}")

        if self.direction not in ("structural", "dependent", "dependency"):
            raise TaskV3Error("Invalid relationship direction")

        if not isinstance(self.evidence, tuple):
            raise TaskV3Error("Relationship evidence must be immutable")

    def identity_key(self):
        return (
            self.source_key,
            self.target_key,
            self.relation,
            self.category,
        )

    def as_report(self):
        return {
            "source": list(self.source_key),
            "target": list(self.target_key),
            "relation": self.relation,
            "category": self.category,
            "resolution_status": self.resolution_status,
            "direction": self.direction,
            "origin": self.origin,
            "evidence": [
                item.as_report() if hasattr(item, "as_report") else item
                for item in self.evidence
            ],
        }


@dataclass(frozen=True, slots=True)
class ContextPath:
    """One remembered expansion path, seed first.

    ``complete`` is true when every hop was inspected and the path ends at a
    unit that is part of the expansion. A path cut by a depth, node or edge
    limit is ``partial`` and carries the reason.
    """

    seed_key: tuple
    keys: tuple
    relations: tuple
    direction: str
    depth: int
    complete: bool = True
    partial_reason: str | None = None

    def __post_init__(self):
        if not isinstance(self.seed_key, tuple):
            raise TaskV3Error("Path seed key required")

        for name in ("keys", "relations"):
            value = getattr(self, name)

            if not isinstance(value, tuple):
                raise TaskV3Error(f"Path {name} must be immutable")

        if not self.keys:
            raise TaskV3Error("A path needs at least the seed")

        if len(self.relations) != len(self.keys) - 1:
            raise TaskV3Error("Path relations must match path hops")

        if self.direction not in ("forward", "reverse"):
            raise TaskV3Error("Invalid path direction")

        if type(self.depth) is not int or self.depth < 0:
            raise TaskV3Error("Invalid path depth")

        if type(self.complete) is not bool:
            raise TaskV3Error("Invalid path completeness")

        if self.partial_reason is not None and not isinstance(
            self.partial_reason, str
        ):
            raise TaskV3Error("Invalid path partial reason")

    def identity_key(self):
        return (self.seed_key, self.keys, self.direction)

    def as_report(self):
        return {
            "seed": list(self.seed_key),
            "path": [list(key) for key in self.keys],
            "relations": list(self.relations),
            "direction": self.direction,
            "depth": self.depth,
            "complete": self.complete,
            "partial_reason": self.partial_reason,
        }


@dataclass(frozen=True, slots=True)
class ExpandedContextUnit:
    """One related unit, with the reason and path that brought it in."""

    unit: object
    depth: int
    reasons: tuple[str, ...]
    seed_keys: tuple = ()
    relationships: tuple = ()
    paths: tuple = ()
    score: float | None = None
    mandatory: bool = False
    knowledge: str = "unknown"
    limitations: tuple[str, ...] = ()
    external_signals: tuple[str, ...] = ()

    def __post_init__(self):
        from .relevance_model import ContextUnit

        if not isinstance(self.unit, ContextUnit):
            raise TaskV3Error("ContextUnit required")

        if type(self.depth) is not int or self.depth < 0:
            raise TaskV3Error("Invalid expansion depth")

        if not isinstance(self.reasons, tuple) or not self.reasons:
            raise TaskV3Error("An expanded unit needs a reason")

        for reason in self.reasons:
            if reason not in EXPANSION_REASONS:
                raise TaskV3Error(f"Unknown expansion reason: {reason}")

        for name in (
            "seed_keys", "relationships", "paths", "limitations",
            "external_signals",
        ):
            if not isinstance(getattr(self, name), tuple):
                raise TaskV3Error(f"{name} must be immutable")

        if self.score is not None:
            if not isinstance(self.score, float):
                raise TaskV3Error("Expanded score must be a float")

            if self.score != self.score:
                raise TaskV3Error("Expanded score must be finite")

        if type(self.mandatory) is not bool:
            raise TaskV3Error("Invalid expanded mandatory flag")

    def identity_key(self):
        return self.unit.identity_key()

    def as_report(self):
        return {
            **self.unit.as_report(),
            "depth": self.depth,
            "reasons": list(self.reasons),
            "seed_keys": [list(key) for key in self.seed_keys],
            "relationships": [
                (
                    item.as_report()
                    if hasattr(item, "as_report")
                    else list(item)
                )
                for item in self.relationships
            ],
            "paths": [item.as_report() for item in self.paths],
            "score": self.score,
            "mandatory": self.mandatory,
            "knowledge": self.knowledge,
            "limitations": list(self.limitations),
            "external_signals": list(self.external_signals),
        }


@dataclass(frozen=True, slots=True)
class GraphContextLimits:
    """One shared admission budget for the whole expansion.

    Every seed, direction and traversal step draws from these numbers. The
    budget is not restarted per seed, and a hard limit is never exceeded.
    """

    max_seeds: int = 16
    max_depth: int = 3
    max_nodes: int = 2000
    max_edges: int = 20000
    max_paths: int = 200
    max_relationships: int = 500
    max_units: int = 2000
    max_evidence: int = 20000
    max_results: int = 200
    max_work: int = 200000

    def __post_init__(self):
        for name in (
            "max_seeds", "max_depth", "max_nodes", "max_edges", "max_paths",
            "max_relationships", "max_units", "max_evidence", "max_results",
            "max_work",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid graph limit: {name}")

        if self.max_seeds < 1:
            raise TaskV3Error("max_seeds must be at least 1")

        if self.max_results < 1:
            raise TaskV3Error("max_results must be at least 1")

    def with_depth(self, depth):
        from dataclasses import replace

        return replace(self, max_depth=max(0, int(depth)))


@dataclass(frozen=True, slots=True)
class GraphContextCoverage:
    """What the expansion established, and what it could not."""

    complete: bool
    reasons: tuple[str, ...] = ()
    seeds_examined: int = 0
    nodes_examined: int = 0
    edges_examined: int = 0
    paths_built: int = 0
    units_expanded: int = 0
    max_depth_reached: int = 0
    truncations: tuple[str, ...] = ()

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise TaskV3Error("Invalid graph completeness")

        if not isinstance(self.reasons, tuple) or not all(
            isinstance(item, str) and item for item in self.reasons
        ):
            raise TaskV3Error("Invalid graph coverage reasons")

        if self.complete and self.reasons:
            raise TaskV3Error("Complete coverage cannot carry a reason")

        if not self.complete and not self.reasons:
            raise TaskV3Error("Incomplete coverage requires a reason")

        for name in (
            "seeds_examined", "nodes_examined", "edges_examined",
            "paths_built", "units_expanded", "max_depth_reached",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid graph coverage {name}")

        if not isinstance(self.truncations, tuple) or not all(
            isinstance(item, str) and item for item in self.truncations
        ):
            raise TaskV3Error("Invalid graph truncations")

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "seeds_examined": self.seeds_examined,
            "nodes_examined": self.nodes_examined,
            "edges_examined": self.edges_examined,
            "paths_built": self.paths_built,
            "units_expanded": self.units_expanded,
            "max_depth_reached": self.max_depth_reached,
            "truncations": list(self.truncations),
        }


@dataclass(frozen=True, slots=True)
class ContextGraphReport:
    """The Core 03 result envelope."""

    seeds: tuple[ExpansionSeed, ...]
    units: tuple[ExpandedContextUnit, ...]
    relationships: tuple[ContextRelationship, ...]
    paths: tuple[ContextPath, ...]
    coverage: GraphContextCoverage
    policies: tuple[ExpansionPolicy, ...] = ()
    unmet_requirements: tuple[str, ...] = ()
    ambiguous_identities: tuple[tuple, ...] = ()
    resources: dict = field(default_factory=dict)
    duration_ms: int = 0
    task_intents: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    def __post_init__(self):
        for name, kind in (
            ("seeds", ExpansionSeed),
            ("units", ExpandedContextUnit),
            ("relationships", ContextRelationship),
            ("paths", ContextPath),
            ("policies", ExpansionPolicy),
            ("limitations", str),
        ):
            value = getattr(self, name)

            if not isinstance(value, tuple) or not all(
                isinstance(item, kind) for item in value
            ):
                raise TaskV3Error(f"Invalid {name}")

        if not isinstance(self.coverage, GraphContextCoverage):
            raise TaskV3Error("GraphContextCoverage required")

        for name in ("unmet_requirements", "task_intents"):
            value = getattr(self, name)

            if not isinstance(value, tuple) or not all(
                isinstance(item, str) and item for item in value
            ):
                raise TaskV3Error(f"Invalid {name}")

        if not isinstance(self.ambiguous_identities, tuple):
            raise TaskV3Error("Ambiguous identities must be immutable")

        if not isinstance(self.resources, dict):
            raise TaskV3Error("Resources must be a mapping")

        if type(self.duration_ms) is not int or self.duration_ms < 0:
            raise TaskV3Error("Invalid duration")

        keys = [item.identity_key() for item in self.units]

        if len(keys) != len(set(keys)):
            raise TaskV3Error("Duplicate expanded unit")

    def for_kind(self, kind):
        return tuple(
            item for item in self.units if item.unit.identity.kind == kind
        )

    def mandatory(self):
        return tuple(item for item in self.units if item.mandatory)

    def to_payload(self):
        return {
            "schema_version": "1.0",
            "engine": "context_optimizer_v3",
            "core": "context_graph",
            "scope": "bounded_structural_expansion",
            "task_intents": list(self.task_intents),
            "policies": [item.as_report() for item in self.policies],
            "seeds": [item.as_report() for item in self.seeds],
            "units": [item.as_report() for item in self.units],
            "relationships": [
                item.as_report() for item in self.relationships
            ],
            "paths": [item.as_report() for item in self.paths],
            "coverage": self.coverage.as_report(),
            "unmet_requirements": list(self.unmet_requirements),
            "ambiguous_identities": [
                list(item) for item in self.ambiguous_identities
            ],
            "resources": self.resources,
            "limitations": list(self.limitations),
            "duration_ms": self.duration_ms,
            "context_selected": False,
            "compression_applied": False,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
        }


__all__ = [
    "EXPANSION_REASONS",
    "SEED_ORIGINS",
    "ContextGraphReport",
    "ContextPath",
    "ContextRelationship",
    "ExpandedContextUnit",
    "ExpansionDirection",
    "ExpansionPolicy",
    "ExpansionSeed",
    "GraphContextCoverage",
    "GraphContextLimits",
]
