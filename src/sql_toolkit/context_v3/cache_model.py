"""Cache contracts for Core 07.

A cache entry is only ever *reused* after its identity, schema version and
dependencies were validated. A payload that arrives without a matching key is
reported as a miss, not reinterpreted.

Nothing here executes SQL, touches a database or trusts a persisted file. A
stored record is untrusted input until :mod:`cache_store` has validated its
shape, and the checks here are the ones a caller cannot skip.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .limits import TaskV3Error


class CacheStatus(StrEnum):
    HIT = "hit"
    MISS = "miss"
    STALE = "stale"
    INVALIDATED = "invalidated"
    CORRUPTED = "corrupted"
    INCOMPATIBLE = "incompatible"
    BYPASSED = "bypassed"
    UNAVAILABLE = "unavailable"


class CacheLayer(StrEnum):
    """The layers that carry a provable identity and invalidation.

    A layer not listed here is deliberately not cached. See
    ``docs/context-v3/CACHE_RETRIEVAL_CORE.md``.
    """

    TASK = "task"
    STRUCTURAL = "structural"
    TOKENS = "tokens"
    EVIDENCE = "evidence"


@dataclass(frozen=True, slots=True)
class CacheKey:
    """A namespaced key: the layer, the project, and a content digest."""

    layer: CacheLayer
    project: str
    digest: str

    def __post_init__(self):
        if not isinstance(self.layer, CacheLayer):
            raise TaskV3Error("CacheLayer required")

        for name in ("project", "digest"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise TaskV3Error(f"Cache key {name} required")

            if len(value) > 128:
                raise TaskV3Error(f"Cache key {name} too long")

            if not all(
                character in "0123456789abcdef"
                for character in value
            ):
                raise TaskV3Error(f"Cache key {name} must be hex")

    def as_report(self):
        return {
            "layer": str(self.layer),
            "project": self.project,
            "digest": self.digest,
        }


@dataclass(frozen=True, slots=True)
class CacheNamespace:
    """The on-disk scope a key lives in: one project, one layer."""

    project: str
    layer: CacheLayer

    def __post_init__(self):
        if not isinstance(self.layer, CacheLayer):
            raise TaskV3Error("CacheLayer required")

        if not isinstance(self.project, str) or not self.project:
            raise TaskV3Error("Cache namespace project required")

        if not all(
            character in "0123456789abcdef"
            for character in self.project
        ):
            raise TaskV3Error("Cache namespace project must be hex")

    def parts(self):
        """Path components, relative to the cache root.

        Never derived from a user-supplied path, so a project name cannot
        traverse out of the cache directory.
        """

        return ("v3", self.project, str(self.layer))


@dataclass(frozen=True, slots=True)
class CacheFingerprint:
    """A canonical content digest and what it covers."""

    digest: str
    size: int
    kind: str

    def __post_init__(self):
        if not isinstance(self.digest, str) or len(self.digest) != 64:
            raise TaskV3Error("Fingerprint digest must be 64 hex characters")

        if not all(
            character in "0123456789abcdef"
            for character in self.digest
        ):
            raise TaskV3Error("Fingerprint digest must be hex")

        if type(self.size) is not int or self.size < 0:
            raise TaskV3Error("Invalid fingerprint size")

        if not isinstance(self.kind, str) or not self.kind:
            raise TaskV3Error("Fingerprint kind required")


@dataclass(frozen=True, slots=True)
class CacheDependency:
    """One upstream thing an entry depends on."""

    name: str
    digest: str

    def __post_init__(self):
        for value in (self.name, self.digest):
            if not isinstance(value, str) or not value:
                raise TaskV3Error("Dependency fields required")

    def as_report(self):
        return {"name": self.name, "digest": self.digest}


@dataclass(frozen=True, slots=True)
class CacheEntry:
    """A proposed write: payload plus everything needed to validate it."""

    key: CacheKey
    schema_version: int
    payload: dict
    dependencies: tuple[CacheDependency, ...] = ()
    limitations: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.key, CacheKey):
            raise TaskV3Error("CacheKey required")

        if type(self.schema_version) is not int or self.schema_version < 1:
            raise TaskV3Error("Invalid cache schema version")

        if not isinstance(self.payload, dict):
            raise TaskV3Error("Cache payload must be a mapping")

        for name in ("dependencies", "limitations"):
            value = getattr(self, name)

            if not isinstance(value, tuple) or not all(
                isinstance(item, (str, CacheDependency)) for item in value
            ):
                raise TaskV3Error(f"Invalid cache {name}")

        if not all(
            isinstance(item, CacheDependency) for item in self.dependencies
        ):
            raise TaskV3Error("Cache dependencies must be CacheDependency")


@dataclass(frozen=True, slots=True)
class CacheDecision:
    """What happened for one logical event, and why.

    ``operation`` separates a lookup from the write that may follow it. A
    write is not a hit: counting it as one would inflate the hit rate with
    entries the caller just rebuilt.
    """

    layer: CacheLayer
    key: CacheKey | None
    status: CacheStatus
    reason: str
    byte_size: int = 0
    read_bytes: int = 0
    write_bytes: int = 0
    operation: str = "lookup"

    def __post_init__(self):
        if not isinstance(self.layer, CacheLayer):
            raise TaskV3Error("CacheLayer required")

        if not isinstance(self.status, CacheStatus):
            raise TaskV3Error("CacheStatus required")

        if not isinstance(self.reason, str) or not self.reason:
            raise TaskV3Error("Cache decision reason required")

        if self.operation not in ("lookup", "write"):
            raise TaskV3Error("Invalid cache operation")

        for name in ("byte_size", "read_bytes", "write_bytes"):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid cache {name}")

    def as_report(self):
        return {
            "layer": str(self.layer),
            "operation": self.operation,
            "status": str(self.status),
            "reason": self.reason,
            "byte_size": self.byte_size,
        }


@dataclass(frozen=True, slots=True)
class CacheLimits:
    """One shared admission budget for a whole cache operation."""

    max_entries: int = 4096
    max_total_bytes: int = 64 * 1024 * 1024
    max_entry_bytes: int = 8 * 1024 * 1024
    max_reads: int = 100000
    max_writes: int = 10000
    max_evictions: int = 1024
    max_comparisons: int = 1000000
    max_work: int = 2000000
    #: Longest migration set this core will fingerprint in one operation.
    max_migrations: int = 10000
    #: Deepest structure a payload may carry before it is refused.
    max_payload_depth: int = 32

    def __post_init__(self):
        for name in (
            "max_entries", "max_total_bytes", "max_entry_bytes",
            "max_reads", "max_writes", "max_evictions", "max_comparisons",
            "max_work", "max_migrations", "max_payload_depth",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid cache limit: {name}")

        if self.max_entries < 1 or self.max_entry_bytes < 1:
            raise TaskV3Error("Cache limits must be positive")


@dataclass(frozen=True, slots=True)
class CacheCoverage:
    """Whether the cache answered everything or had to rebuild."""

    complete: bool
    reasons: tuple[str, ...] = ()

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise TaskV3Error("Invalid cache completeness")

        if self.complete and self.reasons:
            raise TaskV3Error("Complete cache coverage cannot carry a reason")

        if not self.complete and not self.reasons:
            raise TaskV3Error("Incomplete cache coverage requires a reason")


@dataclass(frozen=True, slots=True)
class CacheStatistics:
    """Counters for one operation. Every rate states its denominator."""

    hits: int = 0
    misses: int = 0
    stale: int = 0
    invalidated: int = 0
    evicted: int = 0
    corrupted: int = 0
    bypassed: int = 0
    lookups: int = 0
    reconstructions: int = 0
    reconstructions_avoided: int = 0
    bytes_read: int = 0
    bytes_written: int = 0
    fingerprint_ms: float = 0.0
    lookup_ms: float = 0.0
    validation_ms: float = 0.0
    serialization_ms: float = 0.0
    invalidation_ms: float = 0.0

    def __post_init__(self):
        for name in (
            "hits", "misses", "stale", "invalidated", "evicted", "corrupted",
            "bypassed", "lookups", "reconstructions",
            "reconstructions_avoided", "bytes_read", "bytes_written",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid cache statistic: {name}")

        for name in (
            "fingerprint_ms", "lookup_ms", "validation_ms",
            "serialization_ms", "invalidation_ms",
        ):
            value = getattr(self, name)

            if not isinstance(value, float) or value < 0.0:
                raise TaskV3Error(f"Invalid cache timing: {name}")

    def hit_rate(self):
        """Hits over (hits + misses). ``None`` when nothing was looked up."""

        total = self.hits + self.misses

        return self.hits / total if total else None

    def as_report(self):
        return {
            "hits": self.hits,
            "misses": self.misses,
            "stale": self.stale,
            "invalidated": self.invalidated,
            "evicted": self.evicted,
            "corrupted": self.corrupted,
            "bypassed": self.bypassed,
            "reconstructions": self.reconstructions,
            "reconstructions_avoided": self.reconstructions_avoided,
            "bytes_read": self.bytes_read,
            "bytes_written": self.bytes_written,
            "hit_rate": self.hit_rate(),
            "hit_rate_denominator": "hits + misses",
        }


@dataclass(frozen=True, slots=True)
class CacheReport:
    """The Core 07 result envelope."""

    decisions: tuple[CacheDecision, ...]
    statistics: CacheStatistics
    coverage: CacheCoverage
    layers: tuple[CacheLayer, ...] = ()
    deferred_layers: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)
    duration_ms: int = 0

    def __post_init__(self):
        if not isinstance(self.decisions, tuple) or not all(
            isinstance(item, CacheDecision) for item in self.decisions
        ):
            raise TaskV3Error("Invalid cache decisions")

        if not isinstance(self.statistics, CacheStatistics):
            raise TaskV3Error("CacheStatistics required")

        if not isinstance(self.coverage, CacheCoverage):
            raise TaskV3Error("CacheCoverage required")

    def to_payload(self):
        return {
            "core": "cache_retrieval",
            "layers": [str(item) for item in self.layers],
            "deferred_layers": list(self.deferred_layers),
            "decisions": [item.as_report() for item in self.decisions],
            "statistics": self.statistics.as_report(),
            "coverage": {
                "complete": self.coverage.complete,
                "reasons": list(self.coverage.reasons),
            },
            "limitations": list(self.limitations),
            "resources": dict(self.resources),
            "duration_ms": self.duration_ms,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
        }


__all__ = [
    "CacheCoverage",
    "CacheDecision",
    "CacheDependency",
    "CacheEntry",
    "CacheFingerprint",
    "CacheKey",
    "CacheLayer",
    "CacheLimits",
    "CacheNamespace",
    "CacheReport",
    "CacheStatistics",
    "CacheStatus",
]
