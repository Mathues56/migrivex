"""Selective retrieval index over admitted context units (Core 07).

This is not another BM25 or PageRank. It is a set of exact-match indices over
identities that Core 02 already produced, so a single object can be found
without re-running the full pipeline. The ranking cores still decide *order*;
this module only answers "which admitted units satisfy this filter".

Every result is deterministic: units are ordered by their identity key, and a
cursor walks that order without rebuilding it.
"""

from .cache_identity import content_digest
from .retrieval_model import (
    MatchKind,
    RetrievalFilter,
    RetrievalScope,
    RetrievedContextUnit,
)


class RetrievalIndexError(ValueError):
    """Invalid retrieval index input."""


def unit_identity(unit):
    """Read ``(kind, name, schema, subobject, generation, quoted, ...)``.

    Accepts a Core 02 ``ContextUnit``-like object (``.identity``) or a bare
    identity. Nothing is inferred: a field the object does not carry is
    ``None``.
    """

    identity = getattr(unit, "identity", unit)

    kind = getattr(identity, "kind", None)
    name = getattr(identity, "name", None)

    if not isinstance(kind, str) or not kind:
        raise RetrievalIndexError("Unit identity kind required")

    if not isinstance(name, str) or not name:
        raise RetrievalIndexError("Unit identity name required")

    return {
        "kind": kind,
        "name": name,
        "schema": getattr(identity, "schema", None),
        "subobject": getattr(identity, "subobject", None),
        "generation": getattr(identity, "generation", None),
        "signature": getattr(identity, "signature", None),
        "quoted": bool(getattr(identity, "quoted", False)),
    }


def _identity_key(identity):
    return (
        identity["kind"],
        identity["schema"] or "",
        identity["name"],
        identity["subobject"] or "",
        -1 if identity["generation"] is None else identity["generation"],
        identity["quoted"],
    )


def _matches(identity, unit, predicate):
    """Whether one unit satisfies a filter, with the reason it did."""

    if predicate.kind is not None and identity["kind"] != predicate.kind:
        return None

    if predicate.name is not None and identity["name"] != predicate.name:
        return None

    if predicate.schema is not None and identity["schema"] != predicate.schema:
        return None

    if (
        predicate.subobject is not None
        and identity["subobject"] != predicate.subobject
    ):
        return None

    if (
        predicate.generation is not None
        and identity["generation"] != predicate.generation
    ):
        return None

    if (
        predicate.signature is not None
        and identity["signature"] != predicate.signature
    ):
        return None

    if predicate.quoted is not None and identity["quoted"] != predicate.quoted:
        return None

    if predicate.migration is not None:
        files = {
            getattr(item, "file", None)
            for item in getattr(unit, "evidence", ()) or ()
        }

        if predicate.migration not in files:
            return None

    if (
        predicate.requirement is not None
        and predicate.requirement not in (
            getattr(unit, "requirement_ids", ()) or ()
        )
    ):
        return None

    if predicate.evidence_file is not None:
        files = {
            getattr(item, "file", None)
            for item in getattr(unit, "evidence", ()) or ()
        }

        if predicate.evidence_file not in files:
            return None

    return _reason_for(predicate)


def _reason_for(predicate):
    if predicate.kind is not None and predicate.name is not None:
        return "exact_kind_and_name"

    if predicate.name is not None:
        return "exact_name"

    if predicate.requirement is not None:
        return "requirement_link"

    if predicate.migration is not None:
        return "migration_evidence"

    if predicate.schema is not None:
        return "schema_membership"

    return "filter_match"


class RetrievalIndex:
    """Exact-match indices over one admitted snapshot."""

    def __init__(self, units, scope, limits=None):
        if not isinstance(scope, RetrievalScope):
            raise RetrievalIndexError("RetrievalScope required")

        self.scope = scope
        self.limits = limits

        self._entries = []
        self._seen = {}

        for unit in units:
            identity = unit_identity(unit)
            key = _identity_key(identity)

            if key in self._seen:
                continue

            self._seen[key] = len(self._entries)
            self._entries.append((identity, unit))

        # Stable order independent of input order.
        self._entries.sort(key=lambda pair: _identity_key(pair[0]))

    def __len__(self):
        return len(self._entries)

    def snapshot(self):
        """Digest of the admitted identity set, for cursor validation."""

        payload = [
            [*_identity_key(identity), identity["kind"]]
            for identity, _unit in self._entries
        ]

        return content_digest(
            repr(payload)
        )

    def find(self, predicate, cursor=None):
        """Return ``(units, coverage_info)`` for ``predicate``.

        ``coverage_info`` is ``(examined, matched, truncated, hit_limit)``.
        """

        if not isinstance(predicate, RetrievalFilter):
            raise RetrievalIndexError("RetrievalFilter required")

        max_examined = (
            self.limits.max_examined
            if self.limits is not None else 20000
        )
        max_results = (
            self.limits.max_results
            if self.limits is not None else 200
        )

        matched = []
        examined = 0
        truncated = []

        for identity, unit in self._entries:
            if examined >= max_examined:
                truncated.append("examined_limit")
                break

            examined += 1

            reason = _matches(identity, unit, predicate)

            if reason is None:
                continue

            matched.append(
                RetrievedContextUnit(
                    kind=identity["kind"],
                    name=identity["name"],
                    schema=identity["schema"],
                    subobject=identity["subobject"],
                    generation=identity["generation"],
                    quoted=identity["quoted"],
                    match=MatchKind.FOUND,
                    reason=reason,
                    evidence=tuple(getattr(unit, "evidence", ()) or ()),
                    requirement_ids=tuple(
                        getattr(unit, "requirement_ids", ()) or ()
                    ),
                )
            )

        total_matched = len(matched)

        # Ambiguity is a property of the match set, not of one unit: several
        # distinct identities answering the same query are ambiguous.
        ambiguous = len({
            item.identity_key() for item in matched
        }) > 1

        if cursor is not None:
            if cursor.scope != self.snapshot():
                raise RetrievalIndexError("Cursor snapshot mismatch")

            start = cursor.offset
            limit = min(cursor.limit, max_results)
            page = matched[start:start + limit]
        else:
            limit = max_results

            if total_matched > limit:
                truncated.append("results_limit")

            page = matched[:limit]

        if ambiguous:
            page = tuple(
                RetrievedContextUnit(
                    kind=item.kind, name=item.name, schema=item.schema,
                    subobject=item.subobject, generation=item.generation,
                    quoted=item.quoted, match=MatchKind.AMBIGUOUS,
                    reason="multiple_identities_match",
                    evidence=item.evidence,
                    requirement_ids=item.requirement_ids,
                )
                for item in page
            )

        return page, (examined, total_matched, tuple(truncated))


__all__ = [
    "RetrievalIndex",
    "RetrievalIndexError",
    "unit_identity",
]
