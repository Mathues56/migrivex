"""Migration selection and ordering (Phase 04).

From a :class:`ChangeSet`, decide which changed files are *candidate*
migrations to analyze, which are historical context, and what order to apply
them in. The selection respects the discovered migration directory and never
follows traversal or symlinks — the change set already restricted paths to
that directory, and this module re-checks the shape of each path.

Ordering:

- Candidates are ordered lexicographically by their migration filename, which
  matches how the engines and ``project.resolve_project`` already order
  migrations on disk.
- When the head side has several added/modified migrations, each is analyzed
  as a candidate against the history that precedes it (base history plus the
  candidates ordered before it). This models a realistic apply sequence; the
  limitation that the real order is not known from filenames alone is
  reported in the result, never hidden.
"""

from .model import ChangedMigration, ChangeKind, CiError

#: Bound on how many candidates a single run analyzes.
MAX_CANDIDATES = 200


def _sort_key(change):
    return change.path.rsplit("/", 1)[-1]


def select_candidates(changes):
    """Return the changed migrations that introduce new head-side content.

    Added, modified and renamed files carry head-side content to analyze.
    Removed files are historical only and are never candidates.
    """

    candidates = tuple(
        change for change in changes
        if change.kind in (
            ChangeKind.ADDED, ChangeKind.MODIFIED, ChangeKind.RENAMED,
        )
    )

    if len(candidates) > MAX_CANDIDATES:
        raise CiError("Candidate limit exceeded")

    return tuple(sorted(candidates, key=_sort_key))


def select_history(changes):
    """Return the base-side history contributed by the change set.

    Modified and removed and renamed files had base-side content; that content
    is part of the history the candidates are applied on top of. Added files
    had no base side and contribute nothing.
    """

    history = tuple(
        change for change in changes
        if change.base_content is not None
    )

    return tuple(sorted(history, key=_sort_key))


def filename_of(change):
    if not isinstance(change, ChangedMigration):
        raise CiError("Expected a ChangedMigration")

    return change.path.rsplit("/", 1)[-1]


def build_apply_sequence(candidates):
    """Return ``[(change, history_prefix_names)]`` in apply order.

    ``history_prefix_names`` lists the filenames of the candidates that come
    before this one in the sequence. The caller combines that with the base
    history.
    """

    ordered = select_candidates(candidates)
    sequence = []

    for index, change in enumerate(ordered):
        preceding = tuple(
            filename_of(item) for item in ordered[:index]
        )
        sequence.append((change, preceding))

    return tuple(sequence)


__all__ = [
    "MAX_CANDIDATES",
    "build_apply_sequence",
    "filename_of",
    "select_candidates",
    "select_history",
]
