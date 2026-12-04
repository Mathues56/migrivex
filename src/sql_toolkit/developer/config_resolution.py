"""Configuration consumption for the CLI (Phase 02).

``migrivex init`` established the ``migrivex.json`` contract in Phase 01; this
module makes the rest of the CLI honour it. Two things happen here:

- :func:`inspect_config` validates a config and reports exactly what it
  contains, whether each recorded migration directory still exists, and why a
  file was rejected. It never repairs a file.
- :func:`apply_project_defaults` fills in ``--project`` (and, when the config
  records a single migration directory, ``--migrations``) for commands that
  accept them. An explicit flag always wins, a config is only read from the
  current directory, and an unusable config is reported, never silently
  trusted or silently ignored.

The config is untrusted input: it is parsed as data, validated by
:mod:`configuration`, and never executed. Nothing here touches the network,
a database or credentials.
"""

from pathlib import Path

from .configuration import config_path, load_config
from .model import ConfigReport, DevError

#: Commands that accept ``--project`` and are dispatched by subprocess.
#: The in-process developer commands (doctor/init/config/mcp-setup) are
#: excluded: each already defaults ``--project`` to the current directory.
PROJECT_COMMANDS = frozenset({
    "project", "ast", "graph", "index", "inspect", "diagnose", "security",
    "preflight", "preflight-v2", "context-v3", "memory", "mcp",
})

#: Commands that also accept ``--migrations``.
MIGRATIONS_COMMANDS = frozenset({
    "project", "ast", "graph", "index", "inspect", "diagnose", "security",
    "memory",
})


def _flag_present(arguments, name):
    """True when ``--name`` or ``--name=value`` already appears."""

    return any(
        item == name or item.startswith(name + "=")
        for item in arguments
    )


def inspect_config(root="."):
    """Return a :class:`ConfigReport` for ``root``; never raises."""

    try:
        resolved = Path(root).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        return ConfigReport(
            found=False,
            path=config_path(root).as_posix(),
            valid=False,
            reason="Project directory does not exist",
        )

    if not resolved.is_dir():
        return ConfigReport(
            found=False,
            path=config_path(resolved).as_posix(),
            valid=False,
            reason="Project path is not a directory",
        )

    path = config_path(resolved)

    if path.is_symlink():
        return ConfigReport(
            found=True,
            path=path.as_posix(),
            valid=False,
            reason="Config is a symlink and is not read",
        )

    if not path.is_file():
        return ConfigReport(
            found=False,
            path=path.as_posix(),
            valid=False,
            reason="No migrivex.json in this directory",
        )

    try:
        data = load_config(resolved)
    except DevError as error:
        return ConfigReport(
            found=True,
            path=path.as_posix(),
            valid=False,
            reason=str(error),
        )

    directories = tuple(
        (
            item,
            (resolved / item).is_dir()
            and not (resolved / item).is_symlink(),
        )
        for item in data.get("migration_directories", [])
    )

    version = data.get("schema_version")

    return ConfigReport(
        found=True,
        path=path.as_posix(),
        project_kind=(
            data.get("project_kind")
            if isinstance(data.get("project_kind"), str)
            else None
        ),
        schema_version=version if isinstance(version, int) else None,
        migration_directories=directories,
        valid=True,
        reason=None,
    )


def apply_project_defaults(command, arguments, cwd=None):
    """Fill ``--project``/``--migrations`` from a config in ``cwd``.

    Returns ``(arguments, applied)`` where ``applied`` is ``None`` or a dict
    naming the values that were injected and why. A command outside
    :data:`PROJECT_COMMANDS`, an explicit ``--project``, or a missing config
    leaves ``arguments`` unchanged.

    An invalid config raises :class:`DevError` so the caller can report it;
    it is never used as if it were valid.
    """

    arguments = list(arguments)

    if command not in PROJECT_COMMANDS or _flag_present(arguments, "--project"):
        return arguments, None

    root = Path(cwd) if cwd is not None else Path.cwd()

    try:
        data = load_config(root)
    except DevError as error:
        raise DevError(str(error)) from error

    if data is None:
        return arguments, None

    injected = {"--project": str(root)}

    directories = [
        item for item in data.get("migration_directories", [])
        if isinstance(item, str)
    ]

    if (
        command in MIGRATIONS_COMMANDS
        and len(directories) == 1
        and not _flag_present(arguments, "--migrations")
    ):
        injected["--migrations"] = directories[0]

    extra = []
    for name, value in injected.items():
        extra.extend((name, value))

    return [*extra, *arguments], injected


def check_local_config(cwd=None):
    """Validate a config in ``cwd`` without injecting any defaults.

    Returns the parsed config, or ``None`` when no config is present. Raises
    :class:`DevError` when a config exists but is unusable, so commands that
    resolve their own project (the ``mcp`` subcommands) refuse an invalid
    ``migrivex.json`` consistently instead of silently ignoring it.
    """

    root = Path(cwd) if cwd is not None else Path.cwd()

    return load_config(root)


def config_note(applied):
    """One-line human note about injected defaults, or an empty string."""

    if not applied:
        return ""

    parts = [f"{name} {value}" for name, value in applied.items()]
    return "using migrivex.json: " + ", ".join(parts)


__all__ = [
    "MIGRATIONS_COMMANDS",
    "PROJECT_COMMANDS",
    "apply_project_defaults",
    "check_local_config",
    "config_note",
    "inspect_config",
]
