"""Immutable contracts for Context Optimizer V3, Core 04 (Semantic Compression).

A *fact* is one structural statement taken verbatim from an existing engine:
``public.orders`` has a column ``id`` of type ``bigint``, a policy is attached
to a table, an index covers two columns. Core 04 **re-renders** facts; it does
not derive new ones.

Nothing in this module is executable SQL. A compact rendering is a
representation for an agent to read, never a statement to run.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .limits import TaskV3Error


class CompressionMode(StrEnum):
    """How much of a unit's facts one rendering carries.

    None of these is a promise of equivalence with the original SQL. Even
    ``STRUCTURED_FULL`` renders only the facts the engines established.
    """

    STRUCTURED_FULL = "structured_full"
    COMPACT = "compact"
    REFERENCE = "reference"
    IDENTITY_ONLY = "identity_only"


class InformationClass(StrEnum):
    """How a fact may be treated by compression."""

    PROTECTED = "protected"
    COMPRESSIBLE = "compressible"
    REFERENCEABLE = "referenceable"
    OPTIONAL = "optional"
    UNKNOWN = "unknown"


class FactOrigin(StrEnum):
    """Which engine established a fact."""

    AST = "ast"
    GRAPH = "graph"
    PREFLIGHT = "preflight"
    SECURITY = "security"
    TASK = "task"


MODE_ORDER = (
    CompressionMode.STRUCTURED_FULL,
    CompressionMode.COMPACT,
    CompressionMode.REFERENCE,
    CompressionMode.IDENTITY_ONLY,
)

LOSS_KINDS = (
    "duplicate_fact_removed",
    "optional_description_omitted",
    "historical_detail_referenced",
    "expression_not_available",
    "mandatory_evidence_missing",
    "unsupported_representation",
    "conflicting_fact_preserved",
    "referenced_to_origin",
    "identity_only_rendering",
    "compressed_representation",
    "truncated_by_limit",
    "not_available_in_source",
)


@dataclass(frozen=True, slots=True)
class CompressionIdentity:
    """Structural identity of the unit being compressed."""

    kind: str
    name: str
    schema: str | None = None
    subobject: str | None = None
    signature: tuple[str, ...] | None = None
    generation: int | None = None
    quoted: bool = False

    def __post_init__(self):
        if not isinstance(self.kind, str) or not self.kind:
            raise TaskV3Error("Compression identity kind required")

        if not isinstance(self.name, str) or not self.name:
            raise TaskV3Error("Compression identity name required")

        for name in ("schema", "subobject"):
            value = getattr(self, name)

            if value is not None and (
                not isinstance(value, str) or not value
            ):
                raise TaskV3Error(f"Invalid compression identity {name}")

        if self.signature is not None and (
            not isinstance(self.signature, tuple)
            or not all(
                isinstance(item, str) and item
                for item in self.signature
            )
        ):
            raise TaskV3Error("Invalid compression identity signature")

        if self.generation is not None and (
            type(self.generation) is not int or self.generation < 1
        ):
            raise TaskV3Error("Invalid compression identity generation")

        if type(self.quoted) is not bool:
            raise TaskV3Error("Invalid compression identity quoting flag")

    @classmethod
    def from_unit(cls, identity):
        return cls(
            kind=identity.kind,
            name=identity.name,
            schema=identity.schema,
            subobject=identity.subobject,
            signature=identity.signature,
            generation=identity.generation,
            quoted=identity.quoted,
        )

    def key(self):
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

    def label(self):
        if self.kind == "column" and self.subobject is not None:
            table = (
                f"{self.schema}.{self.subobject}"
                if self.schema is not None
                else self.subobject
            )
            return f"column:{table}.{self.name}"

        parts = []

        if self.schema is not None:
            parts.append(self.schema)

        parts.append(self.name)

        if self.subobject is not None:
            parts.append(self.subobject)

        text = ".".join(parts)

        if self.kind not in (
            "table", "view", "materialized_view", "sequence", "index",
            "column",
        ):
            text = f"{self.kind}:{text}"

        if self.signature is not None:
            text = f"{text}({', '.join(self.signature)})"

        if self.generation is not None:
            text = f"{text}@g{self.generation}"

        return text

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
class CompressionEvidence:
    """One declaration site, carried through compression unchanged."""

    file: str
    line: int
    column: int
    statement_kind: str | None = None

    def __post_init__(self):
        if not isinstance(self.file, str) or not self.file:
            raise TaskV3Error("Evidence file required")

        for name in ("line", "column"):
            value = getattr(self, name)

            if type(value) is not int or value < 1:
                raise TaskV3Error(f"Invalid evidence {name}")

    def key(self):
        return (self.file, self.line, self.column)

    def as_report(self):
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "statement_kind": self.statement_kind,
        }


@dataclass(frozen=True, slots=True)
class SemanticFact:
    """One normalized structural statement about one identity.

    ``ordinal`` preserves declaration order where the order is meaningful
    (columns of a table, columns of a composite key). It is ``-1`` when the
    fact has no order.
    """

    subject: str
    kind: str
    attribute: str
    value: str
    ordinal: int = -1
    origin: FactOrigin = FactOrigin.AST
    classification: InformationClass = InformationClass.COMPRESSIBLE
    evidence: tuple[CompressionEvidence, ...] = ()

    def __post_init__(self):
        for name in ("subject", "kind", "attribute"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise TaskV3Error(f"Fact {name} required")

        if not isinstance(self.value, str):
            raise TaskV3Error("Fact value must be a string")

        if type(self.ordinal) is not int:
            raise TaskV3Error("Fact ordinal must be an integer")

        if not isinstance(self.origin, FactOrigin):
            raise TaskV3Error("Invalid fact origin")

        if not isinstance(self.classification, InformationClass):
            raise TaskV3Error("Invalid fact classification")

        if not isinstance(self.evidence, tuple) or not all(
            isinstance(item, CompressionEvidence) for item in self.evidence
        ):
            raise TaskV3Error("Invalid fact evidence")

    def key(self):
        """Deduplication key: identity + normalized fact, not its origin."""

        return (
            self.subject,
            self.kind,
            self.attribute,
            self.value,
            self.ordinal,
        )

    def render(self):
        if self.ordinal >= 0:
            return f"{self.attribute}[{self.ordinal}] = {self.value}"

        return f"{self.attribute} = {self.value}"

    def as_report(self):
        return {
            "subject": self.subject,
            "kind": self.kind,
            "attribute": self.attribute,
            "value": self.value,
            "ordinal": self.ordinal,
            "origin": str(self.origin),
            "classification": str(self.classification),
        }


@dataclass(frozen=True, slots=True)
class CompressionUnit:
    """One identity, its facts and how it will be represented."""

    identity: CompressionIdentity
    mode: CompressionMode
    facts: tuple[SemanticFact, ...]
    knowledge: str = "unknown"
    origins: tuple[FactOrigin, ...] = ()
    evidence: tuple[CompressionEvidence, ...] = ()
    requirement_ids: tuple[str, ...] = ()
    protected: bool = False
    limitations: tuple[str, ...] = ()
    external_signals: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.identity, CompressionIdentity):
            raise TaskV3Error("CompressionIdentity required")

        if not isinstance(self.mode, CompressionMode):
            raise TaskV3Error("CompressionMode required")

        for name, kind in (
            ("facts", SemanticFact),
            ("origins", FactOrigin),
            ("evidence", CompressionEvidence),
            ("limitations", str),
            ("external_signals", str),
        ):
            value = getattr(self, name)

            if not isinstance(value, tuple) or not all(
                isinstance(item, kind) for item in value
            ):
                raise TaskV3Error(f"Invalid unit {name}")

        if not isinstance(self.requirement_ids, tuple) or not all(
            isinstance(item, str) and item
            for item in self.requirement_ids
        ):
            raise TaskV3Error("Invalid unit requirement ids")

        if type(self.protected) is not bool:
            raise TaskV3Error("Invalid unit protected flag")

    def key(self):
        return self.identity.key()

    def ordered_facts(self):
        return tuple(sorted(
            self.facts,
            key=lambda item: (
                item.kind,
                item.ordinal if item.ordinal >= 0 else 2**31,
                item.attribute,
                item.value,
            ),
        ))

    def as_report(self):
        return {
            "identity": self.identity.as_report(),
            "mode": str(self.mode),
            "facts": len(self.facts),
            "knowledge": self.knowledge,
            "origins": sorted({str(item) for item in self.origins}),
            "protected": self.protected,
            "requirement_ids": list(self.requirement_ids),
            "limitations": list(self.limitations),
            "external_signals": list(self.external_signals),
        }


@dataclass(frozen=True, slots=True)
class CompressionDecision:
    """Why one identity was represented the way it was."""

    identity_key: tuple
    mode: CompressionMode
    reason: str
    facts_kept: int
    facts_dropped: int

    def __post_init__(self):
        if not isinstance(self.identity_key, tuple):
            raise TaskV3Error("Decision identity key required")

        if not isinstance(self.mode, CompressionMode):
            raise TaskV3Error("CompressionMode required")

        if not isinstance(self.reason, str) or not self.reason:
            raise TaskV3Error("Decision reason required")

        for name in ("facts_kept", "facts_dropped"):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid decision {name}")

    def as_report(self):
        return {
            "identity_key": list(self.identity_key),
            "mode": str(self.mode),
            "reason": self.reason,
            "facts_kept": self.facts_kept,
            "facts_dropped": self.facts_dropped,
        }


@dataclass(frozen=True, slots=True)
class CompressionLoss:
    """One recorded loss, with the reason it happened."""

    identity_key: tuple
    kind: str
    detail: str

    def __post_init__(self):
        if not isinstance(self.identity_key, tuple):
            raise TaskV3Error("Loss identity key required")

        if self.kind not in LOSS_KINDS:
            raise TaskV3Error(f"Unknown loss kind: {self.kind}")

        if not isinstance(self.detail, str) or not self.detail:
            raise TaskV3Error("Loss detail required")

    def key(self):
        return (self.identity_key, self.kind, self.detail)

    def as_report(self):
        return {
            "identity_key": list(self.identity_key),
            "kind": self.kind,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class CompressionLimits:
    """One shared admission budget for the whole compression run."""

    max_units: int = 2000
    max_bytes_examined: int = 1_048_576
    max_facts: int = 20000
    max_evidence: int = 20000
    max_comparisons: int = 200000
    max_transformations: int = 20000
    max_references: int = 20000
    max_losses: int = 2000
    max_results: int = 200
    max_output_bytes: int = 1_048_576
    max_work: int = 500000

    def __post_init__(self):
        for name in (
            "max_units", "max_bytes_examined", "max_facts", "max_evidence",
            "max_comparisons", "max_transformations", "max_references",
            "max_losses", "max_results", "max_output_bytes", "max_work",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid compression limit: {name}")

        if self.max_units < 1 or self.max_results < 1:
            raise TaskV3Error("Compression unit limits must be positive")


@dataclass(frozen=True, slots=True)
class CompressionCoverage:
    """What compression established and what it could not."""

    complete: bool
    reasons: tuple[str, ...] = ()
    units_examined: int = 0
    units_rendered: int = 0
    facts_examined: int = 0
    facts_preserved: int = 0
    evidence_preserved: int = 0
    mandatory_preserved: int = 0
    mandatory_expected: int = 0
    truncations: tuple[str, ...] = ()

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise TaskV3Error("Invalid compression completeness")

        if not isinstance(self.reasons, tuple) or not all(
            isinstance(item, str) and item for item in self.reasons
        ):
            raise TaskV3Error("Invalid compression reasons")

        if self.complete and self.reasons:
            raise TaskV3Error("Complete compression cannot carry a reason")

        if not self.complete and not self.reasons:
            raise TaskV3Error("Incomplete compression requires a reason")

        for name in (
            "units_examined", "units_rendered", "facts_examined",
            "facts_preserved", "evidence_preserved", "mandatory_preserved",
            "mandatory_expected",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid compression coverage {name}")

        if not isinstance(self.truncations, tuple) or not all(
            isinstance(item, str) and item for item in self.truncations
        ):
            raise TaskV3Error("Invalid compression truncations")

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "units_examined": self.units_examined,
            "units_rendered": self.units_rendered,
            "facts_examined": self.facts_examined,
            "facts_preserved": self.facts_preserved,
            "evidence_preserved": self.evidence_preserved,
            "mandatory_preserved": self.mandatory_preserved,
            "mandatory_expected": self.mandatory_expected,
            "truncations": list(self.truncations),
        }


@dataclass(frozen=True, slots=True)
class CompressionReport:
    """The Core 04 result envelope.

    ``content`` is the compact representation. ``structured_full`` is the same
    admitted units rendered at ``STRUCTURED_FULL`` — the byte baseline, built
    from the same facts so no metadata is excluded to inflate a reduction.
    """

    units: tuple[CompressionUnit, ...]
    decisions: tuple[CompressionDecision, ...]
    losses: tuple[CompressionLoss, ...]
    coverage: CompressionCoverage
    content: str = ""
    structured_full: str = ""
    metrics: dict = field(default_factory=dict)
    unmet_requirements: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)
    duration_ms: int = 0
    task_intents: tuple[str, ...] = ()
    modes: tuple[CompressionMode, ...] = ()

    def __post_init__(self):
        for name, kind in (
            ("units", CompressionUnit),
            ("decisions", CompressionDecision),
            ("losses", CompressionLoss),
            ("modes", CompressionMode),
            ("limitations", str),
        ):
            value = getattr(self, name)

            if not isinstance(value, tuple) or not all(
                isinstance(item, kind) for item in value
            ):
                raise TaskV3Error(f"Invalid {name}")

        if not isinstance(self.coverage, CompressionCoverage):
            raise TaskV3Error("CompressionCoverage required")

        if not isinstance(self.content, str):
            raise TaskV3Error("Compression content must be text")

        if not isinstance(self.structured_full, str):
            raise TaskV3Error("Compression baseline must be text")

        if not isinstance(self.metrics, dict):
            raise TaskV3Error("Metrics must be a mapping")

        if not isinstance(self.resources, dict):
            raise TaskV3Error("Resources must be a mapping")

        if not isinstance(self.unmet_requirements, tuple) or not all(
            isinstance(item, str) and item
            for item in self.unmet_requirements
        ):
            raise TaskV3Error("Invalid unmet requirements")

        if type(self.duration_ms) is not int or self.duration_ms < 0:
            raise TaskV3Error("Invalid duration")

        keys = [item.key() for item in self.units]

        if len(keys) != len(set(keys)):
            raise TaskV3Error("Duplicate compressed unit")

    def for_kind(self, kind):
        return tuple(
            item for item in self.units if item.identity.kind == kind
        )

    def to_payload(self):
        return {
            "engine": "context_optimizer_v3",
            "core": "semantic_compression",
            "scope": "structural_representation",
            "task_intents": list(self.task_intents),
            "modes": [str(item) for item in self.modes],
            "units": [item.as_report() for item in self.units],
            "decisions": [item.as_report() for item in self.decisions],
            "losses": [item.as_report() for item in self.losses],
            "coverage": self.coverage.as_report(),
            "metrics": self.metrics,
            "unmet_requirements": list(self.unmet_requirements),
            "limitations": list(self.limitations),
            "resources": self.resources,
            "duration_ms": self.duration_ms,
            "context_selected": False,
            "compression_applied": True,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
        }


__all__ = [
    "LOSS_KINDS",
    "MODE_ORDER",
    "CompressionCoverage",
    "CompressionDecision",
    "CompressionEvidence",
    "CompressionIdentity",
    "CompressionLimits",
    "CompressionLoss",
    "CompressionMode",
    "CompressionReport",
    "CompressionUnit",
    "FactOrigin",
    "InformationClass",
    "SemanticFact",
]
