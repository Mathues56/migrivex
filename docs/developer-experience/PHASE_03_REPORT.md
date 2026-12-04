# Developer Experience — Phase 03 Report

MCP Setup Intelligence. Builds on the Phase 01 `mcp-setup` proposal instead of
duplicating it, and adds a live registry, a status view and a controlled
handshake probe. No engine, contract, version or migration was changed.

## Commands

| Command | Purpose |
| --- | --- |
| `migrivex mcp setup --client <c> [--project DIR] [--executable console\|absolute] [--write FILE] [--json]` | One client's STDIO config; preview by default. |
| `migrivex mcp status [--project DIR] [--json]` | Server availability, transport, protocol, tool count, config targets. |
| `migrivex mcp doctor [--project DIR] [--timeout S] [--json]` | Bounded live STDIO handshake with controlled subprocess. |
| `migrivex mcp tools [--project DIR] [--json]` | Tool catalog from the live registry. |

`migrivex mcp --project DIR` still launches the server; the new subcommands are
recognised only when the first argument is `setup`, `status`, `doctor` or
`tools`.

## Audit outcome

- **REUSE**: `mcp_setup.py` generation for the three clients; the `cli.py`
  `mcp` dispatch path; `serialization`, `diagnostics.Style`,
  `configuration.atomic_write`; `mcp.create_server` for the registry.
- **EXTEND**: `mcp_setup.py` gained client aliases, `detect_targets`, and
  `--executable` resolution; `cli.py` gained `_run_mcp`; `check_bandit.py`
  reviewed set gained 3 same-class findings; `SECURITY.md` count updated.
- **NEW**: `developer/mcp_runtime.py`, `developer/mcp_commands.py`,
  `tests/test_developer_mcp.py`.

## Clients and formats

Verified against each client's current documentation (`MCP_CLIENTS.md`
records sources): Claude Code `.mcp.json` (`mcpServers`), Codex
`.codex/config.toml` (`[mcp_servers.x]`), VS Code `.vscode/mcp.json`
(`servers`, `type: stdio`). Generic clients launch `migrivex-mcp --project`.

## Security posture

- Subprocess launched with an explicit argument list, `shell=False`; the
  command is never read from a config file.
- Line cap, capture cap, timeout, thread-read stdout, guaranteed terminate/kill.
- `--write` containment is decided **before** any directory is created, and
  re-checked after; a refused path leaves nothing outside `--project`.
- Never overwrites; atomic write.
- No credentials, no telemetry, no network during default diagnosis, no SQL.

## Defects found and fixed in this phase

1. **`mcp status` crashed with a traceback** when the project was missing, not
   a directory, or had no resolvable migration directory (`create_server`
   raised `ValueError`). It now reports `server_available: false` with a
   `reason` and returns a clean JSON document (exit `2`).
2. **`--write` created directories outside the project before refusing.** The
   parent `mkdir(parents=True)` ran before the containment check, so a
   traversal such as `--write ../../x/y.json` left a directory outside the
   root even though the write itself was refused. Containment is now decided
   before directory creation and re-verified after.
3. **`mcp` subcommands silently ignored an invalid `migrivex.json`** in the
   current directory, unlike the engine commands, which block on it. The
   subcommands now refuse with `{"reason": "invalid_config"}`, consistently.

## Verification

| Check | Result |
| --- | --- |
| unittest | **2225** (2221 + 4 regression tests) |
| selftest | 103 / 103 |
| MCP regression | ok, 12 tools |
| ruff | clean |
| bandit | 0 High/Medium, gate exit 0 |

## Honest limits

- `mcp status` never claims a client is connected; connection needs a live
  session, which `mcp doctor` provides for the server side only.
- `mcp tools` reads a private SDK attribute; a layout change yields fewer
  tools rather than a guess.
- `mcp doctor` launches the server through the current interpreter with the
  package made importable via `PYTHONPATH`; a fully installed interpreter
  needs no adjustment.

## Boundaries

Version 0.2.0 unchanged. No commit, push, tag change, or PyPI publication.
No SQL executed; no database contacted; no credentials collected; no telemetry.
