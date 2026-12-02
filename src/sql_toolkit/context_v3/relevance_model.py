"""Immutable contracts for Context Optimizer V3, Core 02.

A *context unit* is one candidate thing a later core may return to the agent:
a table, column, view, function, policy, role, constraint, index, migration,
diagnostic or evidence record. This core ranks units; it does not compress,
select or return them.

Nothing here proves an object exists. ``knowledge`` records what the analyzed
text established, and ``origin`` records which engine produced the record.
"""

from dataclasses import dataclass, field

from .limits import TaskV3Error

#: Unit categories, in the stable order used for tie-breaking.
UNIT_KINDS = (
    "schema",
    "table",
    "column",
    "view",
    "materialized_view",
    "function",
    "policy",
    "role",
    "constraint",
    "index",
    "sequence",
    "type",
    "trigger",
    "migration",
    "diagnostic",
    "evidence",
)

#: Where a unit came from. Preserving the origin keeps evidence traceable and
#: lets a later core discard a unit by provenance if it must.
UNIT_ORIGINS = (
    "dependency_graph",
    "structural_state",
    "task",
    "reason",
)

#: Knowledge states. ``declared`` means the analyzed history declares the
#: object; ``referenced`` means only a relationship mentions it; ``task``
#: means the request named it and nothing else confirms it.
KNOWLEDGE_STATES = ("declared", "referenced", "task", "unknown")

#: Reasons a unit appears in a ranking. Each is a fact about *why* the unit
#: was scored, never a claim about how important it is in every context.
RANKING_REASONS = (
    "exact_target_match",
    "lexical_match",
    "structural_relationship",
    "task_requirement",
    "mandatory_context",
    "historical_reference",
)


@dataclass(frozen=True, slots=True)
class ContextUnitIdentity:
    """Structural identity of one unit.

    ``schema`` is ``None`` when it was not stated; it is never filled with
    ``public`` by assumption. ``generation`` is ``None`` when the analyzed
    text did not establish one.
    """

    kind: str
    name: str
    schema: str | None = None
    subobject: str | None = None
    signature: tuple[str, ...] | None = None
    generation: int | None = None
    quoted: bool = False

    def __post_init__(self):
        if self.kind not in UNIT_KINDS:
            raise TaskV3Error(f"Invalid unit kind: {self.kind}")

        if not isinstance(self.name, str) or not self.name:
            raise TaskV3Error("Unit name required")

        for name in ("schema", "subobject"):
            value = getattr(self, name)

            if value is not None and (
                not isinstance(value, str) or not value
            ):
                raise TaskV3Error(f"Invalid unit {name}")

        if self.signature is not None and (
            not isinstance(self.signature, tuple)
            or not all(
                isinstance(item, str) and item for item in self.signature
            )
        ):
            raise TaskV3Error("Invalid unit signature")

        if self.generation is not None and (
            type(self.generation) is not int or self.generation < 1
        ):
            raise TaskV3Error("Invalid unit generation")

        if type(self.quoted) is not bool:
            raise TaskV3Error("Invalid unit quoting flag")

    def qualified_name(self):
        parts = [self.schema, self.name]

        if self.subobject is not None:
            parts.append(self.subobject)

        return ".".join(part for part in parts if part is not None)

    def identity_key(self):
        """Total ordering key; comparable across every optional field."""

        return (
            self.kind,
            self.schema or "",
            self.name,
            self.subobject or "",
            -1 if self.signature is None else len(self.signature),
            "\x00".join(self.signature or ()),
            -1 if self.generation is None else self.generation,
            self.quoted,
        )

    def as_report(self):
        return {
            "kind": self.kind,
            "schema": self.schema,
            "name": self.name,
            "subobject": self.subobject,
            "signature": (
                None if self.signature is None else list(self.signature)
            ),
            "generation": self.generation,
            "quoted": self.quoted,
        }


@dataclass(frozen=True, slots=True)
class UnitEvidence:
    """One declaration or reference site."""

    file: str
    line: int
    column: int
    statement_kind: str | None = None
    origin: str = "historical"

    def __post_init__(self):
        if not isinstance(self.file, str) or not self.file:
            raise TaskV3Error("Evidence file required")

        for name in ("line", "column"):
            value = getattr(self, name)

            if type(value) is not int or value < 1:
                raise TaskV3Error(f"Invalid evidence {name}")

        if self.origin not in ("historical", "candidate"):
            raise TaskV3Error("Invalid evidence origin")

    def identity_key(self):
        return (self.file, self.line, self.column, self.origin)

    def as_report(self):
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "statement_kind": self.statement_kind,
            "origin": self.origin,
        }


@dataclass(frozen=True, slots=True)
class ContextUnit:
    """One rankable candidate."""

    identity: ContextUnitIdentity
    knowledge: str
    origin: str
    evidence: tuple[UnitEvidence, ...] = ()
    requirement_ids: tuple[str, ...] = ()
    #: Searchable text kept for ranking only. A later core decides what may be
    #: returned to the agent; this field is never copied into a response.
    search_text: str = ""
    searchable: bool = True

    def __post_init__(self):
        if not isinstance(self.identity, ContextUnitIdentity):
            raise TaskV3Error("ContextUnitIdentity required")

        if self.knowledge not in KNOWLEDGE_STATES:
            raise TaskV3Error("Invalid unit knowledge")

        if self.origin not in UNIT_ORIGINS:
            raise TaskV3Error("Invalid unit origin")

        for name in ("evidence", "requirement_ids"):
            value = getattr(self, name)

            if not isinstance(value, tuple):
                raise TaskV3Error(f"{name} must be immutable")

        if not all(
            isinstance(item, UnitEvidence) for item in self.evidence
        ):
            raise TaskV3Error("Invalid unit evidence")

        if not all(
            isinstance(item, str) and item
            for item in self.requirement_ids
        ):
            raise TaskV3Error("Invalid unit requirement ids")

        if not isinstance(self.search_text, str):
            raise TaskV3Error("Invalid unit search text")

        if type(self.searchable) is not bool:
            raise TaskV3Error("Invalid unit searchable flag")

    def identity_key(self):
        return self.identity.identity_key()

    def as_report(self):
        """Payload that never carries ``search_text``.

        The ranking text is derived from declared identifiers and is not a
        secret, but keeping it out of the report keeps this contract about
        ranking rather than about what will finally be returned.
        """

        return {
            "identity": self.identity.as_report(),
            "knowledge": self.knowledge,
            "origin": self.origin,
            "requirement_ids": list(self.requirement_ids),
            "evidence": [item.as_report() for item in self.evidence],
        }


@dataclass(frozen=True, slots=True)
class RankingSignal:
    """One algorithm's ordered view of the candidates."""

    name: str
    ranking: tuple[tuple, ...]
    scores: tuple[tuple[tuple, float], ...] = ()
    parameters: tuple[tuple[str, float], ...] = ()
    notes: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise TaskV3Error("Signal name required")

        for value, kind in (
            (self.ranking, tuple),
            (self.scores, tuple),
            (self.parameters, tuple),
            (self.notes, tuple),
        ):
            if not isinstance(value, kind):
                raise TaskV3Error(f"Invalid signal {value!r}")

        seen = set()

        for key in self.ranking:
            if not isinstance(key, tuple):
                raise TaskV3Error("Ranking keys must be identity keys")

            if key in seen:
                raise TaskV3Error("Duplicate identity in ranking")

            seen.add(key)

        for key, score in self.scores:
            if not isinstance(key, tuple):
                raise TaskV3Error("Score keys must be identity keys")

            if not isinstance(score, float):
                raise TaskV3Error("Scores must be floats")

            if score != score or score in (float("inf"), float("-inf")):
                raise TaskV3Error("Scores must be finite")

    def score_for(self, key):
        for item, score in self.scores:
            if item == key:
                return score

        return None

    def rank_for(self, key):
        for position, item in enumerate(self.ranking, 1):
            if item == key:
                return position

        return None

    def as_report(self):
        return {
            "name": self.name,
            "size": len(self.ranking),
            "parameters": dict(self.parameters),
            "notes": list(self.notes),
        }


@dataclass(frozen=True, slots=True)
class RankedContextUnit:
    """One unit with its fusion score and the reasons it was scored."""

    unit: ContextUnit
    fusion_score: float
    reasons: tuple[str, ...]
    signals: tuple[tuple[str, float | None], ...] = ()
    positions: tuple[tuple[str, int | None], ...] = ()
    mandatory: bool = False
    limitations: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.unit, ContextUnit):
            raise TaskV3Error("ContextUnit required")

        if not isinstance(self.fusion_score, float):
            raise TaskV3Error("Fusion score must be a float")

        if self.fusion_score != self.fusion_score:
            raise TaskV3Error("Fusion score must be finite")

        if not isinstance(self.reasons, tuple) or not self.reasons:
            raise TaskV3Error("A ranked unit needs at least one reason")

        for reason in self.reasons:
            if reason not in RANKING_REASONS:
                raise TaskV3Error(f"Unknown ranking reason: {reason}")

        if type(self.mandatory) is not bool:
            raise TaskV3Error("Invalid mandatory flag")

        for name in ("signals", "positions", "limitations"):
            if not isinstance(getattr(self, name), tuple):
                raise TaskV3Error(f"{name} must be immutable")

    def as_report(self):
        return {
            **self.unit.as_report(),
            "fusion_score": self.fusion_score,
            "reasons": list(self.reasons),
            "signals": dict(self.signals),
            "positions": dict(self.positions),
            "mandatory": self.mandatory,
            "limitations": list(self.limitations),
        }


@dataclass(frozen=True, slots=True)
class RelevanceLimits:
    """Admission limits for one ranking run.

    ``max_units`` bounds the candidate set before any ranking happens, so the
    engine never ranks a whole project. Edge, node and iteration limits bound
    the structural pass. Work is charged for every examined item.
    """

    max_units: int = 2000
    max_bytes: int = 1_048_576
    max_terms: int = 20000
    max_postings: int = 200000
    max_nodes: int = 2000
    max_edges: int = 20000
    #: Power iteration budget. The *algorithm* default of 30 iterations at
    #: tolerance 1e-8 does not converge on cyclic graphs (theory needs about
    #: ln(1e-8)/ln(0.85) ~ 113 iterations), so the engine's budget is larger
    #: while the algorithm keeps its published defaults.
    max_iterations: int = 200
    max_comparisons: int = 200000
    max_rankings: int = 4
    max_evidence: int = 20000
    max_results: int = 200
    max_work: int = 500000

    def __post_init__(self):
        for name in (
            "max_units", "max_bytes", "max_terms", "max_postings",
            "max_nodes", "max_edges", "max_iterations", "max_comparisons",
            "max_rankings", "max_evidence", "max_results", "max_work",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid limit: {name}")

        if self.max_iterations < 1:
            raise TaskV3Error("max_iterations must be at least 1")

        if not 0 <= self.max_rankings <= 4:
            raise TaskV3Error("max_rankings must be between 0 and 4")


@dataclass(frozen=True, slots=True)
class RelevanceCoverage:
    """What the ranking established and what it could not."""

    complete: bool
    reasons: tuple[str, ...] = ()
    units_examined: int = 0
    units_ranked: int = 0
    edges_examined: int = 0
    iterations: int = 0
    converged: bool = False
    truncations: tuple[str, ...] = ()

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise TaskV3Error("Invalid relevance completeness")

        if not isinstance(self.reasons, tuple) or not all(
            isinstance(item, str) and item for item in self.reasons
        ):
            raise TaskV3Error("Invalid relevance reasons")

        if self.complete and self.reasons:
            raise TaskV3Error("Complete coverage cannot carry a reason")

        if not self.complete and not self.reasons:
            raise TaskV3Error("Incomplete coverage requires a reason")

        for name in (
            "units_examined", "units_ranked", "edges_examined",
            "iterations",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid coverage {name}")

        if type(self.converged) is not bool:
            raise TaskV3Error("Invalid convergence flag")

        if not isinstance(self.truncations, tuple) or not all(
            isinstance(item, str) and item for item in self.truncations
        ):
            raise TaskV3Error("Invalid relevance truncations")

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "units_examined": self.units_examined,
            "units_ranked": self.units_ranked,
            "edges_examined": self.edges_examined,
            "iterations": self.iterations,
            "converged": self.converged,
            "truncations": list(self.truncations),
        }


@dataclass(frozen=True, slots=True)
class RelevanceReport:
    """The Core 02 result envelope."""

    ranked: tuple[RankedContextUnit, ...]
    signals: tuple[RankingSignal, ...]
    coverage: RelevanceCoverage
    unmet_requirements: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)
    duration_ms: int = 0
    task_intents: tuple[str, ...] = ()
    ambiguities: tuple[str, ...] = ()
    #: The Motor 02 graph this ranking was computed over, when one was built.
    #: Core 03 reuses it instead of rebuilding the graph. It is never
    #: serialized into the payload.
    graph: object = None

    def __post_init__(self):
        for name, kind in (
            ("ranked", RankedContextUnit),
            ("signals", RankingSignal),
        ):
            value = getattr(self, name)

            if not isinstance(value, tuple) or not all(
                isinstance(item, kind) for item in value
            ):
                raise TaskV3Error(f"Invalid {name}")

        if not isinstance(self.coverage, RelevanceCoverage):
            raise TaskV3Error("RelevanceCoverage required")

        for name in ("unmet_requirements", "task_intents", "ambiguities"):
            value = getattr(self, name)

            if not isinstance(value, tuple) or not all(
                isinstance(item, str) and item for item in value
            ):
                raise TaskV3Error(f"Invalid {name}")

        if not isinstance(self.resources, dict):
            raise TaskV3Error("Resources must be a mapping")

        if type(self.duration_ms) is not int or self.duration_ms < 0:
            raise TaskV3Error("Invalid duration")

        keys = [item.unit.identity_key() for item in self.ranked]

        if len(keys) != len(set(keys)):
            raise TaskV3Error("Duplicate ranked unit")

    def for_kind(self, kind):
        return tuple(
            item for item in self.ranked
            if item.unit.identity.kind == kind
        )

    def mandatory(self):
        return tuple(item for item in self.ranked if item.mandatory)

    def to_payload(self):
        return {
            "schema_version": "1.0",
            "engine": "context_optimizer_v3",
            "core": "relevance_ranking",
            "scope": "candidate_unit_ranking",
            "task_intents": list(self.task_intents),
            "ambiguities": list(self.ambiguities),
            "ranked": [item.as_report() for item in self.ranked],
            "signals": [item.as_report() for item in self.signals],
            "coverage": self.coverage.as_report(),
            "unmet_requirements": list(self.unmet_requirements),
            "resources": self.resources,
            "duration_ms": self.duration_ms,
            "context_selected": False,
            "compression_applied": False,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
        }


__all__ = [
    "KNOWLEDGE_STATES",
    "RANKING_REASONS",
    "UNIT_KINDS",
    "UNIT_ORIGINS",
    "ContextUnit",
    "ContextUnitIdentity",
    "RankedContextUnit",
    "RankingSignal",
    "RelevanceCoverage",
    "RelevanceLimits",
    "RelevanceReport",
    "UnitEvidence",
]
