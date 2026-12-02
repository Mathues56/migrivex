"""Immutable contracts for Context Optimizer V3, Core 01 (Task Intelligence).

The classification describes the *request*. It never proves that a mentioned
object exists, never assumes the ``public`` schema and never claims a
semantic understanding equivalent to a language model. Everything here is a
frozen dataclass with validation in ``__post_init__``.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .limits import TaskV3Error

#: Knowledge levels supported by the classification. There is deliberately
#: no percentage or probability: only levels the evidence can sustain.
_COVERAGE_STATES = (
    "complete",
    "partial",
    "unknown",
)

_LANGUAGES = ("en", "pt", "unknown")


class TaskIntent(StrEnum):
    STRUCTURAL_INSPECTION = "structural_inspection"
    DEPENDENCY_ANALYSIS = "dependency_analysis"
    SECURITY_REVIEW = "security_review"
    RLS_REVIEW = "rls_review"
    AUTHORIZATION_REVIEW = "authorization_review"
    MIGRATION_PREFLIGHT = "migration_preflight"
    COMPATIBILITY_REVIEW = "compatibility_review"
    INTEGRITY_REVIEW = "integrity_review"
    LOCK_RISK_REVIEW = "lock_risk_review"
    ERROR_INVESTIGATION = "error_investigation"
    HISTORICAL_INSPECTION = "historical_inspection"
    CONTEXT_RETRIEVAL = "context_retrieval"
    GENERAL_QUERY = "general_query"
    UNKNOWN = "unknown"


class TaskDimension(StrEnum):
    STRUCTURAL = "structural"
    DEPENDENCY = "dependency"
    SECURITY = "security"
    AUTHORIZATION = "authorization"
    COMPATIBILITY = "compatibility"
    INTEGRITY = "integrity"
    LOCK = "lock"
    ERROR = "error"
    HISTORY = "history"
    RETRIEVAL = "retrieval"
    GENERAL = "general"


class TaskTargetKind(StrEnum):
    TABLE = "table"
    COLUMN = "column"
    FUNCTION = "function"
    VIEW = "view"
    MATERIALIZED_VIEW = "materialized_view"
    INDEX = "index"
    CONSTRAINT = "constraint"
    POLICY = "policy"
    SCHEMA = "schema"
    ROLE = "role"
    SEQUENCE = "sequence"
    TYPE = "type"
    TRIGGER = "trigger"
    UNKNOWN = "unknown"


class TaskKnowledge(StrEnum):
    EXPLICIT_REFERENCE = "explicit_reference"
    RESOLVED_IN_HISTORY = "resolved_in_history"
    INFERRED = "inferred"
    AMBIGUOUS = "ambiguous"
    UNKNOWN = "unknown"


class TaskPriority(StrEnum):
    MANDATORY = "mandatory"
    SUPPORTING = "supporting"
    OPTIONAL = "optional"
    UNKNOWN = "unknown"


class TaskCoverageState(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class TaskEvidence:
    """Where in the request a fact was observed."""

    field: str
    term: str
    offset: int
    end: int

    def __post_init__(self):
        if not isinstance(self.field, str) or not self.field:
            raise TaskV3Error("Evidence field required")

        if not isinstance(self.term, str) or not self.term:
            raise TaskV3Error("Evidence term required")

        for name in ("offset", "end"):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error("Invalid evidence range")

        if self.end < self.offset:
            raise TaskV3Error("Evidence range inverted")

    def identity_key(self):
        return (self.field, self.term, self.offset, self.end)

    def as_report(self):
        return {
            "field": self.field,
            "term": self.term,
            "offset": self.offset,
            "end": self.end,
        }


@dataclass(frozen=True, slots=True)
class Ambiguity:
    """One unresolved question the request does not answer."""

    code: str
    detail: str
    candidates: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.code, str) or not self.code:
            raise TaskV3Error("Ambiguity code required")

        if not isinstance(self.detail, str) or not self.detail:
            raise TaskV3Error("Ambiguity detail required")

        if not isinstance(self.candidates, tuple):
            raise TaskV3Error("Ambiguity candidates must be immutable")

        if not all(
            isinstance(item, str) and item for item in self.candidates
        ):
            raise TaskV3Error("Invalid ambiguity candidates")

    def as_report(self):
        return {
            "code": self.code,
            "detail": self.detail,
            "candidates": list(self.candidates),
        }


@dataclass(frozen=True, slots=True)
class TaskTarget:
    """One object the request mentions.

    ``schema`` is ``None`` when the request did not state one. It is never
    filled with ``public`` by assumption. ``quoted`` records whether the
    identifier was written between double quotes, because PostgreSQL folds
    unquoted identifiers to lower case and preserves quoted ones verbatim.
    """

    name: str
    kind: TaskTargetKind
    knowledge: TaskKnowledge
    schema: str | None = None
    column: str | None = None
    quoted: bool = False
    parent: str | None = None
    evidence: tuple[TaskEvidence, ...] = ()

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise TaskV3Error("Target name required")

        if not isinstance(self.kind, TaskTargetKind):
            raise TaskV3Error("Invalid target kind")

        if not isinstance(self.knowledge, TaskKnowledge):
            raise TaskV3Error("Invalid target knowledge")

        for name in ("schema", "column", "parent"):
            value = getattr(self, name)

            if value is not None and (
                not isinstance(value, str) or not value
            ):
                raise TaskV3Error(f"Invalid target {name}")

        if type(self.quoted) is not bool:
            raise TaskV3Error("Invalid target quoting flag")

        if not isinstance(self.evidence, tuple) or not all(
            isinstance(item, TaskEvidence) for item in self.evidence
        ):
            raise TaskV3Error("Invalid target evidence")

    def qualified_name(self):
        parts = [self.schema, self.name]

        if self.column is not None:
            parts.append(self.column)

        return ".".join(part for part in parts if part is not None)

    def identity_key(self):
        return (
            self.kind.value,
            self.schema,
            self.name,
            self.column,
            self.quoted,
        )

    def as_report(self):
        return {
            "schema": self.schema,
            "name": self.name,
            "kind": str(self.kind),
            "knowledge": str(self.knowledge),
            "column": self.column,
            "quoted": self.quoted,
            "parent": self.parent,
            "evidence": [item.as_report() for item in self.evidence],
        }


@dataclass(frozen=True, slots=True)
class TaskRequirement:
    """One category of context the classified task needs.

    Stable identifiers matter more than prose: a later core selects context
    by ``requirement_id``, so two runs over the same request must produce the
    same identifiers.
    """

    requirement_id: str
    category: str
    priority: TaskPriority
    rationale: str
    target: str | None = None

    def __post_init__(self):
        if not isinstance(self.requirement_id, str) or not (
            self.requirement_id
        ):
            raise TaskV3Error("Requirement id required")

        if not isinstance(self.category, str) or not self.category:
            raise TaskV3Error("Requirement category required")

        if not isinstance(self.priority, TaskPriority):
            raise TaskV3Error("Invalid requirement priority")

        if not isinstance(self.rationale, str) or not self.rationale:
            raise TaskV3Error("Requirement rationale required")

        if self.target is not None and (
            not isinstance(self.target, str) or not self.target
        ):
            raise TaskV3Error("Invalid requirement target")

    def as_report(self):
        return {
            "requirement_id": self.requirement_id,
            "category": self.category,
            "priority": str(self.priority),
            "rationale": self.rationale,
            "target": self.target,
        }


@dataclass(frozen=True, slots=True)
class TaskIntentMatch:
    """One recognized intent, with the terms that supported it."""

    intent: TaskIntent
    dimension: TaskDimension
    terms: tuple[str, ...] = ()
    evidence: tuple[TaskEvidence, ...] = ()

    def __post_init__(self):
        if not isinstance(self.intent, TaskIntent):
            raise TaskV3Error("Invalid intent")

        if not isinstance(self.dimension, TaskDimension):
            raise TaskV3Error("Invalid intent dimension")

        if not isinstance(self.terms, tuple) or not all(
            isinstance(item, str) and item for item in self.terms
        ):
            raise TaskV3Error("Invalid intent terms")

        if not isinstance(self.evidence, tuple) or not all(
            isinstance(item, TaskEvidence) for item in self.evidence
        ):
            raise TaskV3Error("Invalid intent evidence")

    def as_report(self):
        return {
            "intent": str(self.intent),
            "dimension": str(self.dimension),
            "terms": list(self.terms),
            "evidence": [item.as_report() for item in self.evidence],
        }


@dataclass(frozen=True, slots=True)
class TaskCoverage:
    """What the classifier could and could not establish."""

    state: TaskCoverageState
    reasons: tuple[str, ...] = ()
    evaluated_rules: int = 0
    examined_terms: int = 0

    def __post_init__(self):
        if not isinstance(self.state, TaskCoverageState):
            raise TaskV3Error("Invalid coverage state")

        if not isinstance(self.reasons, tuple) or not all(
            isinstance(item, str) and item for item in self.reasons
        ):
            raise TaskV3Error("Invalid coverage reasons")

        if self.state is TaskCoverageState.COMPLETE and self.reasons:
            raise TaskV3Error("Complete coverage cannot carry a reason")

        if (
            self.state is not TaskCoverageState.COMPLETE
            and not self.reasons
        ):
            raise TaskV3Error("Incomplete coverage requires a reason")

        for name in ("evaluated_rules", "examined_terms"):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid coverage {name}")

    def as_report(self):
        return {
            "state": str(self.state),
            "reasons": list(self.reasons),
            "evaluated_rules": self.evaluated_rules,
            "examined_terms": self.examined_terms,
        }


@dataclass(frozen=True, slots=True)
class TaskClassification:
    """The deterministic reading of one request."""

    source: str
    language: str
    intents: tuple[TaskIntentMatch, ...]
    targets: tuple[TaskTarget, ...]
    requirements: tuple[TaskRequirement, ...]
    ambiguities: tuple[Ambiguity, ...]
    coverage: TaskCoverage
    normalized: str = ""
    structured: bool = False
    limitations: tuple[str, ...] = ()

    def __post_init__(self):
        if self.source not in ("text", "structured"):
            raise TaskV3Error("Invalid task source")

        if self.language not in _LANGUAGES:
            raise TaskV3Error("Invalid task language")

        for name, kind in (
            ("intents", TaskIntentMatch),
            ("targets", TaskTarget),
            ("requirements", TaskRequirement),
            ("ambiguities", Ambiguity),
        ):
            value = getattr(self, name)

            if not isinstance(value, tuple) or not all(
                isinstance(item, kind) for item in value
            ):
                raise TaskV3Error(f"Invalid {name}")

        if not isinstance(self.coverage, TaskCoverage):
            raise TaskV3Error("Invalid task coverage")

        if not isinstance(self.normalized, str):
            raise TaskV3Error("Invalid normalized text")

        if type(self.structured) is not bool:
            raise TaskV3Error("Invalid structured flag")

        if not isinstance(self.limitations, tuple) or not all(
            isinstance(item, str) and item for item in self.limitations
        ):
            raise TaskV3Error("Invalid limitations")

        if not self.intents:
            raise TaskV3Error("A classification requires at least one intent")

        if len({
            item.intent for item in self.intents
        }) != len(self.intents):
            raise TaskV3Error("Duplicate intent")

        if len({
            item.identity_key() for item in self.targets
        }) != len(self.targets):
            raise TaskV3Error("Duplicate target")

        if len({
            item.requirement_id for item in self.requirements
        }) != len(self.requirements):
            raise TaskV3Error("Duplicate requirement id")


@dataclass(frozen=True, slots=True)
class TaskReport:
    """The Core 01 result envelope."""

    classification: TaskClassification
    resources: dict = field(default_factory=dict)
    duration_ms: int = 0

    def __post_init__(self):
        if not isinstance(self.classification, TaskClassification):
            raise TaskV3Error("TaskClassification required")

        if not isinstance(self.resources, dict):
            raise TaskV3Error("Resources must be a mapping")

        if type(self.duration_ms) is not int or self.duration_ms < 0:
            raise TaskV3Error("Invalid duration")

    def intents(self):
        return tuple(item.intent for item in self.classification.intents)

    def to_payload(self):
        classification = self.classification

        return {
            "schema_version": "1.0",
            "engine": "context_optimizer_v3",
            "core": "task_intelligence",
            "scope": "request_classification",
            "source": classification.source,
            "structured": classification.structured,
            "language": classification.language,
            "intents": [
                item.as_report() for item in classification.intents
            ],
            "targets": [
                item.as_report() for item in classification.targets
            ],
            "requirements": [
                item.as_report() for item in classification.requirements
            ],
            "ambiguities": [
                item.as_report() for item in classification.ambiguities
            ],
            "coverage": classification.coverage.as_report(),
            "limitations": list(classification.limitations),
            "resources": self.resources,
            "duration_ms": self.duration_ms,
            "semantic_understanding_claimed": False,
            "context_selected": False,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
        }


__all__ = [
    "Ambiguity",
    "TaskClassification",
    "TaskCoverage",
    "TaskCoverageState",
    "TaskDimension",
    "TaskEvidence",
    "TaskIntent",
    "TaskIntentMatch",
    "TaskKnowledge",
    "TaskPriority",
    "TaskReport",
    "TaskRequirement",
    "TaskTarget",
    "TaskTargetKind",
]
