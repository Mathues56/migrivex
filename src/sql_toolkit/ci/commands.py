"""``migrivex ci`` command (Phase 04).

    migrivex ci [--project DIR] [--migrations DIR] [--base REV] [--head REV]
                [--policy report-only|fail-on-high|fail-on-critical]
                [--fail-on-incomplete] [--format json|summary|sarif]
                [--output FILE] [--json] [--sarif FILE]
                [--write-step-summary] [--annotations]

Reads only. Never executes SQL, never contacts a database. JSON goes to
stdout (clean, no decoration); operational diagnostics go to stderr.
"""

import argparse
import sys
from pathlib import Path

from . import engine
from .annotations import build_annotations
from .model import CiError, PolicyMode
from .sarif import build_sarif, dumps_sarif
from .serialization import (
    EXIT_SETUP_ERROR,
    EXIT_USAGE,
    exit_code,
    usage_error,
    write_json,
)
from .summary import build_summary


def _version():
    import sql_toolkit

    return getattr(sql_toolkit, "__version__", "unknown")


def _policy(value):
    try:
        return PolicyMode(value)
    except ValueError:
        return None


def _resolve_project(project, migrations):
    """Return the project root, honoring an explicit migrations directory.

    When ``--migrations`` is given, it must resolve inside the project. This
    only validates what the caller passed; change detection still restricts to
    the project's discovered directory.
    """

    root = Path(project).expanduser().resolve(strict=True)

    if not root.is_dir():
        raise CiError("Project path is not a directory")

    if migrations:
        directory = (root / migrations).resolve(strict=True)

        if not directory.is_relative_to(root):
            raise CiError("Migration path outside project")

        if not directory.is_dir():
            raise CiError("Migration path is not a directory")

    return root


class _CiArgumentParser(argparse.ArgumentParser):
    """Argparse that never exits with code 2.

    argparse's default ``error()`` exits with status 2, which collides with
    this tool's documented :data:`EXIT_POLICY_VIOLATION`. A malformed
    invocation is a *usage* error, so it exits with
    :data:`sql_toolkit.ci.serialization.EXIT_USAGE` and emits the same JSON
    envelope as every other error, keeping stdout parseable.
    """

    def error(self, message):
        document = {
            "tool": "migrivex-ci",
            "command": "ci",
            "status": "blocked",
            "outcome": "usage-error",
            "reason": str(message),
            "sql_executed": False,
            "database_modified": False,
        }
        write_json(document, sys.stdout)
        raise SystemExit(EXIT_USAGE)


def ci_main(argv=None):
    parser = _CiArgumentParser(prog="migrivex ci")
    parser.add_argument("--project", default=".")
    parser.add_argument("--migrations", default=None)
    parser.add_argument("--base", default="HEAD~1")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument(
        "--policy", default="report-only",
        choices=["report-only", "fail-on-high", "fail-on-critical"],
    )
    parser.add_argument("--fail-on-incomplete", action="store_true")
    parser.add_argument("--max-findings", type=int, default=2000)
    parser.add_argument(
        "--format", default="json", choices=["json", "summary", "sarif"],
    )
    parser.add_argument("--output", default=None, metavar="FILE")
    parser.add_argument(
        "--json-report", default=None, metavar="FILE",
        help=(
            "Also write the JSON document to FILE (regardless of --format), "
            "for machine consumers such as the GitHub Action outputs."
        ),
    )
    parser.add_argument("--sarif", default=None, metavar="FILE")
    parser.add_argument(
        "--write-step-summary", action="store_true",
        help="Append the Markdown summary to $GITHUB_STEP_SUMMARY.",
    )
    parser.add_argument(
        "--annotations", action="store_true",
        help="Emit GitHub workflow-command annotations to stdout.",
    )
    parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    policy = _policy(args.policy)

    if policy is None:
        document, code = usage_error("ci", "invalid_policy")
        write_json(document, sys.stdout)
        return code

    if not 1 <= args.max_findings <= 20000:
        document, code = usage_error("ci", "invalid_max_findings")
        write_json(document, sys.stdout)
        return code

    try:
        root = _resolve_project(args.project, args.migrations)
    except (OSError, RuntimeError, CiError) as error:
        document, code = usage_error("ci", str(error) or "invalid_project")
        write_json(document, sys.stdout)
        return code

    try:
        result = engine.run(
            root,
            args.base,
            args.head,
            policy=policy,
            fail_on_incomplete=args.fail_on_incomplete,
            max_findings=args.max_findings,
        )
    except CiError as error:
        document, code = usage_error("ci", str(error))
        write_json(document, sys.stdout)
        return code

    payload = result.as_report()

    # Machine-readable JSON is always available at --json-report, whatever the
    # primary --format is, so a caller (the GitHub Action) can derive outputs
    # without parsing a human summary.
    if args.json_report:
        try:
            _write_text(root, args.json_report, _dumps(payload) + "\n")
        except CiError as error:
            print(f"migrivex ci: could not write JSON report: {error}",
                  file=sys.stderr)

    # SARIF export (local file only; uploading is the workflow's choice).
    if args.sarif:
        try:
            _write_text(
                root, args.sarif,
                dumps_sarif(build_sarif(
                    result.findings,
                    tool_version=_version(),
                    base=result.base,
                    head=result.head,
                )) + "\n",
            )
        except CiError as error:
            print(f"migrivex ci: could not write SARIF: {error}",
                  file=sys.stderr)

    if args.write_step_summary:
        _append_step_summary(
            build_summary(result, tool_version=_version())
        )

    if args.annotations:
        # Annotations are workflow commands. GitHub Actions processes them on
        # either stream, so they go to stderr to keep stdout pure JSON (or pure
        # summary/SARIF). Mixing them onto stdout would corrupt the
        # machine-readable report the caller parses.
        for line in build_annotations(result.findings):
            print(line, file=sys.stderr)

    if args.format == "summary":
        text = build_summary(result, tool_version=_version())

        if args.output:
            try:
                _write_text(root, args.output, text)
            except CiError as error:
                print(f"migrivex ci: could not write summary: {error}",
                      file=sys.stderr)
                return EXIT_SETUP_ERROR
        else:
            sys.stdout.write(text)

        return exit_code(result)

    if args.format == "sarif":
        document = build_sarif(
            result.findings,
            tool_version=_version(),
            base=result.base,
            head=result.head,
        )

        if args.output:
            try:
                _write_text(root, args.output, dumps_sarif(document) + "\n")
            except CiError as error:
                print(f"migrivex ci: could not write SARIF: {error}",
                      file=sys.stderr)
                return EXIT_SETUP_ERROR
        else:
            sys.stdout.write(dumps_sarif(document) + "\n")

        return exit_code(result)

    # Default: JSON (``--json`` is accepted for symmetry; it is the default).
    if args.output:
        try:
            _write_text(root, args.output, _dumps(payload) + "\n")
        except CiError as error:
            print(f"migrivex ci: could not write report: {error}",
                  file=sys.stderr)
            return EXIT_SETUP_ERROR
    else:
        write_json(payload, sys.stdout)

    return exit_code(result)


def _dumps(document):
    from .serialization import dumps

    return dumps(document)


def _write_text(root, destination, text):
    """Write ``text`` to ``destination``.

    Unlike the Phase 03 client-config writer, CI report paths come from the
    workflow author (trusted) and may legitimately point outside the project
    (for example ``${{ runner.temp }}``), so they are not confined to the
    analyzed repository. A relative path is resolved against the project.
    """

    target = Path(destination)

    if not target.is_absolute():
        target = root / target

    resolved = target.resolve()

    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(text, encoding="utf-8", newline="\n")


def _append_step_summary(markdown):
    import os

    path = os.environ.get("GITHUB_STEP_SUMMARY")

    if not path:
        print(
            "migrivex ci: GITHUB_STEP_SUMMARY not set; "
            "summary not written.",
            file=sys.stderr,
        )
        return

    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(markdown)
            handle.write("\n")
    except OSError as error:
        print(
            f"migrivex ci: could not write step summary: {error}",
            file=sys.stderr,
        )


HANDLERS = {"ci": ci_main}

__all__ = ["HANDLERS", "ci_main"]
