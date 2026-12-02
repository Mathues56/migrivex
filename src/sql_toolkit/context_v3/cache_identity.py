"""Cache identity and fingerprints for Core 07.

An entry's identity is the canonical digest of everything that changes what
the payload means: the migration history, its order, the candidate migration,
the engine and schema versions, the task, and — for a count — the counting
method. A filename or a timestamp is never enough, and a list whose order
matters is never sorted before hashing.

The fingerprint is a content address, not a signature: a digest proves the
bytes match what was recorded, not who wrote them. A party that can rewrite
both the payload and its digest defeats it, which is why a payload is still
validated structurally on load (see ``cache_store``).
"""

import hashlib
import json

from .cache_model import CacheFingerprint, CacheKey, CacheLayer
from .limits import TaskV3Error

#: Bump when the fingerprint algorithm itself changes, so old keys miss.
FINGERPRINT_VERSION = 1

#: Deepest structure accepted before hashing, guarding against a hostile
#: caller handing us a cyclic or absurdly nested payload.
MAX_DEPTH = 32

#: Hard ceiling on the canonical bytes hashed, independent of entry limits.
MAX_BYTES = 64 * 1024 * 1024


def _depth(value, level=0):
    """Maximum nesting depth of a JSON-compatible value."""

    if level > MAX_DEPTH:
        raise TaskV3Error("Fingerprint payload too deep")

    if isinstance(value, dict):
        return max(
            (_depth(item, level + 1) for item in value.values()),
            default=level,
        )

    if isinstance(value, (list, tuple)):
        return max(
            (_depth(item, level + 1) for item in value),
            default=level,
        )

    return level


def canonical_bytes(payload):
    """UTF-8 canonical form of a payload, order preserved for lists.

    ``sort_keys`` orders mapping keys only. Lists keep their declared order,
    so a migration history is hashed in the order it was given — never
    reordered to produce a smaller or "nicer" key.
    """

    if not isinstance(payload, (dict, list, tuple)):
        raise TaskV3Error("Fingerprint payload must be a mapping or list")

    _depth(payload)

    try:
        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise TaskV3Error(f"Unfingerprintable payload: {error}") from None

    if len(encoded) > MAX_BYTES:
        raise TaskV3Error("Fingerprint payload exceeds byte ceiling")

    return encoded


def fingerprint(payload, *, kind="payload"):
    """Canonical sha256 fingerprint of ``payload`` with its measured size."""

    encoded = canonical_bytes(payload)

    return CacheFingerprint(
        digest=hashlib.sha256(encoded).hexdigest(),
        size=len(encoded),
        kind=kind,
    )


def content_digest(content):
    """Digest of raw bytes or text, without interpreting them."""

    if isinstance(content, str):
        raw = content.encode("utf-8")
    elif isinstance(content, (bytes, bytearray)):
        raw = bytes(content)
    else:
        raise TaskV3Error("Content must be text or bytes")

    return hashlib.sha256(raw).hexdigest()


def migration_fingerprint(migrations):
    """Fingerprint of an ordered ``(filename, source)`` history.

    Both the names and the content enter the digest, and the order is kept:
    two histories with the same files in a different order are different
    histories and must not share a key.
    """

    try:
        entries = list(migrations)
    except TypeError:
        raise TaskV3Error("Migrations must be iterable") from None

    canonical = []

    for item in entries:
        if not isinstance(item, tuple) or len(item) != 2:
            raise TaskV3Error("Migrations must be (filename, source)")

        filename, source = item

        if not isinstance(filename, str) or not isinstance(source, str):
            raise TaskV3Error("Migrations must be (filename, source)")

        canonical.append([filename, content_digest(source)])

    return fingerprint(canonical, kind="migration_history")


def project_digest(project_identity):
    """Stable per-project digest; never a raw filesystem path in a key."""

    if not isinstance(project_identity, str) or not project_identity:
        raise TaskV3Error("Project identity required")

    return content_digest(project_identity)


def make_key(layer, project, payload):
    """Build a :class:`CacheKey` for ``payload`` within one project."""

    if not isinstance(layer, CacheLayer):
        raise TaskV3Error("CacheLayer required")

    return CacheKey(
        layer=layer,
        project=project_digest(project),
        digest=fingerprint(
            {
                "fingerprint_version": FINGERPRINT_VERSION,
                "layer": str(layer),
                "payload": payload,
            },
        ).digest,
    )


#: Identity fields that define what a cache entry means. A change to any of
#: them is a different entry, never a hit on the old one.
def identity_payload(
    *,
    migrations,
    engine_version,
    schema_version,
    task=None,
    candidate=None,
    configuration=None,
    counting=None,
):
    """Assemble the canonical identity payload the engine hashes.

    Callers pass what they actually know. An unknown component is omitted
    (``None``), never filled with a default that would make two different
    analyses collide.
    """

    migration_digest = migration_fingerprint(migrations)

    payload = {
        "engine_version": engine_version,
        "schema_version": schema_version,
        "migrations": migration_digest.digest,
    }

    if task is not None:
        payload["task"] = task

    if candidate is not None:
        payload["candidate"] = candidate

    if configuration is not None:
        payload["configuration"] = configuration

    if counting is not None:
        payload["counting"] = counting

    return payload


__all__ = [
    "FINGERPRINT_VERSION",
    "canonical_bytes",
    "content_digest",
    "fingerprint",
    "identity_payload",
    "make_key",
    "migration_fingerprint",
    "project_digest",
]
