# Engine 05 Final Report (Core 01 cycle)

```text
MIGRIVEX V2 | ENGINE 05 | CONTEXT OPTIMIZER V3

Previous optimizer audit:
  Existing version: src/sql_toolkit/context_optimizer.py (V2, 394 lines)
  Public surface: optimize(project, query, budget, migrations=None),
    compact(), deduplicate(), rank(), selftest(), main()
  Internal consumers: mcp_server.inspect_context, error_engine.review
  CLI: `migrivex inspect` -> context_optimizer.py ["inspect"]
  MCP: inspect_context(query, budget)
  Cache: incremental_cache.cached_extract / engine_signature / project_key
  Selection: whole-query substring match (rank() == exact / suffix /
    substring of the lower-cased query against name and table)
  Ranking: ordinal 300/200/100 by string relationship only
  Token counting: none (character budget 1500..24000)
  Resource limits: query regex [a-z0-9_$. -]{1,128}, budget range,
    MAX_FILE_SIZE per file
  Tests: tests/test_ast_v2.py::CompactnessTests + V2 selftest (8 cases)

Existing version capabilities:
  cache reuse, budget-bounded output with explicit `truncated`,
  deterministic ordering, sql_executed/database_modified false flags.
  It has no intent, target, schema, quoting, multi-intent, structured
  request, requirement, ambiguity, coverage, token or language logic.

Reused components:
  context_optimizer.optimize/compact/deduplicate/selftest/main (unchanged),
  pglast.parse_sql via Motor 01, Motor 04 MigrationStateOrchestrator
  (optional, only to mark a target as declared), Motor 02
  extract_structured (exposed only, never called by Core 01).

Extended components:
  Character budget concept -> ordinal TaskBudget (byte/token work deferred
  to Core 05).

Replaced components:
  rank() substring scoring is deprecated for V3 (kept for V2 callers);
  Core 02 will replace it.

External references:
  Aider (repomap/PageRank concept), Context Mode (BM25/RRF concepts),
  Repomix (token cache/budget visibility), Microsoft LLMLingua
  (hierarchical budget). Repository landing pages only; no source file of
  these projects was opened, executed or copied.

License review:
  Aider Apache-2.0, Repomix MIT, LLMLingua MIT — concepts only.
  Context Mode Elastic License 2.0 (source-available): concepts only,
  no code, identifier or schema copied; recorded in
  docs/context-v3/REFERENCE_RESEARCH.md.

Core 01: Task Intelligence — IMPLEMENTED
Core 02: Relevance & Ranking — PENDING
Core 03: Context Graph — PENDING
Core 04: Semantic Compression — PENDING
Core 05: Token Budget — PENDING
Core 06: Evidence Preservation — PENDING
Core 07: Cache & Retrieval — PENDING
Core 08: Context Assembly — PENDING

Implementation status: src/sql_toolkit/context_v3/ with 7 modules
  (limits, task_model, task_catalog, task_parser, task_classifier,
  task_engine, __init__). 84 tests, 1 benchmark, 7 documents.
Registered task intents: 14 declared, 12 catalogue-reachable
  (structural_inspection, dependency_analysis, security_review,
  rls_review, authorization_review, migration_preflight,
  compatibility_review, integrity_review, lock_risk_review,
  error_investigation, historical_inspection, context_retrieval),
  plus general_query and unknown as fallbacks.
Supported languages: English and Portuguese (bounded marker vocabulary),
  `unknown` otherwise. Not language identification.
Structured requests: accepted (intent/intents, targets, include_history,
  include_dependencies, sqlstate, candidate, migration,
  postgres_version); unknown fields rejected; take priority over text.
Target recognition: qualified (schema.table[.column]), quoted, or
  introduced by a lead word; kind only from an adjacent kind word;
  schema never assumed; quoted parts keep case; duplicates collapse.
Ambiguity handling: unqualified_name, schema_not_stated, missing_target,
  missing_error_code, embedded_sql_present, untrusted_instruction_text.
Required context classification: MANDATORY / SUPPORTING / OPTIONAL /
  UNKNOWN, with 62 stable requirement templates across 14 intents.
Resource accounting: local atomic TaskBudget (10 resources), 11 limits,
  refusal on input that does not fit, partial coverage on truncation.
Input security: 16,384 chars / 65,536 bytes, control characters rejected,
  embedded SQL confirmed by pglast and treated as data,
  instruction text reported and unable to change the result.
Evidence tracking: every intent term and target carries field/term/
  offset/end; nothing is synthesized.
Determinism: identical input gives an identical payload apart from
  duration_ms; asserted by tests and by the benchmark.
Benchmark: scripts/benchmark_task_intelligence_v3.py — 10 scenarios,
  3-24 ms per classification, 18-75 KB tracemalloc peak, all measured
  runs deterministic, budget_pressure reported rules_limit+targets_limit.
New tests: 84
Total tests: 1,462
Selftests: 103 across 9 modules (unchanged)
MCP regression: 47/47 over stdio, 10 tools (unchanged)
Ruff: clean (src, tests, scripts)
Bandit: 0 High, 0 Medium; 5 reviewed Low findings unchanged
Dependency integrity: pip check clean
Wheel validation: migrivex-0.1.1 wheel + sdist, twine PASSED,
  7 context_v3 modules present, no caches, isolated install verified
Known limitations: request-only classification, no context selected,
  bounded bilingual vocabulary, no semantic understanding, no confidence
  percentages, no live database contact; see docs/context-v3/LIMITATIONS.md
Modified files:
  added  src/sql_toolkit/context_v3/{__init__,limits,task_model,
         task_catalog,task_parser,task_classifier,task_engine}.py
  added  tests/test_context_v3_task_intelligence.py
  added  scripts/benchmark_task_intelligence_v3.py
  added  docs/context-v3/{ARCHITECTURE,REFERENCE_RESEARCH,
         VERSION_COMPARISON,TASK_INTELLIGENCE_CORE,
         BENCHMARK_METHODOLOGY,ROADMAP,LIMITATIONS}.md
  edited CHANGELOG.md, README.md, README.pt-BR.md, ROADMAP.md
Remaining blockers: none for Core 01. Core 02 is intentionally not started.

Next core: Relevance & Ranking

SQL executed: NO
Database modified: NO
External AI APIs used: NO
New production dependencies: NO
Git commit: NO
Git push: NO
Release published: NO
```
