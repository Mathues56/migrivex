if __name__ == "__main__" and not __package__:
    _sys = __import__("sys")
    _pathlib = __import__("pathlib")
    _runpy = __import__("runpy")
    _root = str(_pathlib.Path(__file__).resolve().parents[1])
    if _root not in _sys.path:
        _sys.path.insert(0, _root)
    _runpy.run_module(
        "sql_toolkit.cli",
        run_name="__main__",
        alter_sys=True,
    )
    raise SystemExit(0)

import argparse
import contextlib
import json
import subprocess
import sys
from pathlib import Path

from . import __version__

VERSION = __version__
MODULES = Path(__file__).resolve().parent

COMMANDS = {
    "doctor": (
        "docker_doctor.py", ["doctor"]
    ),
    "doctor-docker": (
        "docker_doctor.py", ["doctor"]
    ),
    "project": (
        "project.py", []
    ),
    "ast": (
        "postgres_ast.py", ["analyze"]
    ),
    "graph": (
        "dependency_graph.py", []
    ),
    "index": (
        "incremental_cache.py", ["index"]
    ),
    "inspect": (
        "context_optimizer.py", ["inspect"]
    ),
    "diagnose": (
        "error_engine.py", ["diagnose"]
    ),
    "security": (
        "security_engine.py", []
    ),
    "preflight": (
        "migration_preflight.py", ["inspect"]
    ),
    "preflight-v2": (
        "preflight_v2_cli.py", []
    ),
    "context-v3": (
        "context_v3_cli.py", []
    ),
    "diagnose-v2": (
        "error_v2_cli.py", []
    ),
    "memory": (
        "error_memory.py", []
    )
}

#: One-line descriptions shown by ``migrivex --help``.
DESCRIPTIONS = {
    "doctor": "check the installation and environment",
    "doctor-docker": "check Docker-based setups",
    "project": "detect the project type and migration folders",
    "ast": "parse migrations (statements, objects, locations)",
    "graph": "dependency graph between database objects",
    "index": "build the incremental analysis cache",
    "inspect": "compact context for a file or object",
    "diagnose": "explain a PostgreSQL error (legacy; see diagnose-v2)",
    "security": "security review of the declared schema",
    "preflight": "migration risk check (legacy; see preflight-v2)",
    "preflight-v2": "migration risk check; try --format text",
    "context-v3": "token-budgeted context for AI agents",
    "diagnose-v2": "explain a PostgreSQL error with evidence",
    "memory": "local memory of diagnosed errors",
    "info": "show version, project and configuration summary",
    "init": "create a migrivex.json for this project",
    "config": "show or validate migrivex.json",
    "cache": "inspect or clear the local cache",
    "mcp-setup": "configure an MCP client for Migrivex",
    "ci": "CI mode: policies, annotations, SARIF",
    "mcp": "run the MCP server or manage its setup",
    "selftest": "run the built-in engine selftests",
}

#: Developer Experience commands, dispatched in-process (no subprocess).
DEVELOPER_COMMANDS = (
    "doctor",
    "info",
    "init",
    "config",
    "cache",
    "mcp-setup",
)

#: CI command (Phase 04), dispatched in-process like the developer commands.
CI_COMMANDS = (
    "ci",
)

TEST_MODULES = [    "postgres_ast.py",
    "dependency_graph.py",
    "context_optimizer.py",
    "error_engine.py",
    "security_engine.py",
    "error_memory.py",
    "incremental_cache.py",
    "migration_preflight.py",
    "docker_doctor.py"
]


def invoke(module, arguments, capture=False):

    import os

    environment = dict(os.environ)

    source_root = str(MODULES.parent)

    existing = environment.get("PYTHONPATH")

    environment["PYTHONPATH"] = (
        source_root if not existing
        else source_root + os.pathsep + existing
    )

    return subprocess.run(
        [
            sys.executable,
            "-m",
            "sql_toolkit." + Path(module).stem,
            *arguments
        ],
        shell=False,
        check=False,
        capture_output=capture,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        env=environment
    )


def selftest():

    results = []
    passed = 0
    total = 0

    for module in TEST_MODULES:

        try:

            process = invoke(
                module,
                ["selftest"],
                capture=True
            )

            report = json.loads(process.stdout)
            tests = report.get("tests", {})

            count = len(tests)

            successful = sum(
                value is True
                for value in tests.values()
            )

            valid = (
                process.returncode == 0
                and report.get("status") == "ok"
                and count > 0
                and successful == count
            )

            passed += successful
            total += count

            results.append({
                "module": module,
                "status": "ok" if valid else "failed",
                "passed": successful,
                "total": count
            })

        except (
            OSError,
            ValueError,
            TypeError,
            subprocess.TimeoutExpired
        ):

            results.append({
                "module": module,
                "status": "failed"
            })

    success = all(
        item["status"] == "ok"
        for item in results
    )

    print(json.dumps({
        "tool": "sql-toolkit",
        "version": VERSION,
        "status": "ok" if success else "failed",
        "modules_tested": len(results),
        "tests_passed": passed,
        "tests_total": total,
        "results": results,
        "database_modified": False
    }, indent=2))

    return 0 if success else 1


def _apply_config_defaults(command, arguments):
    """Fill ``--project``/``--migrations`` from ``./migrivex.json``.

    Only subprocess-dispatched engine commands and ``mcp`` are considered;
    the in-process developer commands already default ``--project`` to the
    current directory. An explicit flag always wins.

    Returns ``(arguments, ok)``. When a config is present but invalid, ``ok``
    is ``False`` and the caller must stop; a valid config's injected values
    are announced on stderr so JSON on stdout stays clean.
    """

    from .developer.config_resolution import (
        apply_project_defaults,
        config_note,
    )
    from .developer.model import DevError as DeveloperError

    try:
        filled, applied = apply_project_defaults(command, arguments)
    except DeveloperError as error:
        print(json.dumps({
            "status": "blocked",
            "reason": "invalid_config",
            "message": str(error),
        }, ensure_ascii=True))

        return arguments, False

    if applied:
        print(config_note(applied), file=sys.stderr)

    return filled, True


def _run_mcp(arguments):
    """Dispatch ``migrivex mcp``.

    ``migrivex mcp setup|status|doctor|tools ...`` run the developer
    intelligence commands in-process. Anything else is the existing STDIO
    server launch (``migrivex mcp --project DIR``), whose behaviour is
    unchanged apart from the config-default fill-in added in Phase 02.
    """

    from .developer.mcp_commands import HANDLERS, SUBCOMMANDS

    if arguments and arguments[0] in SUBCOMMANDS:
        # A config that exists but is invalid must be refused, not ignored:
        # the engine commands already block on it, and the mcp subcommands
        # read the project from the same place.
        from .developer.config_resolution import check_local_config
        from .developer.model import DevError as DeveloperError

        try:
            check_local_config()
        except DeveloperError as error:
            print(json.dumps({
                "status": "blocked",
                "reason": "invalid_config",
                "message": str(error),
            }, ensure_ascii=True))

            return 1

        return HANDLERS[arguments[0]](arguments[1:])

    from .mcp_server import main as mcp_main

    filled, ok = _apply_config_defaults("mcp", arguments)

    if not ok:
        return 1

    sys.argv = ["migrivex-mcp", *filled]

    return mcp_main()


def _command_names():
    """Every command once, in a stable order (``doctor`` is shared)."""

    names = []

    for name in (
        *COMMANDS, *DEVELOPER_COMMANDS, *CI_COMMANDS, "mcp", "selftest",
    ):
        if name not in names:
            names.append(name)

    return names


def _help_epilog():
    names = _command_names()
    width = max(len(name) for name in names)
    rows = [
        f"  {name.ljust(width)}  {DESCRIPTIONS.get(name, '')}".rstrip()
        for name in names
    ]

    return (
        "commands:\n" + "\n".join(rows)
        + "\n\nUse a command followed by --help to see its options."
    )


def _suggest(command):
    import difflib

    close = difflib.get_close_matches(command, _command_names(), n=1)

    return close[0] if close else None


def main():
    try:
        return _main()
    except BrokenPipeError:
        # ``migrivex ... | head`` closes the pipe early; that is not an error.
        import os

        with contextlib.suppress(BrokenPipeError):
            sys.stdout.flush()

        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())

        return 0


def _main():

    parser = argparse.ArgumentParser(
        prog="migrivex",
        description=(
            "Local PostgreSQL intelligence "
            "for developers and AI coding agents."
        ),
        epilog=_help_epilog(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"migrivex {VERSION}"
    )

    parser.add_argument(
        "command",
        metavar="command",
        help="one of the commands listed below",
    )

    parser.add_argument(
        "arguments",
        nargs=argparse.REMAINDER,
        help="options passed to the command",
    )

    args = parser.parse_args()

    if args.command not in _command_names():
        hint = _suggest(args.command)
        message = f"unknown command '{args.command}'"

        if hint:
            message += f". Did you mean '{hint}'?"

        parser.error(message + " (see 'migrivex --help')")

    if args.command in DEVELOPER_COMMANDS:

        from .developer import commands as developer

        handler = developer.HANDLERS[args.command]

        return handler(args.arguments)

    if args.command in CI_COMMANDS:

        from .ci import commands as ci

        return ci.HANDLERS[args.command](args.arguments)

    if args.command == "selftest":

        if args.arguments:
            parser.error("selftest takes no arguments")

        return selftest()

    if args.command == "mcp":

        return _run_mcp(args.arguments)

    module, prefix = COMMANDS[args.command]

    arguments, ok = _apply_config_defaults(args.command, args.arguments)

    if not ok:
        return 1

    try:

        result = invoke(
            module,
            [*prefix, *arguments]
        )

        return result.returncode

    except subprocess.TimeoutExpired:

        print(json.dumps({
            "status": "blocked",
            "reason": "operation_timeout"
        }))

        return 1

    except OSError:

        print(json.dumps({
            "status": "blocked",
            "reason": "execution_failed"
        }))

        return 1


if __name__ == "__main__":
    sys.exit(main())
