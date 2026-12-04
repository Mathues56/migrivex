"""``migrivex mcp ...`` intelligence commands (Phase 03).

Subcommands layered on the existing MCP server without changing how it
starts. ``migrivex mcp --project DIR`` still launches the STDIO server; the
new subcommands are recognised only when the first argument is one of
``setup``, ``status``, ``doctor`` or ``tools``.

Every command is read-only by default. ``setup --write`` is the only path that
touches disk, it never overwrites an existing file, it only writes inside the
named project, and it requires an explicit target. No command collects
credentials or sends telemetry.
"""

import argparse
import json
import sys
from pathlib import Path

from . import mcp_runtime
from .configuration import atomic_write
from .diagnostics import Style, color_supported
from .mcp_setup import (
    CLIENT_ALIASES,
    SUPPORTED_CLIENTS,
    build_config,
    detect_targets,
)
from .model import DevError
from .serialization import write_json

EXIT_OK = 0
EXIT_WARNING = 2
EXIT_FAIL = 1

#: First arguments that select a subcommand instead of the server.
SUBCOMMANDS = ("setup", "status", "doctor", "tools")


def _style(args):
    if getattr(args, "json", False):
        return Style(False)

    enabled, _reason = color_supported(sys.stdout)
    return Style(enabled)


def _emit(document):
    write_json(document, sys.stdout)


def _emit_error(command, reason):
    print(json.dumps({
        "tool": "migrivex",
        "command": command,
        "status": "invalid_request",
        "reason": reason,
    }, sort_keys=True))

    return EXIT_FAIL


# ---------------------------------------------------------------------------
# tools
# ---------------------------------------------------------------------------


def tools_report(project=None):
    """Derive the catalog from the live registry, never a parallel list."""

    catalog = mcp_runtime.registry(project)
    prefix, source = mcp_runtime.resolve_launch()

    document = {
        "tool": "migrivex",
        "command": "mcp tools",
        "count": len(catalog),
        "launch": {"command": prefix[0], "args": prefix[1:],
                   "resolved_from": source},
        "transport": "stdio",
        "tools": list(catalog.values()),
        "registry_source": "live",
        "network_accessed": False,
        "credentials_collected": False,
        "telemetry_sent": False,
        "sql_executed": False,
        "database_modified": False,
    }

    if not catalog and project is not None:
        problem = mcp_runtime.project_problem(project)

        if problem is not None:
            document["reason"] = problem

    return document


def tools_main(argv=None):
    parser = argparse.ArgumentParser(prog="migrivex mcp tools")
    parser.add_argument("--project", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        document = tools_report(args.project)
    except DevError as error:
        return _emit_error("mcp tools", str(error))
    except (OSError, ValueError) as error:
        return _emit_error("mcp tools", str(error)[:200])

    if args.json:
        _emit(document)
        return EXIT_OK

    style = _style(args)
    if not document["count"]:
        print(style.bold("migrivex mcp tools"))
        print("  no tools discovered")
        return EXIT_WARNING

    print(style.bold("migrivex mcp tools"))
    print(style.dim(
        f"  {document['count']} tools · stdio · "
        f"launch: {document['launch']['command']}"
    ))
    print()

    for tool in document["tools"]:
        required = tool["required"]
        mark = f"  required: {', '.join(required)}" if required else ""
        print(f"  {tool['name']}")
        if tool["description"]:
            print(style.dim(f"    {tool['description']}"))
        if mark:
            print(style.dim(f"    {mark.strip()}"))

    return EXIT_OK


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------


def status_report(project="."):
    """Server availability vs client connection, kept strictly separate."""

    report = {
        "tool": "migrivex",
        "command": "mcp status",
        "transport": "stdio",
        "server_available": False,
        "client_connected": False,
        "protocol_version": None,
        "tool_count": 0,
        "project": None,
        "config_targets": [],
        "limitations": [
            "A detected config file is not proof that a client is connected.",
            "Connection status is reported only from a live handshake probe.",
        ],
        "network_accessed": False,
        "credentials_collected": False,
        "telemetry_sent": False,
        "sql_executed": False,
        "database_modified": False,
    }

    try:
        from mcp.types import LATEST_PROTOCOL_VERSION as protocol

        report["protocol_version"] = protocol
    except Exception:
        report["protocol_version"] = None

    report["project"] = str(Path(project).expanduser())

    # A project the server cannot build against (missing directory, or no
    # resolvable migration directory) is a reported state, not a crash: the
    # registry returns an empty catalog and the reason explains why.
    problem = mcp_runtime.project_problem(project)

    if problem is not None:
        report["server_available"] = False
        report["tool_count"] = 0
        report["reason"] = problem
        report["config_targets"] = []
        return report

    catalog = mcp_runtime.registry(project)
    report["server_available"] = bool(catalog)
    report["tool_count"] = len(catalog)

    report["config_targets"] = detect_targets(project)

    return report


def status_main(argv=None):
    parser = argparse.ArgumentParser(prog="migrivex mcp status")
    parser.add_argument("--project", default=".")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    document = status_report(args.project)

    if args.json:
        _emit(document)
        return EXIT_OK if document["server_available"] else EXIT_WARNING

    style = _style(args)
    print(style.bold("migrivex mcp status"))
    print(
        f"  server available: {str(document['server_available']).lower()}"
    )
    if document.get("reason"):
        print(style.dim(f"  reason: {document['reason']}"))
    print(f"  transport: {document['transport']}")
    print(f"  protocol: {document['protocol_version'] or 'unknown'}")
    print(f"  tools: {document['tool_count']}")
    print(
        "  client connected: "
        f"{str(document['client_connected']).lower()} "
        f"{style.dim('(no live session checked)')}"
    )
    print()

    targets = document["config_targets"]
    print(style.dim("[config files]"))
    if not targets:
        print(style.dim("  none found"))
    else:
        for target in targets:
            mark = "entry present" if target["has_entry"] else "no entry"
            state = "PASS" if target["has_entry"] else "WARN"
            print(
                f"  {style.state(state):6} {target['path']} "
                f"{style.dim(mark)}"
            )

    print()
    for note in document["limitations"]:
        print(style.dim(f"  note: {note}"))

    return EXIT_OK if document["server_available"] else EXIT_WARNING


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------


def doctor_main(argv=None):
    parser = argparse.ArgumentParser(prog="migrivex mcp doctor")
    parser.add_argument("--project", default=".")
    parser.add_argument("--timeout", type=float,
                        default=mcp_runtime.DEFAULT_TIMEOUT)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if args.timeout <= 0 or args.timeout > 120:
        return _emit_error("mcp doctor", "invalid_timeout")

    checks = mcp_runtime.probe(args.project, timeout=args.timeout)

    counts = {}
    for check in checks:
        counts[str(check.state)] = counts.get(str(check.state), 0) + 1

    status = (
        "fail" if counts.get("fail")
        else "warning" if counts.get("warning")
        else "pass"
    )

    document = {
        "tool": "migrivex",
        "command": "mcp doctor",
        "project": str(Path(args.project).expanduser()),
        "status": status,
        "counts": counts,
        "checks": [check.as_report() for check in checks],
        "timeout_seconds": args.timeout,
        "network_accessed": False,
        "credentials_collected": False,
        "telemetry_sent": False,
        "sql_executed": False,
        "database_modified": False,
    }

    if args.json:
        _emit(document)
    else:
        style = _style(args)
        print(style.bold("migrivex mcp doctor"))
        print(style.dim(f"  project: {document['project']}"))
        print()
        glyph = {"pass": "PASS", "warning": "WARN", "fail": "FAIL",
                 "skipped": "SKIP", "not_applicable": "N/A"}
        for check in document["checks"]:
            label = glyph.get(check["state"], "?")
            print(f"  {style.state(label):6} {check['summary']}")
            for item in check.get("evidence", ()):
                print(style.dim(
                    f"         {item['name']}: {item['value']}"
                ))
        print()
        print(style.dim(
            "no network · no credentials · no telemetry · no SQL executed"
        ))

    return {
        "fail": EXIT_FAIL,
        "warning": EXIT_WARNING,
        "pass": EXIT_OK,
    }[status]


# ---------------------------------------------------------------------------
# setup
# ---------------------------------------------------------------------------


def setup_report(project, client, executable="console"):
    """Return the config proposal for one client, without writing."""

    canonical = CLIENT_ALIASES.get(client, client)

    if canonical not in SUPPORTED_CLIENTS:
        raise DevError(
            f"Unsupported MCP client: {client}. "
            f"Choose from {', '.join(SUPPORTED_CLIENTS)}."
        )

    text, target, notes = build_config(canonical, project,
                                       executable=executable)
    prefix, source = mcp_runtime.resolve_launch()

    return {
        "tool": "migrivex",
        "command": "mcp setup",
        "client": canonical,
        "project": project,
        "target": target,
        "config": text,
        "notes": list(notes),
        "launch": {"command": prefix[0], "args": prefix[1:],
                   "resolved_from": source},
        "transport": "stdio",
        "written": False,
        "credentials_requested": False,
    }


def setup_main(argv=None):
    parser = argparse.ArgumentParser(prog="migrivex mcp setup")
    parser.add_argument("--client", required=True)
    parser.add_argument("--project", default=".")
    parser.add_argument(
        "--executable", choices=["console", "absolute"], default="console",
        help=(
            "console: emit 'migrivex-mcp' (portable); "
            "absolute: emit the resolved executable path."
        ),
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--write", default=None, metavar="FILE",
        help=(
            "Atomically write the config to FILE. Never overwrites an "
            "existing file; FILE must be inside --project."
        ),
    )
    args = parser.parse_args(argv)

    try:
        document = setup_report(args.project, args.client, args.executable)
    except DevError as error:
        return _emit_error("mcp setup", str(error))

    if args.write:
        try:
            written = _write_config(args.project, args.write, document)
        except DevError as error:
            return _emit_error("mcp setup", str(error))

        document["written"] = True
        document["written_path"] = written

    if args.json:
        _emit(document)
        return EXIT_OK

    style = _style(args)
    print(style.bold(f"migrivex mcp setup · {document['client']}"))
    print(style.dim(f"  target: {document['target']}"))
    print()
    print(document["config"].rstrip("\n"))
    print()

    for note in document["notes"]:
        print(style.dim(f"  note: {note}"))

    if document["written"]:
        print(f"\n  written: {document['written_path']}")
    else:
        print("\n  Preview only. Re-run with --write FILE to save it.")

    return EXIT_OK


def _write_config(project, destination, document):
    """Write a proposal only when explicit, inside the project, and new.

    Containment is decided *before* any directory is created, so a refused
    destination never leaves stray directories outside the project. The
    resolved target must stay inside the resolved project root.
    """

    try:
        root = Path(project).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise DevError("Project directory unavailable") from error

    if not root.is_dir():
        raise DevError("Project directory unavailable")

    target = Path(destination)

    if not target.is_absolute():
        target = root / target

    # ``resolve()`` (not strict) canonicalises separators, ``..`` and any
    # existing symlinked ancestor, so the containment test is on the real
    # location, not the un-normalised spelling.
    resolved = target.resolve()

    if not resolved.is_relative_to(root):
        raise DevError("Refusing to write outside the project")

    if resolved.is_symlink() or resolved.exists():
        raise DevError("Refusing to overwrite an existing file")

    # Only now, once the target is known to be inside the project and new,
    # create the (also in-project) parent directories.
    parent = resolved.parent

    if not parent.exists():
        parent.mkdir(parents=True, exist_ok=True)

    # Re-check containment after directory creation so a symlink introduced
    # between the two steps cannot redirect the final write outside the root.
    if not parent.resolve().is_relative_to(root):
        raise DevError("Refusing to write outside the project")

    atomic_write(resolved, document["config"])

    return resolved.as_posix()


HANDLERS = {
    "setup": setup_main,
    "status": status_main,
    "doctor": doctor_main,
    "tools": tools_main,
}

__all__ = [
    "EXIT_FAIL",
    "EXIT_OK",
    "EXIT_WARNING",
    "HANDLERS",
    "SUBCOMMANDS",
    "doctor_main",
    "setup_main",
    "setup_report",
    "status_main",
    "status_report",
    "tools_main",
    "tools_report",
]
