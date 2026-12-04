# Troubleshooting

Problems actually encountered while building and using Migrivex, with the safe
fix for each. None of these suggested actions destroys data or executes SQL.

## `migrivex` command not found

The console script is not on `PATH`.

- Reinstall in the active environment: `pip install -e .` (source) or the
  wheel.
- Or run from a checkout: `python -m sql_toolkit --version`.
- Verify: `migrivex doctor` reports the interpreter and package location.

## Python too old

`migrivex doctor` fails explicitly on a lower interpreter. Migrivex requires
**≥ 3.11**. Create a newer virtualenv; do not patch around the check.

## Parser missing (ImportError / no `pglast`)

`pglast` is a runtime dependency. Install it: `pip install "pglast==7.24"`. If
`migrivex doctor` reports the parser unavailable, the AST engine cannot run;
every engine that depends on structure will report incomplete coverage rather
than guessing.

## Invalid `migrivex.json`

The command exits `1` with a reason on stderr such as
`Config is not valid JSON` or `Config migration_directories must be strings`.
Fix the file by hand; `migrivex config --project DIR` shows the exact problem.
`migrivex` never repairs or rewrites the config.

## Migration directory not found

`resolve_project` raises "No migration directory found". Check that the
project has one of the known layouts (`supabase/migrations`, `migrations`,
`db/migrations`, `database/migrations`, `sql/migrations`) or pass
`--migrations DIR` pointing inside the project.

## Ambiguous project (multiple migration directories)

"No unique migration directory" or "Multiple migration directories" means more
than one candidate was found. Pass `--migrations DIR` to choose one. A config
with multiple `migration_directories` is **not** auto-injected for this reason.

## MCP handshake fails in `mcp doctor`

`mcp doctor` launches `python -m sql_toolkit.mcp_server --project DIR` as a
controlled subprocess. A failure shows a check such as
`The server closed the stream before replying` (`server_exited`). Common causes:

- the server import fails (a missing dependency) — run `migrivex doctor`;
- the project directory has no resolvable migration directory — the server
  exits before the handshake. Check with `migrivex mcp status --project DIR`
  (it reports a `reason` instead of crashing).

## MCP timeout

`mcp doctor --timeout 30` raises the budget (max 120 s). The clock starts after
the process launches, so a slow first import is not the cause; a hung server is.
The probe always terminates or kills the process.

## Invalid JSON on stdout

Some commands print an operational note. Those notes go to **stderr** by
design, so stdout stays pure JSON. If you see mixed output, you are merging the
streams; redirect them separately (`2>notes.txt`). `migrivex ci --annotations`
writes workflow commands to stderr for exactly this reason.

## `ci` reports `setup-error`

The revision could not be resolved or the project has no migration directory.
Check the base/head (a shallow clone may lack the base commit) and the project
layout. `reason` in the JSON names the cause; run with a full checkout
(`fetch-depth: 0` in GitHub Actions).

## Git history insufficient (shallow clone)

`migrivex ci` marks the change set `partial` with `reasons: ["shallow_history"]`
when the base commit is not an ancestor in the available history. Fetch more
history (`git fetch --unshallow` or `fetch-depth: 0`) for a complete review.

## Partial analysis

`status: "partial"` / `coverage_complete: false` is not an error — it means a
domain could not be fully examined. It is never reported as a pass. Raise
limits (`--max-findings`, `--max-output-bytes`) or supply more history if you
need fuller coverage.

## Unsupported SQL construct

`CREATE DOMAIN`, `CREATE TYPE ... RANGE` and similar appear as
`kind: "other"` (named after the pglast class) and are listed in
`coverage.limited`. They are surfaced, not silently dropped. There is no
semantic kind for them yet; treat them as manually reviewed.

## Cache

`migrivex cache` describes the on-disk cache read-only and never deletes
anything. Runtime data lives under `%LOCALAPPDATA%\migrivex` (Windows) or
`~/.local/share/migrivex`; override with `MIGRIVEX_DATA_DIR`. If a stale cache
concerns you, move the directory aside rather than deleting it blindly.
