# MCP doctor

```
migrivex mcp doctor [--project DIR] [--timeout SECONDS] [--json]
```

Runs a bounded, local STDIO handshake against the Migrivex server and reports
what it actually observed. Nothing leaves the machine.

## What it checks

| Check | Meaning |
| --- | --- |
| `mcp.project` | the project directory exists and is readable |
| `mcp.protocol` | the client protocol version the probe will declare |
| `mcp.launch` | the server process started |
| `mcp.handshake` | a JSON-RPC `initialize` request returned a valid result |
| `mcp.capabilities` | the server declares the `tools` capability |
| `mcp.tools_list` | `tools/list` returned a non-empty, well-formed listing |
| `mcp.tools_schema` | every tool declares an `inputSchema` |
| `mcp.shutdown` | the process was terminated (returncode recorded) |
| `mcp.budget` | the probe stayed within its time budget |

## How it launches

The probe starts `python -m sql_toolkit.mcp_server --project <DIR>` as a
controlled subprocess:

- an explicit argument list, never a shell (`shell=False`);
- the command is never read from a config file;
- a bounded timeout (`--timeout`, 0–120 s, default 15 s);
- stdout is read on a worker thread so a slow server cannot block the probe;
- each response line is capped (`MAX_LINE_BYTES`) and total capture is capped
  (`MAX_CAPTURE_BYTES`);
- the process is terminated, then killed if it does not stop.

The handshake clock starts **after** the process launches, so the server's
first-import cost never consumes the response budget.

## What it never does

- No `shell=True`.
- No SQL executed, no database accessed.
- No network connection opened during the default diagnosis.
- No credentials read or requested.
- Only the methods `initialize` and `tools/list` are ever sent.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | every check passed |
| `2` | one or more warnings |
| `1` | a failure (handshake, invalid JSON-RPC, timeout, shutdown) |

## Failure cases

| Observed | `mcp.jsonrpc` evidence |
| --- | --- |
| server never replies | `timeout_seconds` |
| server exits early | `server_exited` |
| non-JSON line | `invalid_json` |
| wrong envelope | `invalid_envelope` |
| listing malformed | `invalid_tools` |
