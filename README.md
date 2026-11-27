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
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/v2/hero-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/brand/v2/hero-light.svg">
  <img alt="Migrivex architecture and verified checks" src="assets/brand/v2/hero-light.svg" width="100%">
</picture>
</div>

<!-- MIGRIVEX-NAV-START -->
<div align="center">

**English** / [PortuguÃªs](README.pt-BR.md)

[Overview](#overview) &nbsp;Â·&nbsp; [Quick Start](#quick-start) &nbsp;Â·&nbsp; [Architecture](#architecture) &nbsp;Â·&nbsp; [MCP Integration](#mcp-integration) &nbsp;Â·&nbsp; [Security](#security)

</div>
<!-- MIGRIVEX-NAV-END -->


---


## Overview

AI coding agents should not have to rediscover your database every time something breaks.

Migrivex analyzes PostgreSQL migrations and provides structured context about database objects, dependencies, security declarations and SQL errors.


## See Migrivex in action

![Migrivex terminal demonstration](assets/demos/terminal.gif)

Recorded test results from the synthetic Demo Shop project.

> Historical demonstration. Captured before PostgreSQL AST V2 and Source
> Location Intelligence, so the metrics in the animation are outdated. See
> [Validation](#validation) for current numbers.

## Features




| Engine | Capability |
| --- | --- |
| Project Resolver | Automatic migration discovery |
| PostgreSQL AST | Structural SQL analysis (V2) |
| Source Location Intelligence | Parser-verified line, column and offset |
| Dependency Graph | Object relationships |
| Context Optimizer | Budget-controlled context |
| Error Intelligence | SQLSTATE classification |
| Security Engine | Historical security declarations |
| Error Memory | Local investigation history |
| Incremental Cache | Reuse unchanged migration analysis (schema V2) |
| Migration Preflight | Static migration risk inspection |
| Docker Doctor | Read-only infrastructure diagnostics |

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

- **156 automated checks passed locally.**
  - 93 engine selftests (`migrivex selftest`).
  - 11 MCP protocol tests.
  - 52 `unittest` tests: source location, structural coverage, cache
    invalidation, the regression suite, and 7 packaging/isolated-install
    and path-isolation tests added for the 0.1.1 release.
- 6 MCP tools, exercised over the stdio transport.
- Incremental cache schema V2 with explicit invalidation.
- Character-budget enforcement validated.
- No PostgreSQL execution during analysis.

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
    migrivex memory    init --project examples/demo-shop
    migrivex doctor

The MCP server is exposed as `migrivex-mcp --project <path>` (or
`migrivex mcp --project <path>`).

Runtime data (incremental cache and investigation memory) is written to a
per-user data directory, never inside the installed package:

| Platform | Location |
| --- | --- |
| Windows | `%LOCALAPPDATA%\migrivex` |
| Linux / macOS | `$XDG_DATA_HOME/migrivex` (default `~/.local/share/migrivex`) |

Set `MIGRIVEX_DATA_DIR` to override the base directory.

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture/system-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/architecture/system-light.svg">
  <img alt="Migrivex architecture" src="assets/architecture/system-light.svg" width="100%">
</picture>

    AI Coding Agents / CLI
              |
        MCP Server
              |
      Migrivex Engines
              |
      PostgreSQL AST
              |
      Incremental Cache
              |
      Local SQL Migrations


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

Six tools are currently available:

- project_summary
- inspect_context
- diagnose_error
- search_dependencies
- inspect_security
- preflight_migration

## Benchmarks

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/benchmarks/performance-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/benchmarks/performance-light.svg">
  <img alt="Migrivex engineering validation: 156 checks passed" src="assets/benchmarks/performance-light.svg" width="100%">
</picture>

> Historical demonstration. This chart was generated before PostgreSQL AST V2
> and Source Location Intelligence. It is kept for provenance, not as a
> current benchmark.

Recorded demo results (pre-V2):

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

See [SECURITY.md](SECURITY.md) for the threat model and residual risks.

## Project Status

Migrivex 0.1.1 is an initial development release.

- Static analysis only; no SQL is executed and no database is contacted.
- Coverage is broad but not exhaustive (see `coverage: "limited"` objects).
- Benchmarks for token usage and latency are not yet reproducible.
- A project license has not been added; the copyright holder must confirm it
  before distribution terms are final.

---

<div align="center">

**Less repetitive investigation. More understanding.**

Migrivex

</div>
