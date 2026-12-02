"""Retrieval engine (Core 07).

A retrieval is a query over an already-admitted snapshot — the units earlier
cores produced. It never re-extracts the project, never re-runs BM25 or
PageRank, and never claims that an empty result means the object does not
exist.

Scope is part of the answer. A result over the historical corpus is reported
as such; a cursor is bound to the snapshot it was issued for, so a stale
cursor is refused rather than silently answering a different context.
"""

import time

from .retrieval_index import RetrievalIndex
from .retrieval_model import (
    MatchKind,
    RetrievalCoverage,
    RetrievalCursor,
    RetrievalFilter,
    RetrievalLimits,
    RetrievalReport,
    RetrievalScope,
)


class RetrievalEngine:
    """Answer identity/category queries over admitted units."""

    def __init__(self, limits=None):
        self.limits = limits if limits is not None else RetrievalLimits()

        if not isinstance(self.limits, RetrievalLimits):
            raise TypeError("RetrievalLimits required")

    def scope_for(self, project, migrations):
        """Build a scope from the ordered ``(filename, source)`` history.

        A scope with no units has an empty snapshot; a retrieval over real
        units produces its own snapshot, so this is only a convenience for
        callers that need the scope before building an index.
        """

        names = tuple(
            filename for filename, _source in migrations
        )

        from .cache_identity import content_digest

        snapshot = content_digest(
            repr([[name, 0, 0] for name in names])
        )

        return RetrievalScope(
            project=project,
            migrations=names,
            snapshot=snapshot,
        )

    def retrieve(self, units, scope, predicate, *, limits=None, cursor=None):
        """Return a :class:`RetrievalReport` for ``predicate`` over ``units``.
        """

        if limits is not None and not isinstance(limits, RetrievalLimits):
            raise TypeError("RetrievalLimits required")

        effective = self.limits if limits is None else limits

        if not isinstance(predicate, RetrievalFilter):
            raise TypeError("RetrievalFilter required")

        started = time.perf_counter() * 1000.0

        index = RetrievalIndex(units, scope, effective)

        # Rebind the scope to this index's own snapshot so a cursor is always
        # validated against the exact admitted set it was issued for.
        snapshot = index.snapshot()
        bound = RetrievalScope(
            project=scope.project,
            migrations=scope.migrations,
            snapshot=snapshot,
        )

        if cursor is not None and cursor.scope != snapshot:
            return RetrievalReport(
                filter=predicate,
                scope=bound,
                units=(),
                coverage=RetrievalCoverage(
                    complete=False,
                    reasons=("cursor_snapshot_mismatch",),
                ),
                status=MatchKind.UNAVAILABLE,
                cursor=cursor,
                limitations=("stale_cursor",),
            )

        page, (examined, matched, truncated) = index.find(
            predicate, cursor=cursor,
        )

        page = tuple(page)

        if matched == 0:
            status = MatchKind.NOT_FOUND
        elif any(item.match is MatchKind.AMBIGUOUS for item in page):
            status = MatchKind.AMBIGUOUS
        else:
            status = MatchKind.FOUND

        coverage = RetrievalCoverage(
            complete=not truncated,
            reasons=truncated,
            examined=examined,
            matched=matched,
            truncated=truncated,
        )

        next_cursor = None
        consumed = max(
            cursor.offset if cursor is not None else 0, 0,
        ) + len(page)

        if matched > consumed:
            next_cursor = RetrievalCursor(
                scope=snapshot,
                offset=consumed,
                limit=(
                    cursor.limit if cursor is not None
                    else effective.max_results
                ),
            )

        elapsed = int(time.perf_counter() * 1000.0 - started)

        return RetrievalReport(
            filter=predicate,
            scope=bound,
            units=page,
            coverage=coverage,
            status=status,
            cursor=cursor,
            next_cursor=next_cursor,
            limitations=(
                ("result_truncated",) if truncated else ()
            ),
            resources={
                "units_indexed": len(index),
                "examined": examined,
                "matched": matched,
                "duration_ms": elapsed,
            },
        )


def retrieve_units(units, scope, predicate, **options):
    """Module-level convenience wrapper."""

    limits = options.pop("limits", None)

    return RetrievalEngine(limits).retrieve(
        units, scope, predicate, **options,
    )


__all__ = [
    "RetrievalEngine",
    "retrieve_units",
]
