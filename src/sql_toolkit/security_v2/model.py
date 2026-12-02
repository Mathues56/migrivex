"""Immutable contracts for static security analysis."""

from dataclasses import dataclass
from enum import StrEnum


class KnowledgeState(StrEnum):
    KNOWN = "known"
    INFERRED = "inferred"
    UNKNOWN = "unknown"
    AMBIGUOUS = "ambiguous"
    UNSUPPORTED = "unsupported"


class EnvironmentProfile(StrEnum):
    POSTGRESQL = "postgresql"
    SUPABASE_MANAGED = "supabase_managed"
    SUPABASE_SELF_HOSTED = "supabase_self_hosted"
    UNKNOWN = "unknown"


class FindingKind(StrEnum):
    OBSERVATION = "observation"
    POTENTIAL_RISK = "potential_risk"
    INCONCLUSIVE = "inconclusive"
    UNSUPPORTED = "unsupported"


class Confidence(StrEnum):
    STATIC_EVIDENCE = "static_evidence"
    INFERRED = "inferred"
    UNKNOWN = "unknown"


class Severity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class ObjectIdentity:
    kind: str
    schema: str | None
    name: str
    signature: tuple[str, ...] | None = None
    generation: int | None = None

    def __post_init__(self):
        if not self.kind.strip():
            raise ValueError("Object kind required")

        if not self.name:
            raise ValueError("Object name required")

        if self.schema == "":
            raise ValueError("Empty schema")

        if self.generation is not None:
            if type(self.generation) is not int:
                raise ValueError("Invalid generation")

            if self.generation < 1:
                raise ValueError("Invalid generation")

        if self.signature is not None:
            if not isinstance(self.signature, tuple):
                raise ValueError("Signature must be immutable")

            if not all(
                isinstance(value, str) and value
                for value in self.signature
            ):
                raise ValueError("Invalid signature")


@dataclass(frozen=True, slots=True)
class Evidence:
    file: str
    line: int
    column: int
    offset: int
    statement_type: str

    def __post_init__(self):
        if not self.file or not self.statement_type:
            raise ValueError("Evidence source required")

        if self.line < 1 or self.column < 1:
            raise ValueError("Invalid source location")

        if self.offset < 0:
            raise ValueError("Invalid source offset")


@dataclass(frozen=True, slots=True)
class SecurityFinding:
    rule_id: str
    identity: ObjectIdentity
    kind: FindingKind
    severity: Severity
    confidence: Confidence
    message: str
    evidence: tuple[Evidence, ...]
    limitations: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.rule_id or not self.message:
            raise ValueError("Finding metadata required")

        if not isinstance(self.evidence, tuple):
            raise ValueError("Evidence must be immutable")

        if not self.evidence:
            raise ValueError("Finding requires evidence")

        if not all(
            isinstance(item, Evidence)
            for item in self.evidence
        ):
            raise ValueError("Invalid evidence")

        if not isinstance(self.limitations, tuple):
            raise ValueError("Limitations must be immutable")
