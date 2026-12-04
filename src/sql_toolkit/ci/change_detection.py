"""Change detection between two Git revisions (Phase 04).

Given a base and a head revision, identify the migration files added,
modified, removed or renamed between them inside the authorized migration
directories. Everything here is read-only: files are read as data and never
executed.

Design notes:

- Only files under the (single) discovered migration directory are
  considered; anything else is ignored, not analyzed.
- A change to a *historical* migration is reported as its own kind
  (``modified``/``removed``) and is never silently treated as a new candidate
  migration. The caller decides how to present that.
- If the history cannot be fully walked (a shallow clone missing the base
  commit, or an unresolvable revision), the change set is marked incomplete
  with a reason, rather than implying a full comparison.
"""

from ..project import DEFAULT_DIRECTORIES
from . import git
from .model import (
    ChangedMigration,
    ChangeKind,
    ChangeSet,
    CiError,
)

#: Bound on how many SQL files a change set will carry.
MAX_CHANGES = 2000

#: Bound on a single migration file's size, mirroring the project resolver.
MAX_FILE_BYTES = 5 * 1024 * 1024


def _normalize_relative(path):
    """Return a ``/``-separated relative path, or raise on anything unsafe."""

    if not isinstance(path, str) or not path:
        raise CiError("Change path required")

    if "\0" in path:
        raise CiError("Change path contains a NUL byte")

    normalized = path.replace("\\", "/")

    if normalized.startswith("/"):
        raise CiError("Change path must be repository-relative")

    parts = normalized.split("/")

    if any(part == ".." for part in parts):
        raise CiError("Change path escapes the repository")

    return normalized


def _discover_directory(root):
    """Return the project's single migration directory, or ``None``.

    This mirrors :func:`sql_toolkit.preflight_v2.mcp_adapter.discover_directory`
    but returns ``None`` instead of raising when there is no unique directory,
    so the caller can report the limitation.
    """

    from pathlib import Path

    root = Path(root).resolve(strict=True)

    candidates = []

    for relative in DEFAULT_DIRECTORIES:
        path = root / relative

        if not path.exists():
            continue

        if path.is_symlink():
            raise CiError("Migration directory is a symlink")

        if not path.is_dir():
            continue

        resolved = path.resolve(strict=True)

        if not resolved.is_relative_to(root):
            raise CiError("Migration directory outside project")

        if resolved not in candidates:
            candidates.append(resolved)

    if len(candidates) != 1:
        return None

    return candidates[0]


def _is_migration_path(relative, directory_relative):
    """True when ``relative`` is a direct ``.sql`` child of the directory."""

    prefix = directory_relative.rstrip("/") + "/"

    if not relative.startswith(prefix):
        return False

    remainder = relative[len(prefix):]

    if not remainder or "/" in remainder:
        return False

    return remainder.lower().endswith(".sql")


def _classify(status, old_path, new_path, directory_relative):
    """Map a Git status to a :class:`ChangeKind`, or ``None`` to ignore.

    Git's ``--name-status`` reports one path for A/M/D/T and two for R/C. For
    ``D`` the single reported path is the *deleted* path (it lives under
    ``new_path`` in the parsed tuple), so the check must look at whichever
    path is actually present, not assume the old/new slot by status letter.
    """

    new_is = _is_migration_path(new_path, directory_relative)
    old_is = (
        old_path is not None
        and _is_migration_path(old_path, directory_relative)
    )

    code = status[0]

    if code == "A":
        return ChangeKind.ADDED if new_is else None

    if code == "D":
        # For a deletion the single path (``new_path`` slot) is the removed
        # file; there is no separate old path.
        return ChangeKind.REMOVED if new_is else None

    if code == "M":
        return ChangeKind.MODIFIED if new_is else None

    if code in ("R", "C"):
        if code == "R" and old_is and new_is:
            return ChangeKind.RENAMED
        if new_is:
            return ChangeKind.ADDED
        if old_is:
            return ChangeKind.REMOVED
        return None

    # Type changes and unmerged entries are not migration edits we can
    # analyze; ignore them rather than guess.
    return None


def _bounded_text(text):
    if text is None:
        return None

    encoded = text.encode("utf-8", "surrogateescape")

    if len(encoded) > MAX_FILE_BYTES:
        raise CiError("Migration file exceeds the size limit")

    return text


def detect_changes(root, base, head):
    """Return a :class:`ChangeSet` for ``base..head`` under ``root``.

    ``base`` and ``head`` are revision names; they are validated before use.
    On a revision or Git failure this raises :class:`CiError` with a stable
    reason the caller maps to a ``setup-error`` outcome.
    """

    from pathlib import Path

    git.validate_revision(base, "base")
    git.validate_revision(head, "head")

    project_root = Path(root).resolve(strict=True)

    directory = _discover_directory(project_root)

    if directory is None:
        raise CiError("No unique migration directory")

    directory_relative = directory.relative_to(project_root).as_posix()

    base_commit = git.resolve_commit(project_root, base)
    head_commit = git.resolve_commit(project_root, head)

    shallow = git.is_shallow(project_root)

    entries = git.diff_name_status(project_root, base_commit, head_commit)

    changes = []

    for status, new_path, old_path in entries:
        relative_new = _normalize_relative(new_path)
        relative_old = (
            None if old_path is None else _normalize_relative(old_path)
        )

        kind = _classify(
            status, relative_old, relative_new, directory_relative,
        )

        if kind is None:
            continue

        if len(changes) >= MAX_CHANGES:
            raise CiError("Change set exceeds the file limit")

        content = None
        base_content = None

        if kind in (ChangeKind.ADDED, ChangeKind.MODIFIED):
            content = _bounded_text(
                git.cat_blob(project_root, head_commit, relative_new)
            )

        if kind in (ChangeKind.MODIFIED, ChangeKind.REMOVED):
            source_path = relative_old or relative_new
            base_content = _bounded_text(
                git.cat_blob(project_root, base_commit, source_path)
            )

        if kind == ChangeKind.RENAMED:
            content = _bounded_text(
                git.cat_blob(project_root, head_commit, relative_new)
            )
            base_content = _bounded_text(
                git.cat_blob(project_root, base_commit, relative_old)
            )

        changes.append(ChangedMigration(
            path=relative_new,
            kind=kind,
            content=content,
            base_content=base_content,
            old_path=relative_old if kind == ChangeKind.RENAMED else None,
        ))

    reasons = []

    if shallow and not _base_reachable(
        project_root, base_commit, head_commit,
    ):
        reasons.append("shallow_history")

    return ChangeSet(
        base=base_commit,
        head=head_commit,
        migration_directory=directory_relative,
        changes=tuple(changes),
        complete=not reasons,
        reasons=tuple(reasons),
        shallow=shallow,
    )


def _base_reachable(root, base_commit, head_commit):
    """True when ``base_commit`` is an ancestor of ``head_commit``.

    A shallow clone often lacks that history; when it does we cannot claim the
    comparison covered every intermediate change.
    """

    if base_commit == head_commit:
        return True

    try:
        git.run_git(
            root, ["merge-base", "--is-ancestor", base_commit, head_commit],
        )
    except CiError:
        return False

    return True


__all__ = ["MAX_CHANGES", "MAX_FILE_BYTES", "detect_changes"]
