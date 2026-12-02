# MIGRIVEX V2 — ARCHITECTURE OVERVIEW

Migrivex V2 is six static engines over a project's declared PostgreSQL
migrations. Every engine reads migration text and produces evidence; none
executes SQL, contacts a database, or modifies anything.

```text
                 migration text (on disk or in memory)
                                │
        ┌───────────────────────┼───────────────────────────┐
        ▼                       ▼                           ▼
  Engine 01 AST          Engine 03 Security          Engine 04 Preflight
  (structural facts)     (declared config)           (migration risk)
        │                       │                           │
        ▼                       ▼                           ▼
  Engine 02 Graph  ─────────────┴───────────────►  Engine 05 Context
  (dependencies)                                   (bounded retrieval)
                                │
                                ▼
                      Engine 06 Error Intelligence
               (parse → classify → cause → correlate → resolve
                → validate → assemble → contract → serialize)
```

## Engines

| # | Engine | Input | Output |
| --- | --- | --- | --- |
| 01 | PostgreSQL AST V2 | one SQL source | object/statement facts |
| 02 | Dependency Graph V2 | project migrations | nodes, edges, generations |
| 03 | Security Intelligence V2 | project migrations | declared-security findings |
| 04 | Migration Preflight V2 | history + candidate | risk / diagnostic JSON |
| 05 | Context Optimizer V3 | project + query | bounded, verified context |
| 06 | Error Intelligence V2 | error text/object + optional reports | diagnostic JSON 1.0 |

## Data flow rules

1. **Facts travel, causes do not.** An engine hands another a fact it
   established (a table is declared, an edge exists); it never hands a
   conclusion.
2. **Optional reports stay optional.** Engine 06 runs with no AST, graph or
   context; the missing source becomes a coverage gap (`not_run`, `unknown`,
   `some_sources_unavailable`), never a silent "complete".
3. **No engine reimplements another.** Engine 06 calls the earlier engines'
   public entry points; it does not re-parse SQL or rebuild a graph.
4. **Budgets are one-way.** The caller's diagnostic budget is the outer
   envelope; each stage derives its own limit from it downward.

## What "complete" means here

A diagnosis is `complete_within_model` when it is internally complete for the
evidence supplied. It is **not** a confirmed root cause, a verified live
database state, or a guaranteed resolution. The word is always qualified.

## Package layout

```text
src/sql_toolkit/
    postgres_ast.py            Engine 01
    dependency_graph_v2.py     Engine 02
    security_v2/               Engine 03
    preflight_v2/              Engine 04
    context_v3/                Engine 05
    error_v2/                  Engine 06
    cli.py                     unified CLI (all engines)
    mcp_server.py              unified MCP server (12 tools)
```

## Compatibility

V1 modules (`error_engine.py`, `dependency_graph.py`,
`context_optimizer.py`, `security_engine.py`,
`migration_preflight.py`) remain intact and callable. V2/V3 add alongside;
nothing is rerouted silently.
