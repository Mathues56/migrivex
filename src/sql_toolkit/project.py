import argparse
import hashlib
import json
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
        and config.stat().st_size <= 1024 * 1024
    ):

        with config.open("rb") as file:
            settings = tomllib.load(file)

        if isinstance(settings.get("project_id"), str):
            project_type = "supabase"

    files = []
    skipped = 0

    for file in sorted(directory.glob("*.sql")):

        if len(files) + skipped >= MAX_FILES:
            raise ValueError("File count limit exceeded")

        if (
            not file.is_file()
            or not file.resolve().is_relative_to(directory)
            or file.stat().st_size > MAX_FILE_SIZE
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

        content = file.read_bytes()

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
