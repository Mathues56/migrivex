"""Project detection and initialization (Phase 01).

Detection is evidence-driven: a directory is only declared a "supabase" or
"postgres" project when the expected layout is actually found. Initialization
never overwrites an existing configuration and never touches migrations; it
either previews a minimal config or writes it atomically on explicit request.
"""

from pathlib import Path

from .configuration import (
    atomic_write,
    build_config,
    config_path,
    load_config,
)
from .model import DetectedProject, DevError, InitPlan

#: Known migration layouts, most specific first. A project may have several.
KNOWN_LAYOUTS = (
    ("supabase", ("supabase/migrations",)),
    ("postgres", ("migrations", "db/migrations", "database/migrations",
                  "sql/migrations")),
)

#: Cap on directories scanned for loose .sql files.
MAX_SCAN_DIRS = 2000


def _resolve_root(root):
    try:
        resolved = Path(root).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise DevError("Project directory does not exist") from exc

    if not resolved.is_dir():
        raise DevError("Project path is not a directory")

    return resolved


def _existing_config(root):
    try:
        return load_config(root) is not None
    except DevError:
        return True


def _loose_sql(root):
    """Count .sql files outside known migration directories (bounded)."""

    known = set()

    for _kind, directories in KNOWN_LAYOUTS:
        for name in directories:
            known.add((root / name).as_posix())

    found = []
    scanned = 0

    for path in sorted(root.rglob("*.sql")):
        scanned += 1

        if scanned > MAX_SCAN_DIRS:
            break

        if path.is_symlink():
            continue

        parent = path.parent.as_posix()

        if parent in known or ".git" in path.parts:
            continue

        found.append(path)

    return found


def detect_project(root, migrations=None):
    """Return a :class:`DetectedProject` with the evidence that produced it."""

    resolved = _resolve_root(root)
    directories = []
    evidence = []
    kinds = []

    if migrations:
        candidate = (resolved / migrations).resolve()

        if not candidate.is_relative_to(resolved):
            raise DevError("Migration path outside project")

        if candidate.is_dir():
            directories.append(candidate.as_posix())
            evidence.append(f"explicit migration directory: {migrations}")
            kinds.append("custom")
    else:
        for kind, names in KNOWN_LAYOUTS:
            for name in names:
                directory = resolved / name

                if directory.is_dir() and not directory.is_symlink():
                    directories.append(directory.as_posix())

                    if kind not in kinds:
                        kinds.append(kind)

                    evidence.append(f"{kind} layout: {name}")

    loose = _loose_sql(resolved)

    if loose and "loose_sql" not in kinds:
        kinds.append("loose_sql")
        evidence.append(f"loose .sql files: {len(loose)}")

    if not kinds:
        kinds.append("unknown")

    config_present = _existing_config(resolved)

    if config_present:
        evidence.append("existing migrivex.json")

    return DetectedProject(
        root=resolved.as_posix(),
        kind=kinds[0] if len(kinds) == 1 else "mixed",
        migration_directories=tuple(
            _relative(resolved, Path(item)) for item in directories
        ),
        evidence=tuple(evidence),
        config_present=config_present,
    )


def _relative(root, path):
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def plan_init(root, migrations=None, apply=False):
    """Detect a project and build (or apply) a minimal config.

    An existing config is never overwritten; the plan reports that and makes
    no change.
    """

    project = detect_project(root, migrations)
    path = config_path(project.root)

    if project.config_present:
        return InitPlan(
            project=project,
            config_path=path.as_posix(),
            config_contents="",
            created=False,
            reason="A migrivex.json already exists; nothing was changed.",
        )

    if not project.migration_directories and project.kind == "unknown":
        return InitPlan(
            project=project,
            config_path=path.as_posix(),
            config_contents="",
            created=False,
            reason=(
                "No migration layout was found; init left the project "
                "untouched."
            ),
        )

    contents = build_config(project)

    if apply:
        atomic_write(path, contents)

    return InitPlan(
        project=project,
        config_path=path.as_posix(),
        config_contents=contents,
        created=True,
        applied=bool(apply),
    )


__all__ = [
    "KNOWN_LAYOUTS",
    "MAX_SCAN_DIRS",
    "detect_project",
    "plan_init",
]
