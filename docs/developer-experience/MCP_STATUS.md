# MCP status and tools

```
migrivex mcp status [--project DIR] [--json]
migrivex mcp tools  [--project DIR] [--json]
```

## `mcp status`

Reports the state of the Migrivex MCP server and the config files it can find.
It keeps **server availability** strictly separate from **client connection**.

| Field | Meaning |
| --- | --- |
| `server_available` | the tool registry could be built in-process |
| `client_connected` | always `false` — no live session is inspected |
| `transport` | `stdio` |
| `protocol_version` | the MCP SDK's current protocol version |
| `tool_count` | number of registered tools |
| `config_targets` | known config files under the project and whether a `migrivex` entry is present |
| `reason` | present when the server cannot use the project, e.g. `Project directory does not exist` or `No migration directory found` |

A project the server cannot build against (a missing directory, or no
resolvable migration directory) is a **reported state**, not a crash: the
command returns a clean JSON document with `server_available: false`, an empty
catalog, and a `reason`. Likewise, an invalid `migrivex.json` in the current
directory blocks the `mcp` subcommands with `{"reason": "invalid_config"}`,
matching how the engine commands refuse an unusable config.

Exit codes: `0` server available, `2` registry unavailable.

A detected config file is **not** proof a client is connected. The report says
so explicitly in its `limitations` list.

## `mcp tools`

Derives the catalog from the tools the server actually registers — there is no
parallel hand-maintained list. For each tool it reports the name, description,
input schema, and required arguments.

```json
{
  "command": "mcp tools",
  "count": 12,
  "registry_source": "live",
  "transport": "stdio",
  "launch": {"command": "migrivex-mcp", "args": [], "resolved_from": "console_script"},
  "tools": [
    {
      "name": "inspect_context",
      "description": "Retrieve compact SQL context and related objects.",
      "required": ["query"],
      "input_schema": {"properties": {}, "required": ["query"], "type": "object"}
    }
  ]
}
```

The registry is read from the built server's tool manager. If the MCP SDK
changes that private layout, `mcp tools` reports **fewer** tools rather than
guessing — it is honest about what it could read.
