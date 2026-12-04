"""Read-only cache diagnostics (Phase 01).

Describes the on-disk cache without rebuilding, deleting or mutating it. The
location comes from :mod:`sql_toolkit.paths`, so ``MIGRIVEX_DATA_DIR`` is
honoured and no private path is invented. Records are treated as untrusted
files: sizes and schema versions are read defensively, and a corrupt record
becomes an integrity note rather than a crash.
"""

import json
from pathlib import Path

from .model import CacheSummary

#: Matches the cache layer's own schema version.
EXPECTED_SCHEMA = 1

#: Cap on records inspected during a summary.
MAX_RECORDS = 20000

#: Max bytes read from a single record header.
_MAX_HEADER_BYTES = 64 * 1024


def _cache_root():
    from sql_toolkit.paths import cache_directory

    return cache_directory()


def _read_schema(path):
    try:
        size = path.stat().st_size
    except OSError:
        return None

    if size == 0 or size > _MAX_HEADER_BYTES * 16:
        return None

    try:
        with path.open("rb") as handle:
            raw = handle.read(_MAX_HEADER_BYTES)
    except OSError:
        return None

    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None

    if not isinstance(data, dict):
        return None

    schema = data.get("schema_version")

    if type(schema) is not int:
        payload = data.get("payload")

        if isinstance(payload, dict):
            schema = payload.get("schema_version")

    return schema if type(schema) is int else None


def summarize_cache(root=None, expected_schema=EXPECTED_SCHEMA):
    """Return a :class:`CacheSummary` for the cache directory."""

    location = Path(root) if root is not None else _cache_root()

    if not location.exists():
        return CacheSummary(
            available=False,
            reasons=("cache directory does not exist",),
        )

    if not location.is_dir():
        return CacheSummary(
            available=False,
            reasons=("cache path is not a directory",),
        )

    records = []
    total_bytes = 0
    corrupt = 0

    try:
        iterated = sorted(location.rglob("*.json"), key=str)
    except OSError:
        return CacheSummary(
            available=True,
            location=str(location),
            integrity="unreadable",
            reasons=("cache directory could not be listed",),
        )

    for path in iterated[:MAX_RECORDS]:
        if not path.is_file() or path.is_symlink():
            continue

        records.append(path)

        try:
            total_bytes += path.stat().st_size
        except OSError:
            corrupt += 1

    schemas = set()

    for path in records:
        schema = _read_schema(path)

        if schema is None:
            corrupt += 1
        else:
            schemas.add(schema)

    compatible = all(
        schema == expected_schema for schema in schemas
    ) if schemas else True

    integrity = "ok" if corrupt == 0 else "degraded"

    reasons = []

    if corrupt:
        reasons.append(f"{corrupt} record(s) could not be read")

    if not compatible:
        reasons.append(
            "records exist for a different schema version"
        )

    return CacheSummary(
        available=True,
        location=str(location),
        record_count=len(records),
        total_bytes=total_bytes,
        schema_versions=tuple(sorted(schemas)),
        compatible=compatible,
        integrity=integrity,
        reasons=tuple(reasons),
    )


__all__ = [
    "EXPECTED_SCHEMA",
    "MAX_RECORDS",
    "summarize_cache",
]
