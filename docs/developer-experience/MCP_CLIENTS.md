# MCP clients

Formats below were verified against each client's own current documentation.
Sources are recorded; nothing here is invented.

## Claude Code

- **Sources:** `https://code.claude.com/docs/en/mcp` (redirect target of
  `docs.claude.com/en/docs/claude-code/mcp`).
- **Files:** `.mcp.json` at the project root, or `~/.claude.json` at user scope.
- **Shape:** top-level `mcpServers` object; each key is a server name; entry
  has `command` and optional `args`, `env`, `timeout`.
- **Transport:** stdio when no `type` is present. Remote entries must declare
  `"type": "http" | "sse" | "ws"` and a `url`.
- **Notes:** project-scoped `.mcp.json` servers require approval on first use.
  Environment expansion (`${VAR}`, `${VAR:-default}`) is supported in
  `command`, `args`, `env`, `url`, `headers`.

```json
{
  "mcpServers": {
    "migrivex": { "command": "migrivex-mcp", "args": ["--project", "/work/app"] }
  }
}
```

## OpenAI Codex

- **Sources:** `https://developers.openai.com/codex/config-reference`
  (redirects to `https://learn.chatgpt.com/docs/config-file/config-reference`).
- **Files:** `~/.codex/config.toml` (user) or `.codex/config.toml` (project).
- **Shape:** a table `[mcp_servers.<name>]` with `command`, `args`, and
  optional `cwd`, `env`, `env_vars`, `startup_timeout_sec`,
  `tool_timeout_sec`, `enabled_tools`, `disabled_tools`, `enabled`.
- **Transport:** stdio when `command` is set; streamable HTTP entries use
  `url` instead.

```toml
[mcp_servers.migrivex]
command = "migrivex-mcp"
args = ["--project", "/work/app"]
```

## VS Code

- **Sources:** `https://code.visualstudio.com/docs/copilot/reference/mcp-configuration`.
- **Files:** `.vscode/mcp.json`.
- **Shape:** top-level `servers` object; each entry has `type`, `command`,
  optional `args`, `cwd`, `env`, `envFile`, `dev`, `sandbox`, `sandboxEnabled`.
- **Transport:** `"type": "stdio"` for local command servers.
- **Notes:** an optional top-level `inputs` array holds sensitive values
  (`promptString`, `pickString`, `command`) referenced as `${input:id}`. These
  are rejected when forwarded to Copilot sessions, and `.vscode/mcp.json` uses
  the editor-managed format.

```json
{
  "servers": {
    "migrivex": { "type": "stdio", "command": "migrivex-mcp", "args": ["--project", "/work/app"] }
  }
}
```

## Generic MCP clients

Any client that speaks the Model Context Protocol over stdio can launch the
server directly, with no config format required:

```
migrivex-mcp --project /work/app
```

(or `python -m sql_toolkit.mcp_server --project /work/app`).

The transport is stdio; the protocol version the bundled SDK reports is shown
by `migrivex mcp status`. There is no HTTP/SSE/WebSocket endpoint.

## Compatibility matrix

| Client | Config file | Transport | Verified |
| --- | --- | --- | --- |
| Claude Code | `.mcp.json`, `~/.claude.json` | stdio | yes |
| OpenAI Codex | `.codex/config.toml`, `~/.codex/config.toml` | stdio | yes |
| VS Code | `.vscode/mcp.json` | stdio | yes |
| Generic | launch command | stdio | yes |

## Limitations

- Only the stdio transport is offered; the server exposes no network transport.
- Clients are documented, not bundled: Migrivex emits a config, it does not
  install or configure the client for you.
- A client may apply its own approval step before using a project-scoped
  server (Claude Code does), so a written config is not proof of a connection.
