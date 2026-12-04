"""Materialize pinned dataset files for evaluation.

Datasets are **not vendored** into the repository. A manifest names a pinned
commit and directory; this module copies the ``.sql`` files out of a local
checkout into a temporary project layout the engines can read, and verifies the
content hash matches the manifest before anything is analyzed.

The checkout is supplied by the operator (``--checkout``); the framework never
clones at evaluation time and never reaches the network. That keeps a run
reproducible and offline once the datasets are materialized.
"""

import hashlib
import shutil
import tempfile
from pathlib import Path


def content_hash(pairs):
    """SHA-256 over sorted ``(name, text)`` pairs, as the manifest records it.

    The hash is order-independent: files are sorted by name, and each name and
    its bytes are length-delimited so concatenation cannot collide.
    """

    digest = hashlib.sha256()

    for name, text in sorted(pairs):
        name_bytes = name.encode("utf-8")
        data = text.encode("utf-8")
        digest.update(len(name_bytes).to_bytes(8, "big"))
        digest.update(name_bytes)
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)

    return digest.hexdigest()


def read_sql_files(directory):
    """Return sorted ``[(name, text)]`` for the ``.sql`` files in ``directory``.

    Symlinks and non-regular files are skipped. The text is UTF-8 with
    ``surrogateescape`` so arbitrary bytes never raise.
    """

    directory = Path(directory)
    pairs = []

    for path in sorted(directory.glob("*.sql")):
        if path.is_symlink() or not path.is_file():
            continue
        pairs.append((
            path.name,
            path.read_text(encoding="utf-8-sig", errors="surrogateescape"),
        ))

    return pairs


def hash_directory(directory):
    return content_hash(read_sql_files(directory))


def materialize(checkout_root, manifest, destination=None):
    """Copy a manifest's migration files into a project layout.

    Returns ``(project_dir, pairs, verified)`` where ``project_dir`` is a
    temporary directory containing ``<project_dir>/db/migrations/<files>``,
    ``pairs`` is the ``[(name, text)]`` actually copied, and ``verified`` says
    whether their hash matched ``manifest.sha256``.

    The caller must check ``verified`` before trusting a result: a hash
    mismatch means the checkout is not the pinned commit.
    """

    checkout_root = Path(checkout_root)
    collected = []

    for relative in manifest.directories:
        source = checkout_root / relative

        if not source.is_dir():
            raise FileNotFoundError(
                f"Dataset directory missing: {relative}"
            )

        collected.extend(read_sql_files(source))

    # De-duplicate by name, keeping deterministic order; the manifest hash was
    # computed over the same name-keyed set.
    by_name = {}
    for name, text in collected:
        by_name.setdefault(name, text)

    pairs = sorted(by_name.items())

    project_dir = Path(
        destination or tempfile.mkdtemp(prefix="migrivex-eval-")
    )
    migrations = project_dir / "db" / "migrations"
    migrations.mkdir(parents=True, exist_ok=True)

    for name, text in pairs:
        (migrations / name).write_text(text, encoding="utf-8", newline="\n")

    verified = content_hash(pairs) == manifest.sha256

    return project_dir, pairs, verified


def cleanup(project_dir):
    shutil.rmtree(project_dir, ignore_errors=True)


__all__ = [
    "cleanup",
    "content_hash",
    "hash_directory",
    "materialize",
    "read_sql_files",
]
