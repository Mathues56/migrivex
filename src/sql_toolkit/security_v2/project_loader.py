"""Bounded migration loading for trusted local CLI projects."""

import os
from dataclasses import dataclass
from pathlib import Path

from .file_safety import (
    FileSafetyError,
    read_bounded,
    validate_directory_chain,
)
from .limits import SecurityLimits
from .validation_model import MigrationSource

MAX_DIRECTORY_ENTRIES = 10000
MAX_SINGLE_FILE_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class MigrationLoadResult:
    migrations: tuple[MigrationSource, ...]
    complete: bool
    reasons: tuple[str, ...]
    bytes_read: int
    files_loaded: int


def load_migrations(directory, limits=None):
    """Read local SQL files without executing their contents."""

    if limits is None:
        limits = SecurityLimits()

    if not isinstance(limits, SecurityLimits):
        raise TypeError("SecurityLimits required")

    migrations = []
    total_bytes = 0

    def result(reason=None):
        return MigrationLoadResult(
            migrations=tuple(migrations),
            complete=reason is None,
            reasons=() if reason is None else (reason,),
            bytes_read=total_bytes,
            files_loaded=len(migrations),
        )

    try:
        root = Path(directory)

        if root.is_symlink():
            return result("migration_directory_symlink")

        root = validate_directory_chain(root)
        root = root.resolve(strict=True)

        if not root.is_dir():
            return result("migration_directory_invalid")

        names = []

        with os.scandir(root) as entries:
            for count, entry in enumerate(entries, 1):
                if count > MAX_DIRECTORY_ENTRIES:
                    return result("directory_entry_limit")

                if not entry.name.lower().endswith(".sql"):
                    continue

                if entry.is_symlink():
                    return result("migration_symlink_rejected")

                if not entry.is_file(follow_symlinks=False):
                    return result("migration_not_regular")

                if len(names) >= limits.max_files:
                    return result("migration_file_limit")

                names.append(entry.name)

        for name in sorted(names):
            path = root / name

            if path.is_symlink():
                return result("migration_symlink_rejected")

            if path.resolve(strict=True).parent != root:
                return result("migration_path_outside_directory")

            remaining = limits.max_bytes - total_bytes
            allowed = min(
                remaining,
                MAX_SINGLE_FILE_BYTES,
            )

            snapshot = read_bounded(
                path,
                root,
                allowed,
            )

            raw = snapshot.data
            total_bytes += snapshot.bytes_read

            try:
                # utf-8-sig strips a leading BOM if present. pglast rejects
                # a leading U+FEFF as a syntax error, so leaving it in would
                # turn every BOM-prefixed migration into a parse failure.
                source = raw.decode("utf-8-sig")
            except UnicodeError:
                return result("migration_encoding_invalid")

            try:
                migration = MigrationSource(name, source)
            except ValueError:
                return result("migration_filename_invalid")

            migrations.append(migration)

    except FileSafetyError as error:
        return result(str(error))

    except (OSError, RuntimeError, ValueError):
        return result("migration_read_failed")

    return result()
