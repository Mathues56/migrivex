# Engine 03 — Security Intelligence

Reviews **declared** security configuration in migrations: roles, RLS
enablement, policies, privileges and security-definer functions. It never
verifies effective live permissions and never contacts a database.

- **Python:** `sql_toolkit.security_v2.mcp_adapter.security_review_v2(project, profile=...)`
- **CLI:** `migrivex security --project DIR {audit,inspect}`
- **MCP:** `inspect_security`, `inspect_security_v2`
- **Deep docs:** [security-v2 architecture](../security-v2/ARCHITECTURE.md),
  [security-v2 limitations](../security-v2/LIMITATIONS.md)

## Responsibility

Report what the migration text *declares* about access control, with evidence,
and flag declared changes the caller should review.

## Input

A project directory and an optional environment `profile`.

## Output

A report with `status`, `current_findings`, `historical_changes`, `examined`,
`complete`, `reasons`, `severity_counts_before_serialization` and mandatory
verification flags (`sql_executed: false`, `live_database_verified: false`).

## Capabilities

- RLS declarations, policy declarations, role membership, privilege grants,
  security-definer declarations.
- Historical change view between declared states.
- Evidence per finding; inconclusive domains reported, not guessed.

## Contracts

Findings cite the declaration that produced them. Two independent axes
(severity, confidence) are kept; a finding with unknown confidence is not
"safe". The engine reports `complete: false` with `reasons` when a domain
could not be examined rather than implying a clean result.

## Limitations

- **Declared, not effective.** A finding is a declaration observation; it is
  never a claim that a production system is vulnerable, and absence of a
  finding is never a claim that a database is secure.
- On a single-snapshot dataset the engine may return `partial` with
  `examined: 0` (reasons such as `rls:source_missing`,
  `change:source_missing`) when it cannot reconstruct the state to examine.
  Those cases are **not evaluable**, not clean.
- No effective-permission verification; no live RLS testing.

## Evaluation note

In Phase 05 the tested single-snapshot Supabase examples returned
`partial`/`examined: 0`, so their declared RLS/policy cases were recorded as
`not-evaluable`, not as recall misses. See
[Ground truth](../../docs/evaluation/GROUND_TRUTH.md).
