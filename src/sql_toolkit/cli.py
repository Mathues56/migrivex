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


def main():

    parser = argparse.ArgumentParser(
        prog="migrivex",
        description=(
            "Local PostgreSQL intelligence "
            "for developers and AI coding agents."
        ),
        epilog=(
            "Use a command followed by --help "
            "to see its available options."
        )
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"migrivex {VERSION}"
    )

    parser.add_argument(
        "command",
        choices=[
            *COMMANDS, *DEVELOPER_COMMANDS, *CI_COMMANDS, "mcp", "selftest",
        ]
    )

    parser.add_argument(
        "arguments",
        nargs=argparse.REMAINDER
    )

    args = parser.parse_args()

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
