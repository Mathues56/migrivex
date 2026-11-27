if __name__ == "__main__" and not __package__:
    _sys = __import__("sys")
    _pathlib = __import__("pathlib")
    _runpy = __import__("runpy")
    _root = str(_pathlib.Path(__file__).resolve().parents[1])
    if _root not in _sys.path:
        _sys.path.insert(0, _root)
    _runpy.run_module(
        "sql_toolkit.mcp_server",
        run_name="__main__",
        alter_sys=True,
    )
    raise SystemExit(0)

import argparse
import json
import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from .context_optimizer import optimize
from .dependency_graph import build_graph, search_edges
from .error_engine import diagnose
from .migration_preflight import inspect_file
from .project import inspect_project
from .security_engine import security_review

VERSION = "0.1.0"


def create_server(project):

    root = Path(project).resolve(strict=True)

    if not root.is_dir():
        raise ValueError("Invalid project directory")

    initial = inspect_project(root)

    if initial["status"] != "ok":
        raise ValueError("Project inspection incomplete")

    server = FastMCP("sql-toolkit")

    def encode(report):

        return json.dumps(
            report,
            ensure_ascii=True,
            separators=(",", ":")
        )

    def guarded(operation):

        try:
            return encode(operation())

        except (OSError, ValueError, RuntimeError):

            return encode({
                "status": "blocked",
                "reason": "analysis_failed"
            })

    @server.tool()
    def project_summary() -> str:
        """Inspect the authorized PostgreSQL project."""

        return guarded(
            lambda: inspect_project(root)
        )

    @server.tool()
    def inspect_context(
        query: str,
        budget: int = 4000
    ) -> str:
        """Retrieve compact SQL context and related objects."""

        return guarded(
            lambda: optimize(
                root,
                query,
                budget
            )
        )

    @server.tool()
    def diagnose_error(
        sqlstate: str,
        target: str = "",
        budget: int = 4000
    ) -> str:
        """Classify SQLSTATE and collect relevant evidence."""

        return guarded(
            lambda: diagnose(
                sqlstate,
                root,
                target or None,
                budget
            )
        )

    @server.tool()
    def search_dependencies(
        query: str,
        limit: int = 10
    ) -> str:
        """Find historical SQL object relationships."""

        def operation():

            if not query.strip() or len(query) > 128:
                raise ValueError("Invalid query")

            report, edges = build_graph(root)

            matches = search_edges(
                edges,
                query
            )

            bounded = max(
                1, min(limit, 50)
            )

            report.update({
                "query": query,
                "total_matches": len(matches),
                "results": matches[:bounded],
                "truncated": len(matches) > bounded
            })

            return report

        return guarded(operation)

    @server.tool()
    def inspect_security(
        target: str,
        limit: int = 10
    ) -> str:
        """Review historical security declarations."""

        return guarded(
            lambda: security_review(
                root,
                target,
                limit=max(1, min(limit, 50))
            )
        )

    @server.tool()
    def preflight_migration(file: str) -> str:
        """Analyze an SQL file without executing it."""

        return guarded(
            lambda: inspect_file(
                root,
                file
            )
        )

    return server


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--project",
        required=True
    )

    args = parser.parse_args()

    server = create_server(
        args.project
    )

    server.run(transport="stdio")

    return 0


if __name__ == "__main__":

    try:
        main()

    except (OSError, ValueError):

        print(
            "MCP startup failed",
            file=sys.stderr
        )

        sys.exit(1)
