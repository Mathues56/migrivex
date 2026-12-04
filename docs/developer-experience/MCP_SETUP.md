# MCP setup

```
migrivex mcp setup --client <claude_code|codex|vscode> [--project DIR]
                    [--executable console|absolute] [--write FILE] [--json]
migrivex mcp-setup [--project DIR] [--json]      # Phase 01, prints all clients
```

Prints ready-to-paste STDIO configuration for a client whose format was
verified against that client's own documentation. **A preview is the default**
and nothing is written unless `--write FILE` is given. No token is requested.

Client aliases accepted for `--client`: `claude-code`/`claude`, `codex`,
`vs-code`.

## Supported clients

| Client | File | Shape |
| --- | --- | --- |
| Claude Code | `.mcp.json` (project) or `~/.claude.json` (user) | top-level `mcpServers`, entry `{command, args}` (no `type` means stdio) |
| Codex | `~/.codex/config.toml` (user) or `.codex/config.toml` (project) | table `[mcp_servers.NAME]` with `command`, `args` |
| VS Code | `.vscode/mcp.json` | top-level `servers`, entry `{type: "stdio", command, args}` |

Only STDIO is offered because the installed server (`migrivex-mcp`) exposes
only the stdio transport.

## Executable

- `--executable console` (default) emits the portable `migrivex-mcp` name,
  which works wherever the console script is on `PATH`.
- `--executable absolute` emits the resolved path. If `migrivex-mcp` is on
  `PATH` its absolute path is used; otherwise it falls back to the current
  interpreter with `-m sql_toolkit.mcp_server`. Use this for a virtualenv or
  an environment whose `PATH` the client would not inherit.

## Example output

Claude Code:

```json
{
  "mcpServers": {
    "migrivex": {
      "args": ["--project", "/work/app"],
      "command": "migrivex-mcp"
    }
  }
}
```

Codex:

```toml
[mcp_servers.migrivex]
command = "migrivex-mcp"
args = ["--project", "/work/app"]
```

VS Code:

```json
{
  "servers": {
    "migrivex": {
      "type": "stdio",
      "command": "migrivex-mcp",
      "args": ["--project", "/work/app"]
    }
  }
}
```

## Writing a config (opt-in)

```powershell
migrivex mcp setup --client vscode --write .vscode/mcp.json
```

`--write` only succeeds when all of these hold, otherwise it refuses:

- the destination resolves **inside** `--project` (the containment test runs
  before any directory is created, so a refused path never leaves stray
  directories outside the project);
- no file or symlink already exists at that path;
- the parent directory can be created, and is re-checked to still resolve
  inside the project after creation.

The write is atomic (temp file in the same directory, then `os.replace`). It
never touches a user-global file.

## Validation

Every generated config is parsed back (JSON for Claude Code/VS Code, TOML for
Codex) before it is emitted, so an invalid proposal is never printed. Paths
with spaces and Unicode are JSON/TOML-encoded and verified in the test suite.

## What it will not do

- It does not write a client's global or user config automatically.
- It does not overwrite an existing file.
- It does not request, read or store an API key, token or credential.
- It does not enable SSE, HTTP or WebSocket transports.
- It does not start a connection to validate the config (use `mcp doctor`
  for a live STDIO handshake).
