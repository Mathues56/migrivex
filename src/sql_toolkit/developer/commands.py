"""Command handlers for Developer Experience (Phase 01).

Each handler parses its own arguments, decides once whether colour is
appropriate, and emits either a human report or compact JSON. JSON output
never contains ANSI escape codes. Handlers return an exit code:

    0  success / all checks pass
    2  warnings or a partial result
    1  failure or invalid request
"""

import argparse
import sys

from . import configuration, project_setup
from .cache_diagnostics import summarize_cache
from .capabilities import build_capability_report
from .config_resolution import inspect_config
from .diagnostics import (
    color_supported,
    render_cache,
    render_config,
    render_doctor,
    render_info,
    render_init,
)
from .doctor import run_doctor
from .model import DevError
from .serialization import write_json

#: Exit codes shared by the developer commands.
EXIT_OK = 0
EXIT_WARNING = 2
EXIT_FAIL = 1


def _style_enabled(args):
    if getattr(args, "json", False):
        return False

    enabled, _reason = color_supported(sys.stdout)
    return enabled


def _emit_json(document):
    write_json(document, sys.stdout)


def doctor_main(argv=None):
    parser = argparse.ArgumentParser(
        prog="migrivex doctor",
        description=(
            "Diagnose the local Migrivex installation. Offline: no network, "
            "no credentials, no SQL executed."
        ),
    )
    parser.add_argument("--json", action="store_true",
                        help="Emit machine-readable JSON.")
    parser.add_argument("--deep", action="store_true",
                        help="Also run bounded functional engine probes.")
    parser.add_argument("--project", default=None,
                        help="Project directory to inspect (read-only).")

    args = parser.parse_args(argv)

    try:
        report = run_doctor(project=args.project, deep=args.deep)
    except DevError as error:
        _emit_error("doctor", str(error))
        return EXIT_FAIL

    document = report.as_report()

    if args.json:
        _emit_json(document)
    else:
        print(render_doctor(document, enabled=_style_enabled(args)))

    if document["status"] == "fail":
        return EXIT_FAIL

    if document["status"] == "warning":
        return EXIT_WARNING

    return EXIT_OK


def info_main(argv=None):
    parser = argparse.ArgumentParser(
        prog="migrivex info",
        description=(
            "Show installed engines, commands, MCP tools and contracts."
        ),
    )
    parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    try:
        report = build_capability_report().as_report()
    except DevError as error:
        _emit_error("info", str(error))
        return EXIT_FAIL

    if args.json:
        _emit_json(report)
    else:
        print(render_info(report, enabled=_style_enabled(args)))

    return EXIT_OK


def init_main(argv=None):
    parser = argparse.ArgumentParser(
        prog="migrivex init",
        description=(
            "Detect the project layout and propose a minimal migrivex.json. "
            "Nothing is written unless --apply is given."
        ),
    )
    parser.add_argument("--project", default=".",
                        help="Project directory (default: current).")
    parser.add_argument("--migrations", default=None,
                        help="Explicit migration directory.")
    parser.add_argument("--apply", action="store_true",
                        help="Write the config (never overwrites).")
    parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    try:
        plan = project_setup.plan_init(
            args.project, migrations=args.migrations, apply=args.apply,
        )
    except DevError as error:
        _emit_error("init", str(error))
        return EXIT_FAIL

    document = plan.as_report()

    if args.json:
        _emit_json(document)
    else:
        print(render_init(document, enabled=_style_enabled(args)))

    if document["reason"] and not document["would_create"]:
        # Nothing to do (existing config or unknown layout): not a failure.
        return EXIT_WARNING if "No migration layout" in (
            document["reason"] or ""
        ) else EXIT_OK

    return EXIT_OK


def cache_main(argv=None):
    parser = argparse.ArgumentParser(
        prog="migrivex cache",
        description="Describe the local analysis cache (read-only).",
    )
    parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    summary = summarize_cache().as_report()

    if args.json:
        _emit_json(summary)
    else:
        print(render_cache(summary, enabled=_style_enabled(args)))

    return EXIT_OK


def config_main(argv=None):
    parser = argparse.ArgumentParser(
        prog="migrivex config",
        description=(
            "Show and validate a project's migrivex.json. Read-only: the "
            "file is never repaired or rewritten."
        ),
    )
    parser.add_argument("--project", default=".",
                        help="Project directory (default: current).")
    parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    report = inspect_config(args.project).as_report()

    if args.json:
        _emit_json(report)
    else:
        print(render_config(report, enabled=_style_enabled(args)))

    if not report["valid"]:
        # A missing config is not an error (exit 2); an invalid one is.
        return EXIT_WARNING if not report["found"] else EXIT_FAIL

    return EXIT_OK


def mcp_setup_main(argv=None):
    parser = argparse.ArgumentParser(
        prog="migrivex mcp-setup",
        description=(
            "Print MCP client configuration for supported clients. "
            "Nothing is written."
        ),
    )
    parser.add_argument("--project", default=".")
    parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    from .mcp_setup import build_all

    try:
        proposals = build_all(args.project)
    except DevError as error:
        _emit_error("mcp-setup", str(error))
        return EXIT_FAIL

    if args.json:
        _emit_json({
            "tool": "migrivex",
            "command": "mcp-setup",
            "project": args.project,
            "transport": "stdio",
            "clients": proposals,
            "written": False,
            "credentials_requested": False,
        })
        return EXIT_OK

    for client, proposal in proposals.items():
        print(f"[{client}] -> {proposal['target']}")
        print(proposal["config"].rstrip("\n"))

        for note in proposal["notes"]:
            print(f"  note: {note}")

        print()

    print("Nothing was written. Add the entry yourself in the target file.")

    return EXIT_OK


def _emit_error(command, reason):
    import json

    print(json.dumps({
        "tool": "migrivex",
        "command": command,
        "status": "invalid_request",
        "reason": reason,
    }, sort_keys=True))

    return EXIT_FAIL


#: Registry the main CLI dispatches to.
HANDLERS = {
    "doctor": doctor_main,
    "info": info_main,
    "init": init_main,
    "config": config_main,
    "cache": cache_main,
    "mcp-setup": mcp_setup_main,
}

#: Re-exported so callers can confirm a config path without importing config.
config_path = configuration.config_path

__all__ = [
    "EXIT_FAIL",
    "EXIT_OK",
    "EXIT_WARNING",
    "HANDLERS",
    "cache_main",
    "config_main",
    "doctor_main",
    "info_main",
    "init_main",
    "mcp_setup_main",
]
