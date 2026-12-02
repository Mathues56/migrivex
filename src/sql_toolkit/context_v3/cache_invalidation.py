"""Cache invalidation for Core 07.

An entry is reused only when *every* dependency it declared still hashes to
the same value. This is conservative: it invalidates when a dependency
changed, and it also invalidates when a dependency is *missing*, because a
vanished upstream is not evidence that the downstream is still valid.

The layer graph is declared, not discovered. A change to migration content
invalidates AST records, which invalidates the corpus, the graph, ranking,
compression, budget and evidence — everything downstream. A change to a
budget alone invalidates only the budget layer. When no selective rule can be
proved, the caller falls back to global invalidation for the affected
project; incremental invalidation is never *claimed* beyond what this module
can show.
"""

from .cache_identity import content_digest
from .cache_model import CacheDependency, CacheLayer, CacheStatus


class InvalidationError(ValueError):
    """Invalid invalidation input."""


#: What each layer is derived from. A layer's entry is valid only while every
#: upstream layer it names is unchanged. The direction is upstream -> layer.
UPSTREAM = {
    CacheLayer.STRUCTURAL: ("migration_history", "engine_version"),
    CacheLayer.TASK: ("task_request",),
    CacheLayer.TOKENS: ("rendered_text", "counting_method"),
    CacheLayer.EVIDENCE: (
        "migration_history", "task_request", "selected_keys",
    ),
}


def dependencies_for(layer, current):
    """Build dependency records for ``layer`` from current digests.

    ``current`` maps a dependency name to the value it currently hashes to.
    A dependency the caller cannot supply is reported as missing so the write
    is refused, never written with a fabricated digest.
    """

    if not isinstance(layer, CacheLayer):
        raise InvalidationError("CacheLayer required")

    required = UPSTREAM.get(layer, ())
    dependencies = []

    for name in required:
        if name not in current:
            raise InvalidationError(
                f"Missing dependency for {layer}: {name}"
            )

        value = current[name]

        if isinstance(value, str):
            digest = content_digest(value)
        else:
            from .cache_identity import fingerprint

            digest = fingerprint(value, kind=name).digest

        dependencies.append(CacheDependency(name=name, digest=digest))

    return tuple(dependencies)


def validate_dependencies(stored, current):
    """Return ``(status, reason)`` for a set of stored dependencies.

    ``HIT`` only when the stored dependency set exactly matches what the
    caller can prove now. A changed digest is ``INVALIDATED``; a dependency
    that is no longer derivable is ``STALE`` (we cannot confirm it, which is
    not the same as confirming it is wrong); no stored dependencies means the
    record cannot be trusted and is ``STALE`` too.
    """

    if not stored:
        return CacheStatus.STALE, "no_dependencies_recorded"

    by_name = {item.name: item.digest for item in stored}

    required = set()

    for name, digest in _current_digests(current):
        required.add(name)

        recorded = by_name.get(name)

        if recorded is None:
            return CacheStatus.STALE, f"dependency_not_recorded:{name}"

        if recorded != digest:
            return CacheStatus.INVALIDATED, f"dependency_changed:{name}"

    for name in by_name:
        if name not in required:
            return CacheStatus.STALE, f"dependency_unknown_now:{name}"

    return CacheStatus.HIT, "dependencies_match"


def _current_digests(current):
    from .cache_identity import fingerprint

    for name, value in current.items():
        if isinstance(value, str):
            yield name, content_digest(value)
        else:
            yield name, fingerprint(value, kind=name).digest


def layer_invalidates(upstream_change):
    """Layers a change invalidates, for the conservative fallback.

    A change to ``migration_history`` invalidates every layer; a change to
    ``counting_method`` invalidates only tokens. The mapping is deliberately
    coarse where finer attribution cannot be proved.
    """

    mapping = {
        "migration_history": (
            CacheLayer.STRUCTURAL, CacheLayer.EVIDENCE,
        ),
        "engine_version": (CacheLayer.STRUCTURAL,),
        "task_request": (CacheLayer.TASK, CacheLayer.EVIDENCE),
        "rendered_text": (CacheLayer.TOKENS,),
        "counting_method": (CacheLayer.TOKENS,),
        "selected_keys": (CacheLayer.EVIDENCE,),
    }

    return tuple(mapping.get(upstream_change, ()))


def is_global_change(upstream_change):
    """Whether a change forces global invalidation for the project."""

    return upstream_change in ("migration_history", "engine_version")


__all__ = [
    "UPSTREAM",
    "InvalidationError",
    "dependencies_for",
    "is_global_change",
    "layer_invalidates",
    "validate_dependencies",
]
