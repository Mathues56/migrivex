import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


async def main():

    parameters = StdioServerParameters(
        command=sys.executable,
        args=[
            str(ROOT / "src/sql_toolkit/mcp_server.py"),
            "--project",
            str(ROOT / "examples/demo-shop")
        ]
    )

    tests = {}

    async with stdio_client(parameters) as streams:

        read, write = streams

        async with ClientSession(read, write) as session:

            await session.initialize()

            tests["protocol_initialized"] = True

            listing = await session.list_tools()

            names = {
                tool.name
                for tool in listing.tools
            }

            expected = {
                "project_summary",
                "inspect_context",
                "diagnose_error",
                "search_dependencies",
                "inspect_security",
                "preflight_migration"
            }

            tests["tool_registry"] = (
                names == expected
            )

            async def call(name, arguments):

                result = await session.call_tool(
                    name,
                    arguments=arguments
                )

                if result.isError:
                    raise RuntimeError(
                        "MCP tool call failed"
                    )

                for content in result.content:

                    if content.type == "text":
                        return json.loads(content.text)

                raise RuntimeError(
                    "Missing tool response"
                )

            project = await call(
                "project_summary",
                {}
            )

            tests["project_summary"] = (
                project["status"] == "ok"
            )

            context = await call(
                "inspect_context",
                {
                    "query": "orders",
                    "budget": 1500
                }
            )

            tests["context_retrieved"] = (
                context["status"] == "ok"
            )

            tests["budget_respected"] = (
                context["output_characters"] <= 1500
            )

            error = await call(
                "diagnose_error",
                {
                    "sqlstate": "42P01",
                    "target": "orders"
                }
            )

            tests["error_classified"] = (
                error["category"]
                == "undefined_table"
            )

            graph = await call(
                "search_dependencies",
                {"query": "orders"}
            )

            tests["dependencies_retrieved"] = (
                graph["total_matches"] == 4
            )

            security = await call(
                "inspect_security",
                {"target": "orders"}
            )

            tests["security_retrieved"] = (
                security["total_events"] == 2
            )

            preflight = await call(
                "preflight_migration",
                {
                    "file":
                    "supabase/migrations/0001_initial.sql"
                }
            )

            tests["preflight_completed"] = (
                preflight["status"] == "clean"
            )

            blocked = await call(
                "preflight_migration",
                {"file": "../../outside.sql"}
            )

            tests["outside_path_blocked"] = (
                blocked["status"] == "blocked"
            )

            tests["no_sql_execution"] = all(
                item["sql_executed"] is False
                for item in [
                    project, context, error,
                    graph, security, preflight
                ]
            )

    success = all(tests.values())

    print(json.dumps({
        "status": "ok" if success else "failed",
        "transport": "stdio",
        "tools_registered": len(names),
        "tests_passed": sum(tests.values()),
        "tests_total": len(tests),
        "tests": tests
    }, indent=2))

    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(
        asyncio.run(
            asyncio.wait_for(main(), timeout=120)
        )
    )
