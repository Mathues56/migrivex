"""Retrieval contracts for Core 07.

A retrieval answers "which admitted units match this filter", and says which
of them it could return, which were ambiguous, which were cut by a limit and
which were unavailable. A search with no results is ``no_match`` — it never
asserts that the object does not exist in the database or in history.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .limits import TaskV3Error

#: Unit kinds a filter may name. Mirrors Core 02's vocabulary so a match is
#: against the same identity space the ranking uses.
RETRIEVAL_KINDS = (
    "table", "column", "index", "view", "materialized_view", "sequence",
    "function", "procedure", "trigger", "policy", "role", "schema",
    "constraint", "migration", "type", "extension", "unknown",
)


class MatchKind(StrEnum):
    """Why a unit was or was not returned."""

    FOUND = "found"
    AMBIGUOUS = "ambiguous"
    NOT_FOUND = "not_found"
    OMITTED = "omitted"
    UNAVAILABLE = "unavailable"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class RetrievalFilter:
    """Predicates a unit must satisfy. ``None`` means "do not constrain"."""

    kind: str | None = None
    name: str | None = None
    schema: str | None = None
    subobject: str | None = None
    generation: int | None = None
    signature: tuple[str, ...] | None = None
    migration: str | None = None
    requirement: str | None = None
    evidence_file: str | None = None
    quoted: bool | None = None

    def __post_init__(self):
        if self.kind is not None and self.kind not in RETRIEVAL_KINDS:
            raise TaskV3Error(f"Unknown retrieval kind: {self.kind}")

        for name in (
            "name", "schema", "subobject", "migration", "requirement",
            "evidence_file",
        ):
            value = getattr(self, name)

            if value is not None and (
                not isinstance(value, str) or not value
            ):
                raise TaskV3Error(f"Invalid filter {name}")

        if self.generation is not None and (
            type(self.generation) is not int or self.generation < 1
        ):
            raise TaskV3Error("Invalid filter generation")

        if self.signature is not None and (
            not isinstance(self.signature, tuple)
            or not all(isinstance(i, str) and i for i in self.signature)
        ):
            raise TaskV3Error("Invalid filter signature")

        if self.quoted is not None and type(self.quoted) is not bool:
            raise TaskV3Error("Invalid filter quoted flag")

    def is_empty(self):
        return all(
            getattr(self, name) is None
            for name in (
                "kind", "name", "schema", "subobject", "generation",
                "signature", "migration", "requirement", "evidence_file",
                "quoted",
            )
        )


@dataclass(frozen=True, slots=True)
class RetrievalScope:
    """The admitted snapshot a retrieval runs against."""

    project: str
    migrations: tuple[str, ...]
    snapshot: str

    def __post_init__(self):
        for name in ("project", "snapshot"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise TaskV3Error(f"Retrieval scope {name} required")

        if not isinstance(self.migrations, tuple):
            raise TaskV3Error("Retrieval scope migrations must be a tuple")


@dataclass(frozen=True, slots=True)
class RetrievalCursor:
    """A position in a deterministic ordered result list."""

    scope: str
    offset: int
    limit: int

    def __post_init__(self):
        for name in ("scope",):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise TaskV3Error("Cursor scope required")

        if type(self.offset) is not int or self.offset < 0:
            raise TaskV3Error("Invalid cursor offset")

        if type(self.limit) is not int or self.limit < 1:
            raise TaskV3Error("Invalid cursor limit")

    def as_report(self):
        return {
            "scope": self.scope,
            "offset": self.offset,
            "limit": self.limit,
        }


@dataclass(frozen=True, slots=True)
class RetrievedContextUnit:
    """One unit returned, with its identity and the reason it matched."""

    kind: str
    name: str
    schema: str | None
    subobject: str | None
    generation: int | None
    quoted: bool
    match: MatchKind
    reason: str
    evidence: tuple = ()
    requirement_ids: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.match, MatchKind):
            raise TaskV3Error("MatchKind required")

        if not isinstance(self.kind, str) or not self.kind:
            raise TaskV3Error("Retrieved unit kind required")

        if not isinstance(self.name, str) or not self.name:
            raise TaskV3Error("Retrieved unit name required")

    def identity_key(self):
        return (
            self.kind,
            self.schema or "",
            self.name,
            self.subobject or "",
            -1 if self.generation is None else self.generation,
            self.quoted,
        )

    def as_report(self):
        return {
            "kind": self.kind,
            "name": self.name,
            "schema": self.schema,
            "subobject": self.subobject,
            "generation": self.generation,
            "quoted": self.quoted,
            "match": str(self.match),
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class RetrievalCoverage:
    """Whether the retrieval examined the whole admitted snapshot."""

    complete: bool
    reasons: tuple[str, ...] = ()
    examined: int = 0
    matched: int = 0
    truncated: tuple[str, ...] = ()

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise TaskV3Error("Invalid retrieval completeness")

        if self.complete and self.reasons:
            raise TaskV3Error("Complete retrieval cannot carry a reason")

        if not self.complete and not self.reasons:
            raise TaskV3Error("Incomplete retrieval requires a reason")


@dataclass(frozen=True, slots=True)
class RetrievalLimits:
    """Bounds for a single retrieval."""

    max_results: int = 200
    max_examined: int = 20000
    max_comparisons: int = 200000
    max_work: int = 500000

    def __post_init__(self):
        for name in (
            "max_results", "max_examined", "max_comparisons", "max_work",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 1:
                raise TaskV3Error(f"Invalid retrieval limit: {name}")


@dataclass(frozen=True, slots=True)
class RetrievalReport:
    """The result of one selective retrieval."""

    filter: RetrievalFilter
    scope: RetrievalScope
    units: tuple[RetrievedContextUnit, ...]
    coverage: RetrievalCoverage
    status: MatchKind
    cursor: RetrievalCursor | None = None
    next_cursor: RetrievalCursor | None = None
    limitations: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.filter, RetrievalFilter):
            raise TaskV3Error("RetrievalFilter required")

        if not isinstance(self.scope, RetrievalScope):
            raise TaskV3Error("RetrievalScope required")

        if not isinstance(self.units, tuple) or not all(
            isinstance(item, RetrievedContextUnit) for item in self.units
        ):
            raise TaskV3Error("Invalid retrieval units")

        if not isinstance(self.status, MatchKind):
            raise TaskV3Error("Retrieval status required")

    def to_payload(self):
        return {
            "status": str(self.status),
            "units": [item.as_report() for item in self.units],
            "coverage": {
                "complete": self.coverage.complete,
                "reasons": list(self.coverage.reasons),
                "examined": self.coverage.examined,
                "matched": self.coverage.matched,
                "truncated": list(self.coverage.truncated),
            },
            "scope": {
                "project": self.scope.project,
                "migrations": len(self.scope.migrations),
                "snapshot": self.scope.snapshot,
            },
            "cursor": None if self.cursor is None else self.cursor.as_report(),
            "next_cursor": (
                None if self.next_cursor is None
                else self.next_cursor.as_report()
            ),
            "limitations": list(self.limitations),
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
        }


__all__ = [
    "RETRIEVAL_KINDS",
    "MatchKind",
    "RetrievalCoverage",
    "RetrievalCursor",
    "RetrievalFilter",
    "RetrievalLimits",
    "RetrievalReport",
    "RetrievalScope",
    "RetrievedContextUnit",
]
