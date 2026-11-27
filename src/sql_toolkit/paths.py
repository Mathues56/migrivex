"""Resolve per-user data directories for cache and investigation memory.

Runtime data must never be written inside the installed package. The
location follows platform conventions, with two overrides:

- ``MIGRIVEX_DATA_DIR`` — explicit base directory (used by tests/CI).
- ``XDG_DATA_HOME`` — honoured on POSIX when the variable above is unset.

The layout is always ``<base>/migrivex/{cache,memory}``.
"""

import os
import sys
from pathlib import Path

APPLICATION = "migrivex"


def data_root():

    override = os.environ.get("MIGRIVEX_DATA_DIR")

    if override:
        return Path(override).expanduser()

    if sys.platform == "win32":

        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")

        if base:
            return Path(base) / APPLICATION

        return Path.home() / "AppData" / "Local" / APPLICATION

    xdg = os.environ.get("XDG_DATA_HOME")

    if xdg:
        return Path(xdg) / APPLICATION

    return Path.home() / ".local" / "share" / APPLICATION


def cache_directory():
    return data_root() / "cache"


def memory_path():
    return data_root() / "memory" / "error-memory.sqlite3"
