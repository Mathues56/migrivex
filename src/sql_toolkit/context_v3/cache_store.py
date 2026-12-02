"""Cache storage for Core 07.

Reuses the discipline of :mod:`sql_toolkit.incremental_cache` rather than
inventing another format: one JSON file per key, written through a temp file
and ``os.replace``, read defensively. What is added here is a strict, typed
validation pass — a persisted record is untrusted until every field has been
checked — and a byte budget shared with the eviction policy.

No ``pickle``, no ``eval``, no import of retrieved content. The store never
opens a path it did not build itself from a digest, so a crafted payload
cannot redirect a read.
"""

import contextlib
import json
import os
import tempfile
import time
from pathlib import Path

from .cache_model import (
    CacheDependency,
    CacheEntry,
    CacheKey,
    CacheLimits,
    CacheNamespace,
    CacheStatus,
)

#: The payload schema this module writes and accepts.
SCHEMA_VERSION = 1

#: Ceiling on a single record file, independent of limits, for the JSON parse.
_MAX_PARSE_BYTES = 8 * 1024 * 1024


class CacheStoreError(ValueError):
    """Invalid cache store input."""


class CacheStore:
    """A directory of JSON records, validated on every read.

    A missing or malformed record is a miss, never an exception that aborts
    the caller. Permission and I/O failures are reported as ``UNAVAILABLE``
    so the caller can rebuild instead of crashing.
    """

    def __init__(self, root, limits=None):
        if not isinstance(root, (str, os.PathLike)):
            raise CacheStoreError("Cache root required")

        self.root = Path(root)
        self.limits = limits if limits is not None else CacheLimits()

        if not isinstance(self.limits, CacheLimits):
            raise CacheStoreError("CacheLimits required")

        self._bytes_written = 0

    # -- path construction ----------------------------------------------

    def path_for(self, key):
        """Absolute record path for ``key``, built only from digests.

        ``namespace.parts`` is derived from a hex project and an enumerated
        layer, so no user string ever reaches the path and traversal is not
        possible.
        """

        if not isinstance(key, CacheKey):
            raise CacheStoreError("CacheKey required")

        namespace = CacheNamespace(project=key.project, layer=key.layer)

        return self.root.joinpath(*namespace.parts(), f"{key.digest}.json")

    # -- read -----------------------------------------------------------

    def read(self, key):
        """Return ``(status, payload, dependencies)`` for ``key``.

        ``HIT`` only when the record's key, schema and payload all validate.
        ``MISS``             — no file.
        ``CORRUPTED``        — file exists but is not a valid record.
        ``INCOMPATIBLE``     — a valid record with a newer schema.
        ``UNAVAILABLE``      — I/O or permission failure.
        """

        path = self.path_for(key)

        try:
            if not path.is_file():
                return CacheStatus.MISS, None, ()
        except OSError:
            return CacheStatus.UNAVAILABLE, None, ()

        try:
            size = path.stat().st_size
        except OSError:
            return CacheStatus.UNAVAILABLE, None, ()

        if size > min(self.limits.max_entry_bytes, _MAX_PARSE_BYTES):
            return CacheStatus.CORRUPTED, None, ()

        try:
            with path.open(encoding="utf-8") as handle:
                record = json.load(handle)
        except (OSError, ValueError, UnicodeDecodeError):
            return CacheStatus.CORRUPTED, None, ()

        return self._validate(key, record)

    def _validate(self, key, record):
        if not isinstance(record, dict):
            return CacheStatus.CORRUPTED, None, ()

        schema = record.get("schema_version")

        if type(schema) is not int:
            return CacheStatus.CORRUPTED, None, ()

        if schema > SCHEMA_VERSION:
            return CacheStatus.INCOMPATIBLE, None, ()

        if schema != SCHEMA_VERSION:
            return CacheStatus.CORRUPTED, None, ()

        stored = record.get("key")

        if not isinstance(stored, dict):
            return CacheStatus.CORRUPTED, None, ()

        if stored.get("digest") != key.digest:
            # A record whose own key disagrees with its location is not the
            # record we asked for.
            return CacheStatus.MISS, None, ()

        if stored.get("layer") != str(key.layer):
            return CacheStatus.CORRUPTED, None, ()

        if stored.get("project") != key.project:
            return CacheStatus.CORRUPTED, None, ()

        payload = record.get("payload")

        if not isinstance(payload, dict):
            return CacheStatus.CORRUPTED, None, ()

        dependencies = record.get("dependencies", [])

        if not isinstance(dependencies, list):
            return CacheStatus.CORRUPTED, None, ()

        verified = []

        for item in dependencies:
            if not isinstance(item, dict):
                return CacheStatus.CORRUPTED, None, ()

            name = item.get("name")
            digest = item.get("digest")

            if not isinstance(name, str) or not isinstance(digest, str):
                return CacheStatus.CORRUPTED, None, ()

            verified.append(
                CacheDependency(name=name, digest=digest)
            )

        return CacheStatus.HIT, payload, tuple(verified)

    # -- write ----------------------------------------------------------

    def write(self, entry):
        """Atomically persist ``entry``; return ``(status, bytes)``.

        ``HIT`` here is the store's success marker for a completed write; the
        engine records the event with ``operation="write"`` so it is never
        counted as a lookup hit. A payload over the per-entry limit is refused
        (``BYPASSED``), not written truncated. A partial write leaves the
        previous record intact because the final name is only created by
        ``os.replace``.
        """

        if not isinstance(entry, CacheEntry):
            raise CacheStoreError("CacheEntry required")

        if entry.schema_version != SCHEMA_VERSION:
            raise CacheStoreError("Entry schema version mismatch")

        try:
            encoded = json.dumps(
                {
                    "schema_version": SCHEMA_VERSION,
                    "key": entry.key.as_report(),
                    "dependencies": [
                        item.as_report() for item in entry.dependencies
                    ],
                    "payload": entry.payload,
                },
                ensure_ascii=True,
                separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError):
            return CacheStatus.BYPASSED, 0

        if len(encoded) > self.limits.max_entry_bytes:
            return CacheStatus.BYPASSED, 0

        path = self.path_for(entry.key)
        temporary = None

        try:
            path.parent.mkdir(parents=True, exist_ok=True)

            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=path.parent,
                delete=False,
            ) as handle:
                temporary = Path(handle.name)
                handle.write(encoded)

            os.replace(temporary, path)
            temporary = None

        except PermissionError:
            return CacheStatus.UNAVAILABLE, 0

        except OSError:
            return CacheStatus.UNAVAILABLE, 0

        finally:
            if temporary is not None:
                with contextlib.suppress(OSError):
                    temporary.unlink()

        self._bytes_written += len(encoded)

        return CacheStatus.HIT, len(encoded)

    # -- maintenance ----------------------------------------------------

    def records(self):
        """Every record path under the root, deterministically sorted."""

        if not self.root.is_dir():
            return ()

        return tuple(sorted(
            (path for path in self.root.rglob("*.json") if path.is_file()),
            key=str,
        ))

    def total_bytes(self):
        total = 0

        for path in self.records():
            try:
                total += path.stat().st_size
            except OSError:
                continue

        return total

    def enforce_budget(self):
        """Evict oldest records until under ``max_total_bytes``.

        Eviction is by modification time with a path tie-break, so the same
        set of files always evicts in the same order. A scan that would exceed
        ``max_evictions`` stops and reports the remaining overflow rather than
        looping without bound.
        """

        records = self.records()

        sized = []

        for path in records:
            try:
                info = path.stat()
            except OSError:
                continue

            sized.append((info.st_mtime_ns, str(path), path, info.st_size))

        sized.sort()

        total = sum(item[3] for item in sized)
        evicted = []
        overflow = False

        for _mtime, _name, path, size in sized:
            if total <= self.limits.max_total_bytes:
                break

            if len(evicted) >= self.limits.max_evictions:
                overflow = True
                break

            try:
                path.unlink()
            except OSError:
                continue

            total -= size
            evicted.append(path)

        return tuple(evicted), total, overflow


def now_ms():
    return time.perf_counter() * 1000.0


__all__ = [
    "SCHEMA_VERSION",
    "CacheStore",
    "CacheStoreError",
    "now_ms",
]
