"""GitHub Action support for Migrivex (Developer Experience, Phase 04).

Static, offline CI over migration files between two Git revisions:

- :mod:`change_detection` resolves two revisions and lists the migration
  files added, modified, removed or renamed between them using a controlled
  Git invocation (explicit argument list, ``shell=False``, no config-derived
  commands);
- :mod:`migration_selection` selects and orders the candidate migrations
  inside the authorized directories, with traversal and symlink protection;
- :mod:`analysis_adapter` runs the existing engines over the changed files
  and maps their findings to a CI model;
- :mod:`policy` turns findings and coverage into a stable outcome;
- :mod:`annotations`, :mod:`summary` and :mod:`sarif` render the result for
  GitHub Actions.

Nothing here executes SQL, contacts a database, reads credentials or sends
telemetry. The analyzed repository is treated as untrusted data: its files
are read, never executed, and its Git objects are only ever inspected.
"""

from .model import (
    ChangedMigration,
    ChangeKind,
    ChangeSet,
    CiError,
    CiOutcome,
    CiResult,
    Finding,
    FindingLocation,
    PolicyMode,
    Severity,
)

__all__ = [
    "ChangeKind",
    "ChangeSet",
    "ChangedMigration",
    "CiError",
    "CiOutcome",
    "CiResult",
    "Finding",
    "FindingLocation",
    "PolicyMode",
    "Severity",
]
