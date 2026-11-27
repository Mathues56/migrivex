<div align="center">

<img src="assets/brand/logo.png" width="110" alt="Migrivex logo">

# Migrivex

**Understand before you change.**

Local PostgreSQL intelligence for developers and AI coding agents.

![PostgreSQL](https://img.shields.io/badge/PostgreSQL-supported-4169E1)
![Python](https://img.shields.io/badge/Python-3.13-3776AB)
![MCP](https://img.shields.io/badge/MCP-STDIO-39DA91)
![Status](https://img.shields.io/badge/Status-Development-gray)

[Overview](#overview) |
[Features](#features) |
[Quick Start](#quick-start) |
[Architecture](#architecture) |
[Benchmarks](#benchmarks) |
[Security](#security)

</div>

---

**English** | [Portugues](README.pt-BR.md)

## Overview

AI coding agents should not have to rediscover your database every time something breaks.

Migrivex analyzes PostgreSQL migrations and provides structured context about database objects, dependencies, security declarations and SQL errors.


## See Migrivex in action

![Migrivex terminal demonstration](assets/demos/terminal.gif)

Recorded test results from the synthetic Demo Shop project.

## Features

| Engine | Capability |
| --- | --- |
| Project Resolver | Automatic migration discovery |
| PostgreSQL AST | Structural SQL analysis |
| Dependency Graph | Object relationships |
| Context Optimizer | Budget-controlled context |
| Error Intelligence | SQLSTATE classification |
| Security Engine | Historical security declarations |
| Error Memory | Local investigation history |
| Incremental Cache | Reuse unchanged migration analysis |
| Migration Preflight | Static migration risk inspection |
| Docker Doctor | Read-only infrastructure diagnostics |

## Validation

- 104 automated checks passed locally.
- 6 MCP tools tested with Claude Code and DeepSeek.
- Persistent incremental caching validated.
- Character-budget enforcement validated.
- No PostgreSQL execution during analysis.

## Quick Start

Current Windows development workflow:

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe src/sql_toolkit/cli.py selftest

Inspect the synthetic demo project:

    .\.venv\Scripts\python.exe src/sql_toolkit/cli.py inspect orders --project examples/demo-shop --budget 1500

## Architecture

![Migrivex architecture](assets/architecture/system.svg)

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

![Migrivex dependency graph](assets/architecture/dependency-graph.svg)

The graph represents historical migration declarations, not verified live database state.

## MCP Integration

![Migrivex MCP demonstration](assets/demos/mcp-integration.gif)

Animated replay of validated Claude Code integration results.

Six tools are currently available:

- project_summary
- inspect_context
- diagnose_error
- search_dependencies
- inspect_security
- preflight_migration

## Benchmarks

![Migrivex validation report](assets/benchmarks/performance.svg)

Recorded demo results:

| Metric | Result |
| --- | --- |
| Context budget | 1500 characters |
| Returned context | 1467 characters |
| Migration files reused | 1 |
| Files reindexed | 0 |
| Objects matched | 5 |
| Relationships matched | 4 |
| Truncated | true |

Token savings and latency benchmarks are pending.

## Security

Migrivex performs static SQL analysis.

It does not execute PostgreSQL statements or automatically apply database fixes.

Local cache and investigation memory may be written.

Historical declarations do not establish effective permissions or live database state.

A clean preflight result does not guarantee safe execution.

## Roadmap

- [x] PostgreSQL AST
- [x] Dependency Graph
- [x] Context Optimizer
- [x] Error Intelligence
- [x] Security Engine
- [x] Incremental Cache
- [x] Migration Preflight
- [x] Universal CLI
- [x] MCP protocol
- [x] Claude Code integration
- [ ] Codex integration validation
- [ ] Reproducible benchmarks
- [ ] Security audit
- [ ] Python packaging
- [ ] Public release

## Project Status

Migrivex is under active development.
Final license and public release are pending.

---

<div align="center">

**Less repetitive investigation. More understanding.**

Migrivex

</div>







