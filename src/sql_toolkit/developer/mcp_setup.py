"""MCP setup generation for supported clients (Phase 01).

Output is a *proposal*: this module never writes a client's global config and
never asks for a token. It emits exactly the documented stdio shape for each
supported client, validated by parsing it back, and states where the user
would place it.

Supported clients and their documented formats (verified against each
project's own documentation):

- ``claude_code`` — ``.mcp.json`` / ``~/.claude.json``, top-level
  ``mcpServers``, entry ``{command, args}`` (type optional; stdio when
  absent).
- ``codex`` — ``~/.codex/config.toml``, table ``[mcp_servers.NAME]`` with
  ``command`` and ``args``.
- ``vscode`` — ``.vscode/mcp.json``, top-level ``servers``, entry
  ``{type: "stdio", command, args}``.

Every server launches the installed ``migrivex-mcp`` console script with
``--project <dir>``, preserving the existing STDIO transport. No other
transport is offered because the installed server exposes only STDIO.
"""

import json
import shutil
import sys
import tomllib
from pathlib import Path

from .model import DevError

SERVER_NAME = "migrivex"

#: Clients this module can emit a config for.
SUPPORTED_CLIENTS = ("claude_code", "codex", "vscode")

#: Friendly aliases accepted on the command line.
CLIENT_ALIASES = {
    "claude_code": "claude_code",
    "claude-code": "claude_code",
    "claude": "claude_code",
    "codex": "codex",
    "vscode": "vscode",
    "vs-code": "vscode",
}

#: Where each client reads an MCP server entry, relative to the project.
PROJECT_TARGETS = {
    "claude_code": ".mcp.json",
    "codex": ".codex/config.toml",
    "vscode": ".vscode/mcp.json",
}


def _launch_command(project, executable="console"):
    """The stdio launch command shared by every client.

    ``executable="console"`` emits the portable ``migrivex-mcp`` name, which
    works wherever the console script is on ``PATH``. ``executable="absolute"``
    resolves the real path (console script, else the interpreter + module) so
    a virtualenv or oddly-named environment still launches correctly.
    """

    if not isinstance(project, str) or not project:
        raise DevError("Project path required")

    if executable == "absolute":
        located = shutil.which("migrivex-mcp")

        if located:
            return {"command": located, "args": ["--project", project]}

        return {
            "command": sys.executable,
            "args": ["-m", "sql_toolkit.mcp_server", "--project", project],
        }

    return {
        "command": "migrivex-mcp",
        "args": ["--project", project],
    }


def _toml_value(value):
    """A TOML literal for one arg, using json escaping for the string body."""

    return json.dumps(value, ensure_ascii=False)


def build_config(client, project, executable="console"):
    """Return ``(config_text, target_path, notes)`` for one client.

    The text is validated by parsing it back before being returned, so an
    invalid proposal is never emitted.
    """

    client = CLIENT_ALIASES.get(client, client)

    if client not in SUPPORTED_CLIENTS:
        raise DevError(f"Unsupported MCP client: {client}")

    launch = _launch_command(project, executable)
    notes = []
    target = ""

    if client == "claude_code":
        document = {"mcpServers": {SERVER_NAME: dict(launch)}}
        text = json.dumps(document, indent=2, sort_keys=True) + "\n"
        target = ".mcp.json (project) or ~/.claude.json (user)"

        parsed = json.loads(text)

        if parsed["mcpServers"][SERVER_NAME]["command"] != launch["command"]:
            raise DevError("Claude Code config failed validation")

        notes.append(
            "Project-scoped .mcp.json servers require approval on first use."
        )

    elif client == "codex":
        args = ", ".join(_toml_value(item) for item in launch["args"])
        text = (
            f"[mcp_servers.{SERVER_NAME}]\n"
            f"command = {_toml_value(launch['command'])}\n"
            f"args = [{args}]\n"
        )
        target = "~/.codex/config.toml (user) or .codex/config.toml (project)"

        parsed = tomllib.loads(text)

        if parsed["mcp_servers"][SERVER_NAME]["command"] != launch["command"]:
            raise DevError("Codex config failed validation")

    elif client == "vscode":
        document = {
            "servers": {
                SERVER_NAME: {
                    "type": "stdio",
                    "command": launch["command"],
                    "args": launch["args"],
                }
            }
        }
        text = json.dumps(document, indent=2, sort_keys=True) + "\n"
        target = ".vscode/mcp.json"

        parsed = json.loads(text)

        if parsed["servers"][SERVER_NAME]["type"] != "stdio":
            raise DevError("VS Code config failed validation")

    return text, target, tuple(notes)


def detect_targets(project):
    """Inspect known config locations under ``project`` (read-only).

    Returns one entry per file that exists, reporting whether a ``migrivex``
    entry is present. A missing file is not listed. Sizes are bounded and a
    symlink is reported but never followed.
    """

    root = Path(project).expanduser()
    targets = []

    for client, relative in PROJECT_TARGETS.items():
        path = root / relative

        if not path.is_file() and not path.is_symlink():
            continue

        entry_present = False
        reason = None

        if path.is_symlink():
            reason = "symlink_skipped"
        else:
            try:
                size = path.stat().st_size

                if size > 256 * 1024:
                    reason = "too_large"
                else:
                    text = path.read_text(encoding="utf-8-sig")

                    if relative.endswith(".toml"):
                        parsed = tomllib.loads(text)
                        entry_present = SERVER_NAME in parsed.get(
                            "mcp_servers", {}
                        )
                    else:
                        parsed = json.loads(text)
                        container = parsed.get(
                            "servers", parsed.get("mcpServers", {})
                        )
                        entry_present = (
                            isinstance(container, dict)
                            and SERVER_NAME in container
                        )
            except (OSError, ValueError, UnicodeDecodeError):
                reason = "unreadable"

        targets.append({
            "client": client,
            "path": path.as_posix(),
            "has_entry": entry_present,
            "reason": reason,
        })

    return targets


def build_all(project):
    """Return proposals for every supported client."""

    proposals = {}

    for client in SUPPORTED_CLIENTS:
        text, target, notes = build_config(client, project)
        proposals[client] = {
            "target": target,
            "config": text,
            "notes": list(notes),
        }

    return proposals


def render_instructions(project):
    """Human instructions that place each config without writing anything."""

    lines = []
    lines.append("MCP setup (STDIO transport, no tokens, nothing written)")
    lines.append("")

    for client in SUPPORTED_CLIENTS:
        text, target, notes = build_config(client, project)
        lines.append(f"[{client}] -> {target}")
        lines.append(text.rstrip("\n"))
        for note in notes:
            lines.append(f"  note: {note}")
        lines.append("")

    lines.append(
        "Migrivex was not modified. Nothing outside the printed text was "
        "written."
    )

    return "\n".join(lines)


__all__ = [
    "CLIENT_ALIASES",
    "PROJECT_TARGETS",
    "SERVER_NAME",
    "SUPPORTED_CLIENTS",
    "build_all",
    "build_config",
    "detect_targets",
    "render_instructions",
]
