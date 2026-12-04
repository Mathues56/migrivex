# Engine 04 — Migration Preflight

Analyzes one candidate migration against the declared history and returns a
consolidated risk and diagnostic JSON contract. Never executes migrations or
SQL; never infers real lock duration.

- **Python:** `sql_toolkit.preflight_v2.MigrationPreflightEngine(limits).analyze(history, candidate)`
- **MCP adapter:** `sql_toolkit.preflight_v2.mcp_adapter.preflight_v2(project, candidate=...)`
- **CLI:** `migrivex preflight-v2 --project DIR [--candidate FILE]`
- **MCP:** `inspect_preflight_v2`
- **Deep docs:** [preflight-v2 architecture](../preflight-v2/ARCHITECTURE.md),
  [JSON contract](../preflight-v2/JSON_CONTRACT.md),
  [limits](../preflight-v2/LIMITATIONS.md)

## Responsibility

Run eight cores in order over one historical snapshot and one isolated
candidate: migration state → operation intelligence → dependency graph →
impact → compatibility → integrity → lock/execution risk → security impact →
risk & diagnostic.

## Input

- `history` — ordered `(filename, source)` pairs (never including the
  candidate).
- `candidate` — one `(filename, source)` pair.
- `context` — optional `postgres_version`, `supabase_context`.

## Output

A versioned payload (`schema_version`, `engine`, `scope`, `status`,
`highest_observed_severity`, `coverage`, `sources`, `summary`, `findings`,
`resource_usage`, `limitations`, and mandatory verification flags).

Each finding carries `finding_id`, `rule_id`, `dimension`, `severity`,
`confidence`, `subject`, `message`, `evidence` (file/line/column/offset),
`recommendations`.

## Capabilities

- Operation classification, dependency impact, type compatibility, declared
  constraint/integrity checks.
- Documented lock classification (table-lock, rewrite, scan rules) — a rule
  set, not a measured duration.
- Security impact correlation and snapshot comparison.
- Candidate isolation: the candidate is never counted in its own history.

## Contracts and evidence

The validator (`validate_response`) re-checks the serialized payload against
the contract; a violating payload is rejected, not returned. `coverage` reports
each domain's state (`COMPLETE_WITHIN_MODEL`, `PARTIAL`, `UNKNOWN`,
`NOT_RUN`, …). `highest_observed_severity_is_upper_bound` is always `false`.

## Limitations

- **Historical order** may not be reconstructable from filenames alone; the
  result states the limitation rather than assuming an order.
- `coverage_complete: false` on thin histories (one or two files) — a "no
  findings" result on such input is not a safety guarantee.
- Lock analysis is documented rules, not measured timing; no runtime claims.
- Never executes the migration; never verifies live state.
