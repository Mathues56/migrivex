"""Configuration contracts for Migrivex projects (Phase 01/02).

The configuration file is minimal and real: it records the migration
directories a project actually has, so later commands do not have to guess.
Reading a config treats it as untrusted input — it is parsed as data, never
executed, and a malformed file is reported, not repaired silently.

Phase 02 makes the CLI honour this contract: :mod:`config_resolution` fills in
``--project``/``--migrations`` from a config in the current directory.
"""

import contextlib
import json
import os
import tempfile
from pathlib import Path

from .model import DevError

#: File name the CLI looks for inside a project.
CONFIG_NAME = "migrivex.json"

#: Upper bound on a config file we will read.
MAX_CONFIG_BYTES = 256 * 1024

#: Schema of the config this module writes.
CONFIG_SCHEMA_VERSION = 1


def config_path(root):
    return Path(root) / CONFIG_NAME


def load_config(root):
    """Read and validate a config, or return ``None`` when absent.

    Raises :class:`DevError` for a present-but-invalid file; the caller decides
    whether that is a warning (diagnostics) or a refusal (setup).
    """

    path = config_path(root)

    if not path.is_file() or path.is_symlink():
        return None

    try:
        size = path.stat().st_size
    except OSError as exc:
        raise DevError(f"Config unreadable: {exc}") from exc

    if size > MAX_CONFIG_BYTES:
        raise DevError("Config exceeds size limit")

    try:
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DevError(f"Config is not valid JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise DevError("Config must be a JSON object")

    version = data.get("schema_version")
    if version is not None and type(version) is not int:
        raise DevError("Config schema_version must be an integer")

    directories = data.get("migration_directories", [])

    if not isinstance(directories, list) or not all(
        isinstance(item, str) for item in directories
    ):
        raise DevError("Config migration_directories must be strings")

    return data


def build_config(project):
    """Return the minimal config text for a detected project."""

    payload = {
        "schema_version": CONFIG_SCHEMA_VERSION,
        "project_kind": project.kind,
        "migration_directories": list(project.migration_directories),
    }

    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def atomic_write(path, text):
    """Write ``text`` to ``path`` atomically within its directory."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    descriptor, temporary = tempfile.mkstemp(
        dir=str(path.parent), prefix=".migrivex-", suffix=".tmp",
    )

    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())

        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise

    return path


__all__ = [
    "CONFIG_NAME",
    "CONFIG_SCHEMA_VERSION",
    "MAX_CONFIG_BYTES",
    "atomic_write",
    "build_config",
    "config_path",
    "load_config",
]
