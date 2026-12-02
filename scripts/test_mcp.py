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

            # The six original tools must remain available; V2 adds two
            # structural-intelligence tools on top of them.
            added = {
                "inspect_impact",
                "inspect_cycles",
                "inspect_security_v2",
                "inspect_preflight_v2",
                "inspect_context_v3",
                "diagnose_error_v2",
            }

            tests["tool_registry"] = (
                expected.issubset(names)
                and names == expected | added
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

            # ---- Structural-intelligence tools: real calls ----

            impact = await call(
                "inspect_impact",
                {"target": "customers"}
            )

            tests["impact_called"] = (
                impact["tool"] == "sql-toolkit-impact"
                and impact["status"] in ("complete", "partial")
            )

            tests["impact_direct"] = (
                "public.orders" in impact["direct_dependents"]
            )

            tests["impact_completeness_present"] = (
                "completeness" in impact
                and "construction" in impact
                and not (
                    impact["status"] == "complete"
                    and impact["truncated"]
                )
            )

            tests["impact_propagates_construction"] = (
                impact["completeness"]["construction_complete"] is True
            )

            tests["impact_transitive"] = any(
                "orders." in item
                for item in impact["indirect_dependents"]
            )

            impact_missing = await call(
                "inspect_impact",
                {"target": "does_not_exist"}
            )

            tests["impact_unknown_target"] = (
                impact_missing["status"] == "unknown_target"
            )
            tests["impact_unknown_not_truncated_claim"] = (
                impact_missing["truncated"] is False
            )

            impact_bounded = await call(
                "inspect_impact",
                {"target": "customers", "limit": 1}
            )

            tests["impact_limit_respected"] = (
                len(impact_bounded["direct_dependents"]) <= 1
            )

            cycles = await call("inspect_cycles", {})

            tests["cycles_called"] = (
                cycles["tool"] == "sql-toolkit-cycles"
                and cycles["status"] in ("complete", "partial")
            )

            tests["cycles_no_false_cycle"] = (
                cycles["total_groups"] == 0
            )

            tests["cycles_state_not_circular"] = (
                cycles.get("truncated") is False
            )

            cycles_bounded = await call(
                "inspect_cycles",
                {"max_groups": 1, "max_condensation_edges": 1}
            )

            tests["cycles_condensation_bounded"] = (
                len(cycles_bounded["condensation"]["edges"]) <= 1
            )

            # F06: reported totals are present and edges reference only
            # represented components.
            condensation = cycles_bounded["condensation"]
            tests["cycles_totals_reported"] = all(
                key in condensation
                for key in (
                    "total_components", "returned_components",
                    "total_edges", "returned_edges",
                )
            )

            represented = set(range(condensation["returned_components"]))
            tests["cycles_edges_consistent"] = all(
                e["source"] in represented and e["target"] in represented
                for e in condensation["edges"]
            )

            # F07: construction accounting is split and complete.
            construction = cycles["construction"]
            tests["cycles_construction_accounting"] = all(
                key in construction
                for key in (
                    "files_attempted", "files_scanned",
                    "files_failed", "skipped_files",
                )
            )

            tests["json_valid"] = all(
                isinstance(item, dict)
                for item in [
                    impact, impact_missing, cycles, cycles_bounded
                ]
            )

            tests["new_tools_no_sql"] = all(
                item["sql_executed"] is False
                and item["database_modified"] is False
                for item in [impact, cycles]
            )

            tests["evidence_present"] = all(
                "evidence" in path
                for path in impact["paths"]
            )

            tests["no_sql_execution"] = all(
                item["sql_executed"] is False
                for item in [
                    project, context, error,
                    graph, security, preflight,
                    impact, cycles
                ]
            )

            # Security Intelligence V2: actual STDIO calls.

            security_v2 = await call(
                "inspect_security_v2",
                {"limit": 10},
            )

            tests["security_v2_called"] = (
                security_v2.get("tool")
                == "sql-toolkit-security-v2"
            )

            tests["security_v2_scope"] = (
                security_v2.get("scope")
                == "historical_migrations"
            )

            tests["security_v2_status"] = (
                security_v2.get("status")
                in ("analyzed", "partial")
            )

            tests["security_v2_no_sql"] = (
                security_v2.get("sql_executed") is False
                and security_v2.get("database_modified") is False
            )

            tests["security_v2_no_live_claim"] = (
                security_v2.get("live_database_verified") is False
                and security_v2.get(
                    "effective_permissions_verified"
                ) is False
            )

            tests["security_v2_coverage"] = (
                isinstance(
                    security_v2.get("complete"),
                    bool,
                )
                and isinstance(
                    security_v2.get("reasons"),
                    list,
                )
            )

            tests["security_v2_response_bound"] = (
                len(
                    json.dumps(
                        security_v2,
                        ensure_ascii=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ) <= 200000
            )

            invalid_security = await call(
                "inspect_security_v2",
                {"limit": -1},
            )

            tests["security_v2_invalid_limit"] = (
                invalid_security.get("status")
                == "blocked"
            )

            security_tool = next(
                tool for tool in listing.tools
                if tool.name == "inspect_security_v2"
            )

            tests["security_v2_no_path_parameter"] = (
                set(
                    security_tool.inputSchema.get(
                        "properties", {}
                    )
                ) == {"profile", "limit"}
            )

            # Migration Preflight V2: one new consolidated tool.

            preflight_v2 = await call(
                "inspect_preflight_v2",
                {"limit": 200},
            )

            tests["preflight_v2_called"] = (
                preflight_v2.get("tool")
                == "sql-toolkit-preflight-v2"
            )

            tests["preflight_v2_engine"] = (
                preflight_v2.get("engine")
                == "migration_preflight_v2"
                and preflight_v2.get("schema_version") == "1.0"
            )

            tests["preflight_v2_no_sql"] = (
                preflight_v2.get("sql_executed") is False
                and preflight_v2.get("database_modified") is False
                and preflight_v2.get("live_database_verified") is False
                and preflight_v2.get(
                    "independent_audit_performed"
                ) is False
            )

            tests["preflight_v2_not_upper_bound"] = (
                preflight_v2.get(
                    "highest_observed_severity_is_upper_bound"
                ) is False
            )

            tests["preflight_v2_coverage_contract"] = (
                preflight_v2.get("status") in ("ok", "partial")
                and isinstance(preflight_v2.get("coverage"), list)
                and isinstance(preflight_v2.get("findings"), list)
                and len(preflight_v2.get("sources", [])) == 8
            )

            tests["preflight_v2_response_bound"] = (
                len(
                    json.dumps(
                        preflight_v2,
                        ensure_ascii=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ) <= 200000
            )

            traversal = await call(
                "inspect_preflight_v2",
                {"candidate": "../../outside.sql"},
            )

            tests["preflight_v2_traversal_blocked"] = (
                traversal.get("status") == "blocked"
            )

            invalid_limit = await call(
                "inspect_preflight_v2",
                {"limit": -1},
            )

            tests["preflight_v2_invalid_limit"] = (
                invalid_limit.get("status") == "blocked"
            )

            preflight_tool = next(
                tool for tool in listing.tools
                if tool.name == "inspect_preflight_v2"
            )

            tests["preflight_v2_no_path_parameter"] = (
                set(
                    preflight_tool.inputSchema.get(
                        "properties", {}
                    )
                ) == {"candidate", "postgres_version", "limit"}
            )

            context_v3 = await call(
                "inspect_context_v3",
                {"query": "Review RLS policies for public.orders"},
            )

            tests["context_v3_called"] = (
                context_v3.get("engine") == "context_optimizer_v3"
            )

            tests["context_v3_no_sql"] = (
                context_v3.get("sql_executed") is False
                and context_v3.get("database_modified") is False
                and context_v3.get("live_database_verified") is False
            )

            tests["context_v3_contract"] = all(
                key in context_v3
                for key in (
                    "schema_version", "status", "context", "budget",
                    "requirements", "coverage", "limitations",
                )
            )

            tests["context_v3_estimate_not_exact"] = (
                context_v3.get("budget", {}).get("count_mode") != "exact"
                and context_v3.get("budget", {}).get(
                    "token_limit_verified"
                ) is not True
            )

            tests["context_v3_response_bound"] = (
                len(
                    json.dumps(
                        context_v3,
                        ensure_ascii=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ) <= 200000
            )

            invalid_query = await call(
                "inspect_context_v3",
                {"query": ""},
            )

            tests["context_v3_invalid_query"] = (
                invalid_query.get("status") == "blocked"
            )

            context_tool = next(
                tool for tool in listing.tools
                if tool.name == "inspect_context_v3"
            )

            tests["context_v3_no_path_parameter"] = (
                "project" not in context_tool.inputSchema.get(
                    "properties", {}
                )
            )

            # Error Intelligence V2: one new diagnostic tool.

            diagnose_v2 = await call(
                "diagnose_error_v2",
                {"sqlstate": "42P01", "target": "orders"},
            )

            tests["diagnose_v2_called"] = (
                diagnose_v2.get("engine") == "error_intelligence_v2"
                and diagnose_v2.get("schema_version") == "1.0"
            )

            tests["diagnose_v2_no_sql"] = (
                diagnose_v2.get("sql_executed") is False
                and diagnose_v2.get("database_modified") is False
                and diagnose_v2.get("live_database_verified") is False
                and diagnose_v2.get("recommendations_executed") is False
                and diagnose_v2.get("automatic_fix") is False
                and diagnose_v2.get("root_cause_verified") is False
            )

            tests["diagnose_v2_contract"] = all(
                key in diagnose_v2
                for key in (
                    "schema_version", "status", "error", "hypotheses",
                    "recommendations", "evidence", "coverage",
                    "limitations", "statistics",
                )
            )

            tests["diagnose_v2_coverage_honest"] = (
                isinstance(diagnose_v2.get("coverage", {}).get("complete"),
                           bool)
                and bool(
                    diagnose_v2.get("coverage", {}).get("complete") is True
                    or diagnose_v2.get("coverage", {}).get("reasons")
                )
            )

            delivered = {
                entry.get("id")
                for entry in diagnose_v2.get("evidence", [])
            }

            referenced = [
                ref
                for hypothesis in diagnose_v2.get("hypotheses", [])
                for ref in hypothesis.get("evidence", [])
            ]

            tests["diagnose_v2_references_resolve"] = all(
                ref in delivered for ref in referenced
            )

            tests["diagnose_v2_response_bound"] = (
                len(
                    json.dumps(
                        diagnose_v2,
                        ensure_ascii=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ) <= 200000
            )

            empty_v2 = await call("diagnose_error_v2", {})

            tests["diagnose_v2_requires_input"] = (
                empty_v2.get("status") == "invalid_request"
            )

            huge_v2 = await call(
                "diagnose_error_v2",
                {"sqlstate": "42P01", "message": "x" * 20000},
            )

            tests["diagnose_v2_bounds_message"] = (
                huge_v2.get("status") == "invalid_request"
            )

            diagnose_tool = next(
                tool for tool in listing.tools
                if tool.name == "diagnose_error_v2"
            )

            tests["diagnose_v2_no_path_parameter"] = (
                "project" not in diagnose_tool.inputSchema.get(
                    "properties", {}
                )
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
