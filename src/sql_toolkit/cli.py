import argparse
import json
import subprocess
import sys
from pathlib import Path

VERSION = "0.1.0"
MODULES = Path(__file__).resolve().parent

COMMANDS = {
    "doctor": (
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
    "memory": (
        "error_memory.py", []
    )
}

TEST_MODULES = [
    "postgres_ast.py",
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

    return subprocess.run(
        [
            sys.executable,
            str(MODULES / module),
            *arguments
        ],
        shell=False,
        check=False,
        capture_output=capture,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180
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


def main():

    parser = argparse.ArgumentParser(
        prog="sql-toolkit",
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
        version=f"sql-toolkit {VERSION}"
    )

    parser.add_argument(
        "command",
        choices=[*COMMANDS, "selftest"]
    )

    parser.add_argument(
        "arguments",
        nargs=argparse.REMAINDER
    )

    args = parser.parse_args()

    if args.command == "selftest":

        if args.arguments:
            parser.error("selftest takes no arguments")

        return selftest()

    module, prefix = COMMANDS[args.command]

    try:

        result = invoke(
            module,
            [*prefix, *args.arguments]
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
