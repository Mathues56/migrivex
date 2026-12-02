import argparse
import hashlib
import json
import os
import stat
import sys
import tomllib
from pathlib import Path

VERSION = "0.1.0"

DEFAULT_DIRECTORIES = (
    "supabase/migrations",
    "migrations",
    "db/migrations",
    "database/migrations",
    "sql/migrations"
)

MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_FILES = 10000
MAX_CONFIG_SIZE = 1024 * 1024


def read_limited(path, limit):
    """Read at most ``limit + 1`` bytes from a regular file.

    The extra byte is a probe: it lets callers detect a file that exceeded
    the limit without materializing an unbounded amount of data.

    The bytes are taken from the opened descriptor (``os.fstat``), not from
    a fresh ``Path.stat``/``Path.open`` pair, so a path replaced between the
    check and the open cannot swap in a larger or redirected file. On POSIX
    ``O_NOFOLLOW`` refuses a symlink at open time. This reduces, but does
    not eliminate, filesystem race conditions: a concurrent writer can still
    change the contents while the descriptor is open.
    """

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)

    descriptor = os.open(path, flags)

    try:
        opened = os.fstat(descriptor)

        if not stat.S_ISREG(opened.st_mode):
            raise ValueError("Not a regular file")

        data = os.read(descriptor, limit + 1)

    finally:
        os.close(descriptor)

    return data


def resolve_project(project, migrations=None):

    root = Path(project).expanduser().resolve(strict=True)

    if not root.is_dir():
        raise ValueError("Invalid project directory")

    candidates = []

    if migrations:

        directory = (root / migrations).resolve(strict=True)

        if not directory.is_relative_to(root):
            raise ValueError("Migration path outside project")

        candidates.append(directory)

    else:

        for name in DEFAULT_DIRECTORIES:

            directory = (root / name).resolve()

            if (
                directory.is_dir()
                and directory.is_relative_to(root)
            ):
                candidates.append(directory)

    candidates = list(dict.fromkeys(candidates))

    if not candidates:
        raise ValueError("No migration directory found")

    if len(candidates) > 1:
        raise ValueError(
            "Multiple migration directories. Use --migrations"
        )

    directory = candidates[0]

    if not directory.is_dir():
        raise ValueError("Invalid migration directory")

    config = root / "supabase" / "config.toml"

    project_type = "postgresql"

    if (
        config.is_file()
        and config.resolve().is_relative_to(root)
        and config.stat().st_size <= MAX_CONFIG_SIZE
    ):

        content = read_limited(config, MAX_CONFIG_SIZE)

        if len(content) > MAX_CONFIG_SIZE:
            raise ValueError("Config size limit exceeded")

        settings = tomllib.loads(
            content.decode("utf-8")
        )

        if isinstance(settings.get("project_id"), str):
            project_type = "supabase"

    files = []
    skipped = 0

    for file in sorted(directory.glob("*.sql")):

        if len(files) + skipped >= MAX_FILES:
            raise ValueError("File count limit exceeded")

        # Reject symlinks and non-regular entries before any size query:
        # ``stat`` follows links, ``lstat`` does not (R01).
        try:
            info = file.lstat()
        except OSError:
            skipped += 1
            continue

        if (
            stat.S_ISLNK(info.st_mode)
            or not stat.S_ISREG(info.st_mode)
            or not file.resolve().is_relative_to(directory)
            or info.st_size > MAX_FILE_SIZE
        ):
            skipped += 1
            continue

        files.append(file)

    return root, directory, files, project_type, skipped


def inspect_project(project, migrations=None):

    root, directory, files, kind, skipped = resolve_project(
        project, migrations
    )

    digest = hashlib.sha256()
    total_bytes = 0

    for file in files:

        try:
            info = file.lstat()

            if (
                stat.S_ISLNK(info.st_mode)
                or not stat.S_ISREG(info.st_mode)
                or not file.resolve().is_relative_to(directory)
            ):
                raise ValueError("Invalid migration file")

            content = read_limited(file, MAX_FILE_SIZE)

        except OSError:
            raise ValueError("Invalid migration file") from None

        if len(content) > MAX_FILE_SIZE:
            raise ValueError("File size limit exceeded")

        total_bytes += len(content)

        digest.update(file.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(content).digest())

    return {
        "tool": "sql-toolkit-project-resolver",
        "version": VERSION,
        "status": (
            "partial" if skipped else
            "ok" if files else "empty"
        ),
        "project_type": kind,
        "migration_directory": directory.relative_to(
            root
        ).as_posix(),
        "migration_files": len(files),
        "skipped_files": skipped,
        "source_bytes": total_bytes,
        "fingerprint": digest.hexdigest(),
        "database_connected": False,
        "sql_executed": False,
        "database_modified": False
    }


def main():

    parser = argparse.ArgumentParser(
        description="Local PostgreSQL project discovery"
    )

    parser.add_argument(
        "--project",
        required=True
    )

    parser.add_argument("--migrations")

    args = parser.parse_args()

    try:

        report = inspect_project(
            args.project,
            args.migrations
        )

    except (OSError, ValueError) as error:

        print(json.dumps({
            "status": "blocked",
            "reason": type(error).__name__,
            "message": "Project discovery failed"
        }))

        return 1

    print(json.dumps(report, indent=2))

    return {
        "ok": 0,
        "partial": 2,
        "empty": 2
    }[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
