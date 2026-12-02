# Context Optimizer — Version Comparison (V2 as found vs V3 as built)

This comparison is based on the code actually present in
`src/sql_toolkit/context_optimizer.py` at the start of this cycle (394 lines)
and on what Core 01 now implements. Nothing is credited to the previous
version that it does not do.

## What V2 is

`context_optimizer.optimize(project, query, budget, migrations=None)` walks the
project's migration files, extracts objects and relationships through the
incremental cache, keeps the records whose name contains the query string, and
serializes as many of them as fit into a character budget.

Its public surface:

| Symbol | Kind | Consumers |
| --- | --- | --- |
| `optimize(project, query, budget, migrations=None)` | function | `mcp_server.inspect_context`, `error_engine.review` |
| `compact(value)` | function | internal, also exercised by tests |
| `deduplicate(items)` | function | internal |
| `rank(name, query)` | function | internal |
| `main()` / `selftest()` | script entry | `migratex inspect`, `migratex selftest` |

Interfaces it depends on: `project.resolve_project`, `project.MAX_FILE_SIZE`,
`incremental_cache.cached_extract/engine_signature/project_key`.

Limits it enforces: query shape `[a-z0-9_$. -]{1,128}` (after lower-casing),
budget `1500..24000` characters, file size via `MAX_FILE_SIZE`.

## What V2 actually does — and does not do

It genuinely provides: query sanitization, cache reuse, budget-bounded output
with an explicit `truncated` flag, deterministic ordering, and the
`sql_executed`/`database_modified`/`live_database_verified` false flags.

It does **not** provide, and this is the honest baseline:

- intent recognition of any kind (it is a substring match);
- target recognition: `rank()` compares the whole lower-cased query string
  against `name`/`table`, so `public.orders` never matches an object named
  `public.orders` (the query is compared as one string, not as a qualified
  identity);
- schema awareness: no schema field is read or preserved;
- quoting awareness: identifiers are compared after `.lower()`;
- multi-intent handling: one query, one match;
- structured requests;
- requirement identification, ambiguity reporting or coverage statements;
- token counting of any kind (it counts characters);
- language handling beyond ASCII lower-casing;
- any statement that it did not understand the request.

## Component-by-component classification

| Component | Decision | Rationale |
| --- | --- | --- |
| `optimize()` function | **REUSE (unchanged)** | Both consumers (`inspect_context`, `error_engine`) call it. Core 01 is additive; V2 keeps its contract and its two callers. |
| `compact()`, `deduplicate()` | **REUSE (unchanged)** | Still used by V2 and by its tests. |
| `rank()` | **DEPRECATE (not for V3)** | Substring scoring cannot express structural relevance. Core 01 does not import it; Core 02 will replace it with ranked signals. V2 keeps it for its own callers. |
| `selftest()` | **REUSE (unchanged)** | Contributes its 8 cases to `migratex selftest` (103 total). |
| `main()` / CLI `inspect` | **REUSE (unchanged)** | The `inspect_context` MCP tool and `migrivex inspect` keep working. |
| `incremental_cache` integration | **REUSE (planned for Core 07)** | Core 01 never touches the filesystem; Core 07 will reuse this cache rather than invent one. |
| Query sanitization regex | **NOT REQUIRED for V3** | Core 01 has its own bounded validator with explicit refusals; V2's regex stays where it is. |
| Character budget | **EXTEND (planned for Core 05)** | Core 01 has an ordinal `TaskBudget`; byte/token accounting belongs to Core 05. |
| `context_v3.limits.TaskBudget` | **NEW** | Atomic reservations sized for classification. |
| `context_v3.task_model` | **NEW** | Typed, frozen contracts for the V3 pipeline. |
| `context_v3.task_catalog` | **NEW** | Deterministic intent phrases, kind words and requirement templates. |
| `context_v3.task_parser` | **NEW** | Bounded tokenizer, text and structured parsing. |
| `context_v3.task_classifier` | **NEW** | Intent, target, requirement and ambiguity logic. |
| `context_v3.task_engine` | **NEW** | `TaskIntelligenceEngine.analyze`. |
| Motor 01 AST parsing | **REUSE** | `pglast.parse_sql` confirms embedded SQL; no second parser. |
| Preflight Migration State | **REUSE (optional)** | Only when the caller supplies `TaskContext.migrations`, to mark a target as declared. |
| Dependency Graph V2 | **REUSE (exposed only)** | `extract_structured_sql` re-exports it; Core 01 builds no graph. |
| Security Intelligence V2 | **REUSE (planned for Core 03/04)** | Core 01 names security requirement categories; it runs no review. |

No public symbol was removed, renamed or given a different signature. No
compatibility shim was needed.

## What V2 still owns

`optimize()` remains the function the CLI and the `inspect_context` tool call,
with its existing behaviour and exit codes. Core 01 is not wired into those
surfaces in this cycle: integrating it would change what `inspect_context`
returns, which is a Core 08 decision (context assembly), not a Core 01 one.

## Context Optimizer V2 vs V3 (code-based, not invented)

| Capability | V2 (`context_optimizer`) | V3 (`ContextOptimizerV3`) |
| --- | --- | --- |
| Intents | single keyword match | Core 01 classification, multiple intents |
| Targets | substring rank | structural identity match, ambiguity recorded |
| Corpus | AST objects + edges | Core 02 units with evidence, generations |
| Ranking | keyword score | BM25 + personalized PageRank + RRF |
| Expansion | none | Core 03 bounded graph expansion |
| Compression | compact object list | Core 04 structural modes, loss accounting |
| Budget | character cap | Core 05 token budget, groups, recount |
| Evidence | none | Core 06 per-requirement fact verification |
| Cache | per-file AST cache | Core 07 layered, dependency-aware |
| Retrieval | none | Core 07 selective identity retrieval |
| Coverage | `truncated` flag | Core 06 eleven dimensions + assembly fidelity |
| Contract | ad-hoc JSON | versioned, validated JSON schema 1.0 |
| CLI | `migrivex inspect` | `migrivex context-v3` |
| MCP | `inspect_context` | `inspect_context_v3` (both kept) |

V2 is preserved unchanged. V3 does not claim every byte difference is lossless
compression: a smaller V3 view can exist because units were omitted, which
the report states.

What V3 does **not** claim: live database verification, provider token
savings, or agent-capability improvement. Those require measurements this
project does not perform.
