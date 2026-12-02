"""Bounded file reading for trusted local projects."""

import os
import stat
from dataclasses import dataclass
from pathlib import Path


class FileSafetyError(ValueError):
    """A stable and bounded read could not be established."""


@dataclass(frozen=True, slots=True)
class FileSnapshot:
    data: bytes
    bytes_read: int


def is_redirected(metadata):
    attributes = getattr(
        metadata,
        "st_file_attributes",
        0,
    )

    reparse_flag = getattr(
        stat,
        "FILE_ATTRIBUTE_REPARSE_POINT",
        1024,
    )

    return (
        stat.S_ISLNK(metadata.st_mode)
        or bool(attributes & reparse_flag)
    )


def fingerprint(metadata):
    """Compare platform-appropriate file metadata."""

    identity = (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_size,
        metadata.st_mtime_ns,
    )

    if os.name == "nt":
        return identity

    return (*identity, metadata.st_ctime_ns)


def validate_directory_chain(directory):
    directory = Path(directory).absolute()

    for part in (*reversed(directory.parents), directory):
        metadata = part.lstat()

        if is_redirected(metadata):
            raise FileSafetyError(
                "migration_directory_redirected"
            )

        if not stat.S_ISDIR(metadata.st_mode):
            raise FileSafetyError(
                "migration_directory_invalid"
            )

    return directory


def read_bounded(path, root, max_bytes):
    """Retry transient metadata inconsistencies before reading."""

    for attempt in range(3):
        try:
            return _read_bounded_once(
                path, root, max_bytes
            )
        except FileSafetyError as error:
            if (
                os.name != "nt"
                or str(error) != "migration_changed_before_read"
                or attempt == 2
            ):
                raise

    raise FileSafetyError("migration_consistency_unresolved")


def _read_bounded_once(path, root, max_bytes):
    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError("Invalid byte budget")

    root = validate_directory_chain(root)
    path = Path(path).absolute()

    if path.parent != root:
        raise FileSafetyError(
            "migration_path_outside_directory"
        )

    before = path.lstat()

    if is_redirected(before):
        raise FileSafetyError(
            "migration_symlink_rejected"
        )

    if not stat.S_ISREG(before.st_mode):
        raise FileSafetyError(
            "migration_not_regular"
        )

    if before.st_size > max_bytes:
        raise FileSafetyError(
            "migration_byte_limit"
        )

    flags = os.O_RDONLY

    flags |= getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)

    descriptor = os.open(path, flags)

    try:
        opened = os.fstat(descriptor)

        if not stat.S_ISREG(opened.st_mode):
            raise FileSafetyError(
                "migration_not_regular"
            )

        if fingerprint(before) != fingerprint(opened):
            raise FileSafetyError(
                "migration_changed_before_read"
            )

        if opened.st_size > max_bytes:
            raise FileSafetyError(
                "migration_byte_limit"
            )

        chunks = []
        remaining = opened.st_size

        while remaining:
            chunk = os.read(
                descriptor,
                min(remaining, 65536),
            )

            if not chunk:
                raise FileSafetyError(
                    "migration_changed_during_read"
                )

            chunks.append(chunk)
            remaining -= len(chunk)

        after = os.fstat(descriptor)

        if fingerprint(opened) != fingerprint(after):
            raise FileSafetyError(
                "migration_changed_during_read"
            )

        final = path.lstat()

        if (
            is_redirected(final)
            or fingerprint(after) != fingerprint(final)
        ):
            raise FileSafetyError(
                "migration_changed_after_read"
            )

        validate_directory_chain(root)

        data = b"".join(chunks)

        return FileSnapshot(
            data=data,
            bytes_read=len(data),
        )

    finally:
        os.close(descriptor)
