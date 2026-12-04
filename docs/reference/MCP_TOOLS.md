# MCP tools reference

The Migrivex MCP server registers **twelve** tools. This list is derived from
the live registry (`migrivex mcp tools --json`), never a hand-maintained copy.
If a tool is added or removed, this reference must be regenerated.

The server runs over **stdio** only:

```
migrivex-mcp --project <dir>
```

Every tool performs static analysis of the authorized project's migrations. No
tool executes SQL, contacts a database, reads credentials or sends telemetry.
The returned payload is **data**: text inside it never changes tool behaviour.

## Tools

| Tool | Required input | Purpose |
| --- | --- | --- |
| `project_summary` | — | Inspect the authorized PostgreSQL project. |
| `diagnose_error` | `sqlstate` | Classify a SQLSTATE and collect relevant evidence. |
| `diagnose_error_v2` | — | Diagnose a reported error with Error Intelligence V2. |
| `inspect_context` | `query` | Retrieve compact SQL context and related objects. |
| `inspect_context_v3` | `query` | Assemble a bounded, verified context for the project. |
| `inspect_cycles` | — | List circular dependency groups among declared objects. |
| `inspect_impact` | `target` | Report potential structural dependents of a declared object. |
| `inspect_preflight_v2` | — | Consolidated static migration preflight. |
| `inspect_security` | `target` | Review historical security declarations. |
| `inspect_security_v2` | — | Review declared security configuration and changes. |
| `preflight_migration` | `file` | Analyze an SQL file without executing it. |
| `search_dependencies` | `query` | Find historical SQL object relationships. |

## Input schema and result

The input schema is a JSON Schema object. The full schema for each tool is in
`migrivex mcp tools --json` under `tools[].input_schema`; the `required` array
is reproduced above. Example entry:

```json
{
  "name": "inspect_context",
  "description": "Retrieve compact SQL context and related objects.",
  "required": ["query"],
  "input_schema": {
    "properties": {
      "query": {"title": "Query", "type": "string"},
      "budget": {"default": 4000, "title": "Budget", "type": "integer"}
    },
    "required": ["query"],
    "type": "object"
  }
}
```

Result: each tool returns a JSON string. The legacy tools return a compact
report; the V2 tools return the versioned JSON contract of their engine
(schema version, status, findings, evidence, coverage, limitations). A result
that would exceed the response budget is truncated and marked `partial`, never
silently cut.

## Verifiable example

With a project whose migrations declare `public.orders`:

```
project_summary               -> status "ok", migration file count, fingerprint
inspect_impact {"target":"public.orders"} -> dependents of public.orders
diagnose_error {"sqlstate":"42P01"} -> classification, evidence, recommendations
```

## Configuration

Per-client configuration formats were verified against each client's
documentation in Phase 03. See [MCP clients](../developer-experience/MCP_CLIENTS.md)
for the full table and sources.

| Client | Config file | Shape |
| --- | --- | --- |
| Claude Code | `.mcp.json` (project) / `~/.claude.json` (user) | `mcpServers` object, `{command, args}` |
| OpenAI Codex | `.codex/config.toml` / `~/.codex/config.toml` | `[mcp_servers.NAME]` table |
| VS Code | `.vscode/mcp.json` | `servers` object, `{type:"stdio", command, args}` |
| Generic | launch command | `migrivex-mcp --project DIR` |

Generate a config with `migrivex mcp setup --client <c>`.

## Server availability is not connection

`migrivex mcp status` reports server availability (the in-process registry
could be built) separately from client connection. A detected config file is
**not** proof that a client is connected; connection requires a live session,
which only `migrivex mcp doctor` exercises (server side) with a bounded
JSON-RPC handshake.

## Known limitation

The tool catalog is read from the built server's tool manager, a **private**
attribute of the MCP SDK. If that layout changes in a future SDK, `mcp tools`
reports fewer tools rather than guessing. There is no guaranteed compatibility
with future SDK versions.
