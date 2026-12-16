<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/v2/logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/brand/v2/logo-light.svg">
  <img alt="Migrivex" src="assets/brand/v2/logo-light.svg" width="320">
</picture>

**Understand before you change.**

Local PostgreSQL intelligence for developers and AI coding agents.

![PostgreSQL](https://img.shields.io/badge/PostgreSQL-supported-4169E1)
![Python](https://img.shields.io/badge/Python-3.13-3776AB)
![MCP](https://img.shields.io/badge/MCP-STDIO-39DA91)
![Status](https://img.shields.io/badge/Status-Development-gray)



<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/hero-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/hero-light.svg">
  <img alt="Migrivex architecture: migrations feed six engines that back a Python API, a CLI and an MCP server" src="assets/design-v3/hero-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/v2/metrics-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/brand/v2/metrics-light.svg">
  <img alt="Verified metrics (v0.2.0 snapshot): 2,226 checks, 6 engines, 12 MCP tools, 2,060 unit tests, 261 SQLSTATE conditions, 0 Medium/High Bandit findings" src="assets/brand/v2/metrics-light.svg" width="100%">
</picture>
</div>

<!-- MIGRIVEX-NAV-START -->
<div align="center">

**English** / [Português](README.pt-BR.md)

[Overview](#overview) &nbsp;·&nbsp; [Quick Start](#quick-start) &nbsp;·&nbsp; [Architecture](#architecture) &nbsp;·&nbsp; [MCP Integration](#mcp-integration) &nbsp;·&nbsp; [Security](#security) &nbsp;·&nbsp; [Documentation](docs/README.md)

</div>
<!-- MIGRIVEX-NAV-END -->


---


## Overview

AI coding agents should not have to rediscover your database every time something breaks.

Migrivex analyzes PostgreSQL migrations and provides structured context about database objects, dependencies, security declarations and SQL errors.


## See Migrivex in action

![Migrivex terminal demonstration showing the six engines](assets/demos/terminal.gif)

Each of the six engines over the synthetic Demo Shop project, using the real
`migrivex` CLI and its captured output. No SQL is executed and no database is
contacted.

## Features

Six static engines. Each reads migrations and returns evidence; none executes
SQL or contacts a database.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/engine-01-ast-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/engine-01-ast-light.svg">
  <img alt="PostgreSQL AST: structural facts with file, line and offset evidence" src="assets/design-v3/engine-01-ast-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/engine-02-graph-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/engine-02-graph-light.svg">
  <img alt="Dependency Graph: typed edges, generations and impact" src="assets/design-v3/engine-02-graph-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/engine-03-security-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/engine-03-security-light.svg">
  <img alt="Security Intelligence: declared roles, RLS policies and privilege events" src="assets/design-v3/engine-03-security-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/engine-04-preflight-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/engine-04-preflight-light.svg">
  <img alt="Migration Preflight: one candidate operation and its declared impact" src="assets/design-v3/engine-04-preflight-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/engine-05-context-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/engine-05-context-light.svg">
  <img alt="Context Optimizer: selection, compression and a verified token budget" src="assets/design-v3/engine-05-context-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/engine-06-error-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/engine-06-error-light.svg">
  <img alt="Error Intelligence: reported condition, bounded hypotheses and validated evidence" src="assets/design-v3/engine-06-error-light.svg" width="100%">
</picture>

Supporting modules — Project Resolver, Error Memory, Incremental Cache and
Docker Doctor — add discovery, history, reuse and read-only infrastructure
diagnostics.

### PostgreSQL AST V2

- Statement locations come from the real SQL lexer instead of the parser's
  trivia-inclusive offset. Comments, blank lines, nested block comments,
  BOM, CRLF and multibyte characters are handled explicitly.
- Structural extraction covers tables, columns, primary keys, foreign keys,
  unique and check constraints, indexes (including expression indexes),
  views, materialized views, functions, procedures, triggers, sequences,
  enums, extensions, policies, schemas, ALTER TABLE and DROP.
- Unsupported constructs are reported as `coverage: "limited"` rather than
  silently dropped.
- Every object carries evidence: file, line, column, character offset,
  statement type, object type and location source.

## Validation

- **2,226 automated checks passed locally.**
  - 103 engine selftests (`migrivex selftest`), including 10 Dependency
    Graph V2 structural checks.
  - 63 MCP protocol tests over the stdio transport, covering all twelve
    tools (including `inspect_impact`, `inspect_cycles`,
    `inspect_security_v2`, `inspect_preflight_v2`, `inspect_context_v3` and
    `diagnose_error_v2`) with completeness, condensation consistency,
    construction accounting, response bounding, path rejection and the
    no-live-claim guarantees.
  - 2,060 `unittest` tests: source location, structural coverage, cache
    invalidation, regression suite, packaging/path isolation, Dependency
    Graph V2 tests, the hardening audits (C01–C09, H01–H09, F01–F08,
    R01–R04), the Security Intelligence V2 suites, 128 Migration
    Preflight V2 tests (diagnostics, orchestration, limits, CLI/MCP), 84
    Context Optimizer V3 task-intelligence tests, 80 relevance/ranking tests
    (BM25, personalized PageRank, RRF, exact matching, integration), 60
    context-graph tests (expansion direction, depth, paths, budgets, cycles,
    mandatory context and Core 02 audit regressions), 68 semantic-
    compression tests (facts, modes, deduplication, loss accounting,
    evidence and byte metrics), 58 token-budget tests (counting modes,
    reservation arithmetic, selection, verification), 42 evidence-
    preservation tests (registry, provenance, requirement verification,
    loss attribution, conflict preservation, reference integrity), 59
    cache/retrieval tests (fingerprints, atomic store, invalidation,
    corruption recovery, pagination, stale cursors, cold/warm equivalence),
    29 context-assembly tests (orchestration, JSON contract, serialization,
    cold/warm equivalence, tokenizer-unavailable), 105 Error Intelligence V2
    Cores 01–06 tests, 84 Cores 07–08 tests, and 13 cross-engine
    integration tests.
- 12 MCP tools (the original six plus `inspect_impact`, `inspect_cycles`,
  `inspect_security_v2`, `inspect_preflight_v2`, `inspect_context_v3` and
  `diagnose_error_v2`), exercised over the stdio transport.
- Incremental cache schema V2 with explicit invalidation.
- Character-budget enforcement validated.
- No PostgreSQL execution during analysis.

### Dependency Graph V2

`dependency_graph_v2.py` turns the relationship index into a structural
graph layer:

- Structural identities (no OIDs), conservative resolution, and typed
  relationships including column-level foreign keys.
- Multi-relationship graph with forward/reverse adjacency and shared edge
  records; state edges (RLS, ownership) never form structural cycles.
- Iterative BFS, bidirectional shortest paths, Kosaraju SCCs,
  condensation and dependency-first topological ordering — all bounded
  and explicitly reporting `truncated` with reasons.
- Impact analysis that reports *potential* dependents from historical
  migrations, never guarantees about a live database.

See [docs/architecture/dependency-graph-v2.md](docs/architecture/dependency-graph-v2.md)
for the model, the PostgreSQL/NetworkX traceability matrix, and measured
complexity.

### Security Intelligence V2

The Security Intelligence V2 engine performs static review of *declared*
security configuration across historical migrations:

- **Security State Core** — explicit object identities, generation tracking
  and conservative handling of incomplete migrations.
- **Authorization Core** — role declarations and attributes, memberships,
  object and column privileges, default privileges.
- **RLS Semantic Core** — policy lifecycle, command/mode classification and
  bounded predicate composition.
- **Object / Supabase / Change cores** — function and view security
  attributes, Supabase-specific declarations, and security-relevant
  transitions between migration states.
- **Diagnostic, validation and evidence contracts** — stable rule
  identifiers, bounded serialization and attribute-level provenance.

It never executes SQL and never verifies effective permissions on a live
database. See [Security](#security) and
[docs/security-v2/LIMITATIONS.md](docs/security-v2/LIMITATIONS.md).

## Quick Start

Install from a wheel or a source checkout:

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install .
    .\.venv\Scripts\migrivex.exe selftest

From a source checkout without installing:

    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe -m sql_toolkit selftest

Inspect the synthetic demo project:

    migrivex inspect orders --project examples/demo-shop --budget 1500

The official command is `migrivex`. It keeps the original subcommand syntax:

    migrivex project   --project examples/demo-shop
    migrivex ast       --project examples/demo-shop
    migrivex graph     --project examples/demo-shop
    migrivex index     --project examples/demo-shop
    migrivex inspect   orders --project examples/demo-shop
    migrivex diagnose  --sqlstate 42P01 --target orders --project examples/demo-shop
    migrivex security  orders --project examples/demo-shop
    migrivex preflight --project examples/demo-shop --file supabase/migrations/0001_initial.sql
    migrivex preflight-v2 --project . --candidate migrations/0003_change.sql
    # human-readable report, grouped per statement, with safer patterns:
    migrivex preflight-v2 --project . --format text --postgres-version 150000
    migrivex context-v3 --project . --query orders
    migrivex diagnose-v2 --sqlstate 42P01 --target public.orders
    migrivex memory    init --project examples/demo-shop
    migrivex config    --project examples/demo-shop
    migrivex doctor

The MCP server is exposed as `migrivex-mcp --project <path>` (or
`migrivex mcp --project <path>`). To configure a client, inspect it, or run a
live handshake:

    migrivex mcp tools  --json
    migrivex mcp setup  --client claude-code --project .
    migrivex mcp status --project .
    migrivex mcp doctor --project .

Runtime data (incremental cache and investigation memory) is written to a
per-user data directory, never inside the installed package:

| Platform | Location |
| --- | --- |
| Windows | `%LOCALAPPDATA%\migrivex` |
| Linux / macOS | `$XDG_DATA_HOME/migrivex` (default `~/.local/share/migrivex`) |

Set `MIGRIVEX_DATA_DIR` to override the base directory.

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/architecture-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/architecture-light.svg">
  <img alt="Migrivex architecture: SQL migrations feed six static engines, which back a Python API, a CLI and an MCP server" src="assets/design-v3/architecture-light.svg" width="100%">
</picture>

Each interface selects the engines it needs. No request runs all six engines
obligatorily; a request that supplies no earlier report simply reports the
missing source as a coverage gap.


## Dependency Intelligence

Explore structural relationships between PostgreSQL objects.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture/dependency-graph-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/architecture/dependency-graph-light.svg">
  <img alt="Migrivex PostgreSQL dependency graph" src="assets/architecture/dependency-graph-light.svg" width="100%">
</picture>

The graph represents historical migration declarations, not verified live database state.

## MCP Integration

![Migrivex MCP demonstration](assets/demos/mcp-integration.gif)

> Historical demonstration recorded before PostgreSQL AST V2. The animation
> still shows the six tools, but its timings and payload sizes predate the
> current engine.

Animated replay of validated Claude Code integration results.

Twelve tools are currently available:

- project_summary
- inspect_context
- diagnose_error
- search_dependencies
- inspect_security
- preflight_migration
- inspect_impact — potential dependents of an object from historical
  migrations (`target`, optional `depth`, `limit`)
- inspect_cycles — dependency cycles (SCCs) across the project
- inspect_security_v2 — declared security configuration and historical
  changes (`profile`, optional `limit`)
- inspect_preflight_v2 — consolidated static migration preflight over the
  project's declared history and one candidate (`candidate`, optional
  `postgres_version`, `limit`)
- inspect_context_v3 — bounded, verified context for a query
  (`query`, optional `token_budget`, `use_cache`)
- diagnose_error_v2 — static diagnosis of one reported error over the
  authorized project (`sqlstate`, `message`, `target`)

### `inspect_security_v2`

The Security Intelligence V2 tool reviews *declared* security
configuration — role attributes, object and column privileges, RLS policy
lifecycle, function/view security attributes and Supabase-specific
declarations — plus the historical changes made by migrations.

Arguments:

| Name | Type | Meaning |
| --- | --- | --- |
| `profile` | string | Declared environment profile: `unknown`, `postgresql`, `supabase_managed` or `supabase_self_hosted`. Defaults to `unknown`. |
| `limit` | integer | Maximum findings returned, `1..1000`. Defaults to `100`. |

Example (MCP client request):

    {"name": "inspect_security_v2",
     "arguments": {"profile": "supabase_managed", "limit": 50}}

The response always states `scope: "historical_migrations"` and the
partial-coverage state. It never claims to verify effective permissions
on a live database.

**Partial coverage.** When a parse, byte, file or declaration limit stops
the analysis, the response is marked `truncated` with explicit `reasons`
(for example `byte_limit`, `file_limit`, `edge_limit`). A truncated result
never masquerades as complete.

## Benchmarks

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/v2/metrics-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/brand/v2/metrics-light.svg">
  <img alt="Verified metrics (v0.2.0 snapshot): 2,226 checks, 6 engines, 12 MCP tools, 2,060 unit tests, 261 SQLSTATE conditions, 0 Medium/High Bandit findings" src="assets/brand/v2/metrics-light.svg" width="100%">
</picture>

`scripts/benchmark_migrivex_v2.py` measures each engine and the integrated
pipeline locally; the integrated number is measured directly, not summed from
isolated runs. Token and latency figures are local and indicative, not a
cross-machine guarantee.

Historical demo results (pre-V2, kept for provenance):

| Metric | Result |
| --- | --- |
| Context budget | 1500 characters |
| Returned context | 1467 characters |
| Migration files reused | 1 |
| Files reindexed | 0 |
| Objects matched | 5 |
| Relationships matched | 4 |
| Truncated | true |

Token savings and latency benchmarks are pending and are not claimed.

## Security

Migrivex performs static SQL analysis.

It does not execute PostgreSQL statements or automatically apply database fixes.

Local cache and investigation memory may be written to the per-user data
directory described in [Quick Start](#quick-start).

Historical declarations do not establish effective permissions or live database state.

A clean preflight result does not guarantee safe execution.

Migrivex is not a database security guarantee. It analyzes the SQL text
present in migration files, nothing more.

- It never runs SQL and never opens a database connection.
- It never verifies effective permissions, row-level security enforcement,
  role inheritance or `BYPASSRLS` behavior on a live server.
- Privileges and policies are reported as *declared* in the migrations, not
  as *effective* in any running database.
- Complex policy expressions are not evaluated; only a bounded, conservative
  classification is attempted.
- Coverage is partial by design: unsupported statements are surfaced rather
  than silently ignored, and incomplete historical replay is reported.

A clean preflight-v2 result means no finding was observed and every
coverage domain completed within the model; it is never an upper bound on
the risk of the migration.

See [docs/security-v2/LIMITATIONS.md](docs/security-v2/LIMITATIONS.md) and
[docs/preflight-v2/LIMITATIONS.md](docs/preflight-v2/LIMITATIONS.md) for
the full lists of known semantic and resource limitations.

See [SECURITY.md](SECURITY.md) for the threat model and residual risks.

## Project Status

Migrivex 0.3.0 is an initial development release. It contains six integrated
static engines: PostgreSQL AST V2, Dependency Graph V2, Security Intelligence
V2, Migration Preflight V2, Context Optimizer V3 and Error Intelligence V2.

- Static analysis only; no SQL is executed and no database is contacted.
- Coverage is broad but not exhaustive (see `coverage: "limited"` objects).
- Benchmarks for token usage and latency are not yet reproducible.
- Released under the Apache License 2.0 (see [LICENSE](LICENSE)). Third-party
  dependencies retain their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

---

<div align="center">

**Less repetitive investigation. More understanding.**

Migrivex

</div>
