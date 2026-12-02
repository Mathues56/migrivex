"""Evidence registry and provenance tracking (Core 06).

The registry holds one :class:`EvidenceRecord` per (object identity, evidence
site, engine). It deduplicates only provably identical references: same file,
line, column and engine. Two engines that point at the same site stay two
records, because they are two independent observations.

Provenance is taken from the engines verbatim. A missing line or column is
never filled; a synthetic file name is never substituted for a real one.
"""

from .evidence_model import (
    EvidenceIdentity,
    EvidenceKnowledge,
    EvidenceRecord,
    EvidenceSource,
)


class EvidenceRegistryError(ValueError):
    """Invalid registry input."""


def identity_from(evidence):
    """Map any engine evidence record to an :class:`EvidenceIdentity`.

    Returns ``None`` when the record has no usable position. Filling a
    missing line or column would fabricate provenance.
    """

    file = getattr(evidence, "file", None)
    line = getattr(evidence, "line", None)
    column = getattr(evidence, "column", None)

    if not isinstance(file, str) or not file:
        return None

    if type(line) is not int or line < 1:
        return None

    if type(column) is not int or column < 1:
        return None

    statement = getattr(evidence, "statement_kind", None) or getattr(
        evidence, "statement_type", None,
    )

    offset = getattr(evidence, "offset", None)

    if offset is not None and (
        type(offset) is not int or offset < 0
    ):
        offset = None

    return EvidenceIdentity(
        file=file,
        line=line,
        column=column,
        statement_kind=(
            statement if isinstance(statement, str) and statement else None
        ),
        offset=offset,
        engine=getattr(evidence, "engine", None) or "historical",
    )


def record_from_unit(unit, *, engine="ast"):
    """Evidence records for one Core 04 compression unit."""

    records = []
    identities = []

    for item in unit.evidence:
        identity = identity_from(item)

        if identity is None:
            continue

        identities.append(identity)

    if not identities:
        return records

    knowledge = (
        EvidenceKnowledge.DIRECT_STATIC
        if unit.knowledge == "declared"
        else EvidenceKnowledge.DERIVED
        if unit.knowledge == "referenced"
        else EvidenceKnowledge.UNKNOWN
    )

    records.append(EvidenceRecord(
        identity_key=unit.identity.key(),
        evidence=tuple(identities),
        source=EvidenceSource(engine=engine, historical=True),
        knowledge=knowledge,
        limitations=tuple(unit.limitations),
    ))

    return records


class EvidenceRegistry:
    """A bounded, deduplicated set of evidence records."""

    def __init__(self, limits=None):
        from .evidence_model import EvidenceLimits

        self.limits = EvidenceLimits() if limits is None else limits

        if not isinstance(self.limits, EvidenceLimits):
            raise TypeError("EvidenceLimits required")

        self._records = {}
        self.truncations = []
        self.work = 0

    # -- public API -----------------------------------------------------

    def add(self, record):
        if not isinstance(record, EvidenceRecord):
            raise EvidenceRegistryError("EvidenceRecord required")

        if len(self._records) >= self.limits.max_records:
            self._truncate("records_limit")
            return False

        key = record.key()

        if key in self._records:
            return False

        self._records[key] = record
        self.work += 1

        return True

    def extend(self, records):
        added = 0

        for record in records:
            if self.add(record):
                added += 1

        return added

    def records(self):
        return tuple(self._records[key] for key in sorted(self._records))

    def for_identity(self, identity_key):
        return tuple(
            record for record in self.records()
            if record.identity_key == identity_key
        )

    def identities(self):
        return frozenset(
            record.identity_key for record in self._records.values()
        )

    def evidence_count(self):
        return sum(
            len(record.evidence) for record in self._records.values()
        )

    def preserved_for(self, identity_keys):
        """Evidence records whose identity is in ``identity_keys``."""

        keys = frozenset(identity_keys)

        return tuple(
            record for record in self.records()
            if record.identity_key in keys
        )

    def _truncate(self, reason):
        if reason not in self.truncations:
            self.truncations.append(reason)


def deduplicate(records):
    """Collapse provably identical records, preserving distinct engines."""

    seen = {}
    result = []

    for record in records:
        key = record.key()

        if key in seen:
            continue

        seen[key] = True
        result.append(record)

    return tuple(result)


__all__ = [
    "EvidenceRegistry",
    "EvidenceRegistryError",
    "deduplicate",
    "identity_from",
    "record_from_unit",
]
