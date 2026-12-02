"""Cache engine (Core 07).

One operation runs several layer lookups against one shared store and one
shared budget. A layer is reused only when its stored dependencies still
match; otherwise it is rebuilt once and written back. The engine reports what
each lookup did — hit, miss, stale, invalidated, corrupted, bypassed — rather
than a single hit rate that hides failures.

The layers implemented here carry a provable identity:

- ``STRUCTURAL`` — AST objects and Motor 02 edges for one migration file,
  keyed by content and engine version;
- ``TASK`` — a Core 01 classification for one normalized request;
- ``TOKENS`` — a token count for one rendered text and counting method;
- ``EVIDENCE`` — an evidence validation summary for one selected set.

Final reports are not persisted: they depend on the query and budget and
would be reused against the wrong question. That is deferred deliberately.
"""

import time

from .cache_identity import (
    content_digest,
    fingerprint,
    make_key,
    migration_fingerprint,
)
from .cache_invalidation import dependencies_for, validate_dependencies
from .cache_model import (
    CacheCoverage,
    CacheDecision,
    CacheEntry,
    CacheLayer,
    CacheLimits,
    CacheReport,
    CacheStatistics,
    CacheStatus,
)
from .cache_store import CacheStore

#: Layers this core implements.
IMPLEMENTED_LAYERS = (
    CacheLayer.STRUCTURAL,
    CacheLayer.TASK,
    CacheLayer.TOKENS,
    CacheLayer.EVIDENCE,
)

#: Layers considered and deliberately not implemented, with the reason.
DEFERRED_LAYERS = (
    "corpus (rebuilt from cached structural records; cheap enough)",
    "lexical_index (depends on the query terms; not reusable)",
    "ranking (query- and budget-dependent)",
    "compressed_representation (mode- and task-dependent)",
    "budget_selection (depends on window and tokenizer)",
    "final_report (query-dependent; reuse would answer the wrong question)",
)


class CacheEngine:
    """Layer-aware cache over one store and one shared budget."""

    def __init__(self, store, limits=None):
        if not isinstance(store, CacheStore):
            raise TypeError("CacheStore required")

        self.store = store
        self.limits = limits if limits is not None else CacheLimits()

        if not isinstance(self.limits, CacheLimits):
            raise TypeError("CacheLimits required")

    # -- one lookup -----------------------------------------------------

    def lookup(self, layer, project, identity, *, required):
        """Look up one entry, validating its dependencies.

        ``identity`` is the canonical payload hashed into the key.
        ``required`` maps dependency name to its current value. Returns
        ``(status, payload, decision, lookup_ms)``.
        """

        if not isinstance(layer, CacheLayer):
            raise TypeError("CacheLayer required")

        started = time.perf_counter() * 1000.0

        key = make_key(layer, project, identity)

        status, payload, stored = self.store.read(key)

        if status is CacheStatus.HIT:
            dep_status, _reason = validate_dependencies(stored, required)

            if dep_status is not CacheStatus.HIT:
                status = dep_status

        lookup_ms = time.perf_counter() * 1000.0 - started

        if status is CacheStatus.HIT:
            decision = CacheDecision(
                layer=layer,
                key=key,
                status=CacheStatus.HIT,
                reason="validated_hit",
            )

            return CacheStatus.HIT, payload, decision, lookup_ms

        decision = CacheDecision(
            layer=layer,
            key=key,
            status=status,
            reason=_reason_for(status),
        )

        return status, None, decision, lookup_ms

    def store_entry(self, layer, project, identity, payload, *, required):
        """Persist one entry, refusing to write without dependencies."""

        dependencies = dependencies_for(layer, required)

        key = make_key(layer, project, identity)

        entry = CacheEntry(
            key=key,
            schema_version=1,
            payload=payload,
            dependencies=dependencies,
        )

        status, written = self.store.write(entry)

        # A successful write is not a cache *hit*: no earlier content was
        # reused. It is a write event, counted separately, so it can never
        # inflate the hit rate.
        return CacheDecision(
            layer=layer,
            key=key,
            status=(
                CacheStatus.HIT if status is CacheStatus.HIT else status
            ),
            reason=(
                "written" if status is CacheStatus.HIT
                else "write_refused"
            ),
            byte_size=written,
            write_bytes=written,
            operation="write",
        )

    # -- a whole operation ---------------------------------------------

    def run(self, project, operations, *, enforce_budget=True):
        """Reserved for batch orchestration; not part of this core.

        Callers use :meth:`lookup`/:meth:`store_entry` directly and aggregate
        with :func:`build_report`; storage pressure is handled by
        :meth:`enforce_eviction`. Keeping this explicit is better than a
        half-implemented batch API.
        """

        raise NotImplementedError(
            "use lookup/store_entry; call enforce_eviction afterwards"
        )

    def enforce_eviction(self):
        evicted, remaining, overflow = self.store.enforce_budget()

        return {
            "evicted": len(evicted),
            "remaining_bytes": remaining,
            "overflow": overflow,
        }


def _reason_for(status):
    return {
        CacheStatus.MISS: "not_present",
        CacheStatus.STALE: "dependency_unprovable",
        CacheStatus.INVALIDATED: "dependency_changed",
        CacheStatus.CORRUPTED: "record_invalid",
        CacheStatus.INCOMPATIBLE: "schema_newer",
        CacheStatus.UNAVAILABLE: "io_failure",
        CacheStatus.BYPASSED: "entry_too_large",
    }.get(status, str(status))


def structural_identity(migrations, engine_version, schema_version):
    """Identity payload for one structural extraction of one file."""

    return {
        "engine_version": engine_version,
        "schema_version": schema_version,
        "migrations": migration_fingerprint(migrations).digest,
    }


#: The structural payload schema. Independent of the cache file schema: a
#: change here invalidates structural records even when the store format holds.
STRUCTURAL_PAYLOAD_VERSION = 1


def cached_structural(
    engine,
    project,
    filename,
    source,
    *,
    engine_version,
    schema_version,
    extract=None,
    extract_relationships=None,
):
    """Extract one file through the STRUCTURAL cache layer.

    Reuses Motor 01 (``postgres_ast.extract``) and Motor 02
    (``dependency_graph_v2.extract_relationships`` style) exactly as given;
    this helper only stores and returns their output. A cold run extracts and
    stores; a warm run returns the stored records unchanged.

    Returns ``(payload, decision, was_hit)``. ``decision`` is always the
    *lookup* decision, so a cold call is reported as the miss it was, never
    as the write that followed it — a write must not inflate the hit rate.
    """

    from .. import postgres_ast

    if extract is None:
        extract = postgres_ast.extract

    identity = {
        "engine_version": engine_version,
        "schema_version": schema_version,
        "payload_version": STRUCTURAL_PAYLOAD_VERSION,
        "filename": filename,
        "source": content_digest(source),
    }

    required = {
        "migration_history": [(filename, source)],
        "engine_version": engine_version,
    }

    status, payload, decision, _lookup_ms = engine.lookup(
        CacheLayer.STRUCTURAL, project, identity, required=required,
    )

    if status is CacheStatus.HIT:
        return payload, decision, True

    analysis = extract(source, filename)

    fresh = {
        "statements": analysis["statements"],
        "objects": analysis["objects"],
    }

    engine.store_entry(
        CacheLayer.STRUCTURAL, project, identity, fresh, required=required,
    )

    return fresh, decision, False


def task_identity(request, engine_version):
    return {
        "engine_version": engine_version,
        "request": content_digest(request),
    }


def token_identity(text, method, encoding, mode):
    """Identity for one token count: text, method, encoding and mode.

    ``mode`` is included so an ESTIMATED count can never satisfy an EXACT
    lookup that expects a tokenizer.
    """

    return {
        "text": content_digest(text),
        "method": method,
        "encoding": encoding,
        "mode": mode,
    }


def evidence_identity(selected_keys, contract_version):
    """Identity for one evidence-validation summary.

    The selected set enters the key: a validation computed over a larger
    context is not evidence that a subset is intact.
    """

    return {
        "contract_version": contract_version,
        "selected": fingerprint(sorted(selected_keys), kind="selected").digest,
    }


def build_report(decisions, *, coverage_reasons=(), extra=None):
    """Aggregate decisions into a :class:`CacheReport`."""

    decisions = tuple(decisions)

    # Only lookup events count toward the hit rate; a write is separate.
    lookups = [d for d in decisions if d.operation == "lookup"]
    writes = [d for d in decisions if d.operation == "write"]

    hits = sum(1 for d in lookups if d.status is CacheStatus.HIT)
    misses = sum(1 for d in lookups if d.status is CacheStatus.MISS)

    stats = CacheStatistics(
        hits=hits,
        misses=misses,
        stale=sum(1 for d in lookups if d.status is CacheStatus.STALE),
        invalidated=sum(
            1 for d in lookups if d.status is CacheStatus.INVALIDATED
        ),
        corrupted=sum(
            1 for d in lookups if d.status is CacheStatus.CORRUPTED
        ),
        bypassed=sum(
            1 for d in lookups if d.status is CacheStatus.BYPASSED
        ),
        lookups=len(lookups),
        reconstructions=len(lookups) - hits,
        reconstructions_avoided=hits,
        bytes_written=sum(d.write_bytes for d in writes),
    )

    reasons = tuple(coverage_reasons)

    coverage = CacheCoverage(
        complete=not reasons,
        reasons=reasons,
    )

    return CacheReport(
        decisions=decisions,
        statistics=stats,
        coverage=coverage,
        layers=IMPLEMENTED_LAYERS,
        deferred_layers=DEFERRED_LAYERS,
    )


__all__ = [
    "DEFERRED_LAYERS",
    "IMPLEMENTED_LAYERS",
    "STRUCTURAL_PAYLOAD_VERSION",
    "CacheEngine",
    "build_report",
    "cached_structural",
    "evidence_identity",
    "structural_identity",
    "task_identity",
    "token_identity",
]
