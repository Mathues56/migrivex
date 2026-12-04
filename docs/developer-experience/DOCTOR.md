# `migrivex doctor`

```
migrivex doctor [--json] [--deep] [--project DIR]
```

A fast, offline health check. Exit codes: `0` pass, `2` warning, `1` fail.

## What it checks

| Check id | What it establishes |
| --- | --- |
| `runtime.python` | Interpreter version against `>= 3.11`. |
| `package.installed` | Installed metadata exists and agrees with the imported package version. |
| `dependencies.required` | `pglast` and `mcp` are importable. |
| `dependencies.optional` | `tiktoken` presence (absence is a warning, not a failure). |
| `engine.parser` | The PostgreSQL parser is importable. |
| `engines.importable` | All six engines import. |
| `tooling.mcp` | The MCP library is importable. No connection is opened. |
| `tooling.terminal` | Whether colour is enabled and why. |
| `project.directory` | The project path resolves and is a directory. |
| `project.readable` | The project directory can be read. |
| `engine.deep` | `skipped` unless `--deep` is given. |

## States

`pass`, `warning`, `fail`, `skipped`, `not_applicable`.

Each check carries an `id`, `category`, `state`, `summary`, `evidence` and an
optional conditional `recommendation`.

## Import is not function

`engines.importable` proves only that each engine module imports. It is
labelled as such. Use `--deep` to actually run an engine:

```powershell
migrivex doctor --deep
```

`--deep` adds two bounded probes: AST extraction over a fixed statement, and a
full Error Intelligence diagnostic over a structured error. Both are local and
in-memory; neither touches a database. Even the deep error probe reports
`root_cause_verified: false`.

## JSON

```powershell
migrivex doctor --json
```

```text
{
  "tool": "migrivex",
  "command": "doctor",
  "status": "warning",
  "scope": "local",
  "deep": false,
  "counts": {"pass": 6, "warning": 2, "fail": 0,
             "skipped": 1, "not_applicable": 1},
  "checks": [ ... ],          # abbreviated; real output lists every check
  "limitations": ["Import checks do not prove an engine runs; use --deep."],
  "network_accessed": false,
  "credentials_collected": false,
  "telemetry_sent": false,
  "sql_executed": false,
  "database_modified": false
}
```

JSON output never contains ANSI escapes, even on a colour terminal.

## Reading the output

- A `package.installed` warning that metadata says `0.1.1` but the imported
  package says `0.2.0` means a stale install in your environment; reinstall
  from the wheel.
- A `dependencies.optional` warning is expected in a minimal install; it only
  affects exact token counting.
