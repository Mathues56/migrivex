# Preflight V2 — CLI and MCP

Both surfaces run the same engine over the same authorized project and emit
the same validated JSON contract. Neither executes SQL, connects to a
database or verifies live state.

## CLI

```
migrivex preflight-v2 --project . --candidate 0003_change.sql
```

The V1 command `migrivex preflight` is unchanged and still dispatches to
`migration_preflight.py inspect`.

### Arguments

| Argument | Required | Meaning |
| --- | --- | --- |
| `--project` | yes | Trusted local project root |
| `--candidate` | no | `.sql` file inside the project's single migration directory; defaults to the last migration in filename order |
| `--postgres-version` | no | Declared server version, e.g. `150000` |
| `--max-findings` | no | Finding limit (default 20000) |
| `--max-response-bytes` | no | Response byte budget (default and maximum 190000) |
| `--max-cores` | no | Core limit, 1–8 (default 8) |
| `--max-work` | no | Analysis work budget (default 500000) |

The candidate is always removed from the history list, so it is never
counted twice. A project with one migration is analyzed with an empty
history; the result then reports an unknown dependency domain rather than a
clean one.

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Analysis complete within the model, no finding, no CRITICAL |
| `1` | Internal failure: unreadable project, invalid arguments, response budget that cannot carry the metadata, or a contract violation |
| `2` | Analysis produced findings, or completed only partially, or found a CRITICAL issue |
| `3` | Input could not be analyzed: no candidate, unreadable/empty migration set, out-of-directory candidate |

Exit `0` means "no finding was observed and every domain completed within
the model". It does **not** mean the migration is safe. The response always
states whether coverage is complete and always sets
`highest_observed_severity_is_upper_bound` to `false`.

## MCP

One tool is added: `inspect_preflight_v2`. The nine existing tools are
unchanged, for a total of ten.

```
inspect_preflight_v2(candidate: str | None = None,
                     postgres_version: int | None = None,
                     limit: int = 2000) -> str
```

- Runs against the project the server was started with; there is no path
  parameter.
- `candidate` must be a bare filename inside the project's single
  discovered migration directory. Absolute paths, `..` components, nested
  paths, symlinks and anything resolving outside the directory are rejected.
- `limit` must be an integer in `1..20000`; `postgres_version` must be an
  integer in `90000..999999` when supplied.
- The payload carries `tool: "sql-toolkit-preflight-v2"` and `candidate`.

Any rejection returns a `blocked` payload with `sql_executed`,
`database_modified`, `live_database_verified` and
`independent_audit_performed` all `false`.

The result is bounded to 190000 UTF-8 bytes before it is returned; a result
that cannot fit is reported as `response_bytes_limit`.
