# CLI reference

Derived from the real implementation (`src/sql_toolkit/cli.py` and each
command's own parser). Run `migrivex <command> --help` for the authoritative
form. All commands are static: none executes SQL or contacts a database.

```
migrivex [--version] <command> [arguments...]
```

`--version` prints `migrivex 0.3.0`.

Commands are dispatched in one of two ways: **in-process** (developer and CI
commands) or as a **subprocess module** (engine commands). Subprocess commands
also honour `migrivex.json` by filling `--project`/`--migrations` (see
[Configuration](CONFIGURATION.md)); an explicit flag always wins.

## Developer commands (in-process)

### `migrivex doctor`

```
migrivex doctor [--json] [--deep] [--project DIR]
```

Diagnose the local installation: interpreter, package metadata, dependencies,
parser, engine importability, MCP library, terminal colour, project directory.

- `--json` — machine-readable output.
- `--deep` — also run bounded functional probes (PostgreSQL AST and Preflight).
- `--project DIR` — project to inspect (read-only).

Exit: `0` all pass, `2` warnings, `1` failure.

### `migrivex info`

```
migrivex info [--json]
```

Show installed engines, CLI commands, MCP tools and contracts. Exit `0`.

### `migrivex init`

```
migrivex init [--project DIR] [--migrations DIR] [--apply] [--json]
```

Detect the project layout and propose a minimal `migrivex.json`. Nothing is
written unless `--apply` is given; it never overwrites an existing file.

### `migrivex config`

```
migrivex config [--project DIR] [--json]
```

Show and validate a project's `migrivex.json`. Read-only; the file is never
repaired. Exit: `0` valid, `2` missing, `1` invalid.

### `migrivex cache`

```
migrivex cache [--json]
```

Describe the local analysis cache (read-only).

### `migrivex mcp-setup`

```
migrivex mcp-setup [--project DIR] [--json]
```

Print MCP client configuration for every supported client at once (Phase 01).
For one client, use `migrivex mcp setup`.

## Engine commands (subprocess)

Each engine command accepts `--project` (and, where noted, `--migrations`).
With a `migrivex.json` in the current directory, `--project` is filled
automatically and a single recorded migration directory is filled as
`--migrations`.

### `migrivex project`

```
migrivex project --project DIR [--migrations DIR]
```

Project discovery: migration directory, file count, source bytes, fingerprint.

### `migrivex ast`

```
migrivex ast [--project DIR] [--migrations DIR] [--limit N]
```

PostgreSQL AST extraction. The top-level CLI runs `analyze` for you (it injects
the subcommand the parser module exposes), so `migrivex ast --project DIR`
prints structural objects with file, line, column and offset evidence and a
coverage statement. `migrivex selftest` runs the engine's internal checks.

### `migrivex graph`

```
migrivex graph [--project DIR] [--migrations DIR] [--limit N]
               {selftest,index,search,structure,topology,cycles,impact,path} [query]
```

Dependency Graph V2. Subcommands cover index build, search, structural view,
topological order, cycles, impact and path reconstruction.

### `migrivex security`

```
migrivex security [--project DIR] [--migrations DIR] [--limit N]
                  {selftest,audit,inspect} [query]
```

Security Intelligence on declared configuration: roles, RLS, policies,
privileges. Declarations only; it never verifies effective permissions.

### `migrivex preflight-v2`

```
migrivex preflight-v2 --project DIR [--candidate FILE]
                      [--postgres-version N] [--format {json,text}]
                      [--max-findings N] [--max-response-bytes N]
                      [--max-cores N] [--max-work N]
```

Consolidated Migration Preflight V2 over the project's history and one
candidate migration (the last by default). By default it emits the versioned
risk and diagnostic JSON contract.

- `--format text` prints a readable report instead: a verdict, risks grouped
  per statement with the SQL, "safer pattern" hints (for example
  `CREATE INDEX CONCURRENTLY`), and a separate list of analysis notes that
  are not risks in your SQL. Exit codes are identical in both formats.
- `--postgres-version 150000` (for example) lets version-dependent rules be
  answered precisely and removes several "assumed worst case" findings.

### `migrivex context-v3`

```
migrivex context-v3 --project DIR --query QUERY
                    [--token-budget N] [--max-output-bytes N]
                    [--count-mode {estimated,exact,byte_only}]
                    [--cache] [--cache-root DIR] [--security] [--preflight]
                    [--no-recovery]
```

Assemble a bounded, verified context for a query. `--count-mode exact`
requires an identified tokenizer; without one, counts are estimated or bytes.

### `migrivex diagnose-v2`

```
migrivex diagnose-v2 [--sqlstate CODE] [--message TEXT] [--target NAME]
                     [--schema S] [--table T] [--column C] [--constraint N]
                     [--severity LEVEL] [--structured FILE]
                     [--max-output-bytes N] [--json]
```

Error Intelligence V2. Diagnoses a reported error (SQLSTATE and/or message)
and returns hypotheses, evidence and conditional recommendations. Root causes
are hypotheses with a confidence, never verified causes.

## CI command (in-process)

### `migrivex ci`

```
migrivex ci [--project DIR] [--migrations DIR] [--base REV] [--head REV]
            [--policy {report-only,fail-on-high,fail-on-critical}]
            [--fail-on-incomplete] [--max-findings N]
            [--format {json,summary,sarif}] [--output FILE]
            [--json-report FILE] [--sarif FILE]
            [--write-step-summary] [--annotations] [--json]
```

Review the migrations changed between two revisions.

| Flag | Default | Effect |
| --- | --- | --- |
| `--base` | `HEAD~1` | Base revision |
| `--head` | `HEAD` | Head revision |
| `--policy` | `report-only` | Gate mode |
| `--fail-on-incomplete` | off | Escalate partial coverage to a violation |
| `--format` | `json` | Report written to `--output` (or stdout) |
| `--json-report` | — | Always write the machine JSON here |
| `--sarif` | — | Also write a SARIF 2.1.0 log |
| `--annotations` | off | GitHub annotations (on **stderr**) |
| `--write-step-summary` | off | Append to `$GITHUB_STEP_SUMMARY` |

Exit codes: `0` passed, `1` setup error, `2` policy violation, `3` partial,
`4` usage error. JSON on stdout stays clean; annotations go to stderr.

## MCP server

### `migrivex mcp`

```
migrivex mcp --project DIR
```

Starts the stdio MCP server. The subcommands `setup`, `status`, `doctor` and
`tools` are recognised when the first argument is one of them (see
[MCP status](../developer-experience/MCP_STATUS.md)).

```
migrivex mcp setup --client <claude_code|codex|vscode> [--project DIR]
                   [--executable console|absolute] [--write FILE] [--json]
migrivex mcp status [--project DIR] [--json]
migrivex mcp doctor [--project DIR] [--timeout S] [--json]
migrivex mcp tools  [--project DIR] [--json]
```

## Utility

### `migrivex selftest`

```
migrivex selftest
```

Run every engine's internal self-test. Takes no arguments. Exit `0` when all
pass.

## Output and exit conventions

- JSON output is compact, sorted and ASCII-safe; it never contains ANSI codes.
- Operational diagnostics go to stderr so stdout stays parseable.
- Exit codes are documented per command above; the stable CI contract is
  `0/1/2/3/4`.
