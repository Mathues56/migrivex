# Migrivex V2 — Engine 05 | Final Report

```
MIGRIVEX V2 | ENGINE 05 | FINAL REPORT

Core 01: Task Intelligence
Core 02: Relevance & Ranking
Core 03: Context Graph
Core 04: Semantic Compression
Core 05: Token Budget Intelligence
Core 06: Evidence Preservation
Core 07: Cache & Retrieval
Core 08: Context Assembly

Overall engine status: COMPLETE

Unified orchestrator:
  ContextOptimizerV3().optimize(project, request, *, context, options,
  tokenizer, security, preflight) runs the eight cores in order over one
  shared ContextLimits. optimize_document() serializes and validates the
  versioned JSON contract. It calls the existing engines; it rebuilds none.

Retention investigation:
  Re-read Core 07's report and the Core 06 numbers. Fact Retention 0.215 was
  driven by two budget-pressure scenarios (299 and 867 facts under a 100–400
  token window) — insufficient budget, reported as such. Mandatory
  Requirement Retention 0.381 came from categories that are UNSATISFIED
  because the source lacks the fact (a policy with RLS never enabled) plus
  UNSUPPORTED categories with no fact spec, counted per scenario. Evidence
  Retention 0.906 reflected unit omission in the same pressure scenarios.
  Denominators differ per metric and per scenario and were compared only
  where meaningful. No defect in Core 06 retrieval was found; no ground truth
  was altered; 100% recall is not required or claimed for negative fixtures.
  The investigation was, in fact, performed in Core 07 and is restated here.

Evidence feedback:
  Bounded. The orchestrator summarizes, per unmet requirement, whether the
  fact is recoverable from the admitted sources and which facts are missing.
  It does not silently replay the pipeline: a genuinely absent fact is
  reported unrecoverable and not retried. Attempts are bounded by
  ContextLimits.max_recovery_attempts.

Global resource accounting:
  One ContextLimits bounds files, units, facts, work, output bytes, recovery
  attempts and sections. Per-core reports keep their own counts (units
  examined, comparisons, iterations, recounts); the result records budget
  and compression resources. A cache HIT is recorded as a cache decision,
  not as zero work. Timing is kept on the in-memory result and excluded from
  the contract so serialization is deterministic.

Context assembly:
  assembly_engine builds ordered sections (task, targets, structural,
  dependencies, security, integrity, migration, historical, evidence, unmet,
  coverage, limitations, resources) and verifies them against the reports.
  Mandatory sections are always present; an unmet mandatory requirement
  always surfaces. Fidelity problems become coverage reasons.

JSON contract:
  Version 1.0, validated after serialization (validate_document): required
  keys, schema/engine identity, status enum, mandatory false flags, section
  kinds, budget mode consistency (an estimate never claims a verified limit
  or exact tokens), coverage/reason consistency.

Serialization:
  Compact, deterministic (sort_keys). Bounded in UTF-8 bytes with structural
  reduction (mandatory sections kept, marked partial) and a minimal valid
  fallback; if the minimal document exceeds the limit, ContractError is
  raised rather than emitting an invalid or oversized payload.

Python API:
  sql_toolkit.context_v3.ContextOptimizerV3 — optimize / optimize_document.
  Exported alongside every Core 01–07 contract.

CLI integration:
  migrivex context-v3 --project . --query "..." [--token-budget N]
  [--max-output-bytes N] [--count-mode estimated|exact|byte_only] [--cache]
  [--cache-root DIR] [--security] [--preflight] [--no-recovery].
  Exit codes: 0 complete, 2 partial/empty/resource/tokenizer-unavailable,
  1 invalid/unrecoverable. The existing CLI is preserved; V2 untouched.

MCP integration:
  inspect_context_v3(query, token_budget=4096, use_cache=False). Operates on
  the authorized project only, validates parameters, bounds the response,
  propagates partial coverage, distinguishes estimate from exact count,
  accepts no path parameter, never executes SQL. The returned context is
  treated as untrusted data, never instructions.

Registered MCP tools: 11 (10 preserved + inspect_context_v3)

Backward compatibility:
  context_optimizer.optimize, inspect_context, the Error Engine, the CLI and
  Motor 01–04 contracts are unchanged. No public feature removed.

Cache semantic equivalence: PASS — delivered sections and requirement
  statuses are identical cold vs warm.

Offline operation: YES — no network, no model download, no tokenizer bundled.

Integrated benchmark:
  scripts/benchmark_context_optimizer_v3.py — 6 fixtures, ground truth
  declared before running, medians + spread over 7 repeats.

Cold latency: ~12–21 ms per fixture (median), all stages + serialization.
Warm latency: ~7–14 ms per fixture (median), structural layer reused.
Original bytes: full structural rendering, 752–2154 bytes per fixture.
Optimized bytes: assembled view, 2197–3810 bytes — larger because it adds
  mandatory coverage/limitations/requirements metadata. Not a reduction
  claim; baseline and assembled are reported separately.
Byte reduction: not claimed (different quantities).
Estimated token reduction: not claimed (no exact tokenizer; estimates only).
Exact token reduction: not measured (no bundled tokenizer).
Precision@K / Recall@K: not reported (no labelled relevance set for V3).
Fact Recall / Evidence Recall / Mandatory Requirement Recall: carried through
  unchanged from each core; the cold/warm equivalence proves caching does not
  alter them. In positive fixtures the satisfiable mandatory requirements are
  satisfied; in the negative fixture TASK-RLS-STATE is correctly unsatisfied.
Detected omissions: every deliberately withheld item in the fixtures is
  detected (missing RLS state → UNSATISFIED + unmet section).
Undetected omissions: none in the declared fixtures; detection of unknown
  losses is not claimed.
Budget violations: none — the tight-budget run stays within limits and is
  reported partial.

New tests: 29 unittest (tests/test_context_v3_assembly.py) + 7 new MCP checks
Total tests: 1,858 unittest
Selftests: 103
MCP regression: 54/54 checks passed over stdio, 11 tools registered
Total automated checks: 2,015 (1,858 + 103 + 54)
Ruff: clean (src tests scripts)
Bandit: 0 High, 0 Medium; 8 reviewed Low (2 subprocess wrappers, 1 predicate
  keyword, 3 contract-mode literals); scripts/check_bandit.py passes
Dependency integrity: pip check — no broken requirements
Wheel validation: migrivex-0.1.1-py3-none-any.whl built; twine PASSED; 49
  context_v3 modules present; no cache/log/credential/pyc files
Source distribution: migrivex-0.1.1.tar.gz built; twine PASSED
Isolated installation: installed in a fresh venv without tiktoken; Python API
  exercised (contract valid, no-live-claim flags false); CLI and MCP entry
  points present

Known limitations:
  COMPLETE_WITHIN_MODEL is not database verification; recovery summarizes
  rather than replays; JSON is byte-bounded with reduction; timing excluded
  from the contract; no provider tokenizer; integrated latency on small
  fixtures is dominated by fixed cost; retrieved context is untrusted data.

Modified files:
  src/sql_toolkit/context_v3/assembly_model.py (new)
  src/sql_toolkit/context_v3/assembly_engine.py (new)
  src/sql_toolkit/context_v3/context_contract.py (new)
  src/sql_toolkit/context_v3/context_engine.py (new)
  src/sql_toolkit/context_v3/cli.py (new)
  src/sql_toolkit/context_v3_cli.py (new)
  src/sql_toolkit/context_v3/__init__.py (exports)
  src/sql_toolkit/cli.py (context-v3 command; B603 line shift)
  src/sql_toolkit/mcp_server.py (inspect_context_v3)
  scripts/test_mcp.py (11 tools, 7 new checks)
  scripts/check_bandit.py (documented false positives; cli line shift)
  scripts/benchmark_context_optimizer_v3.py (new)
  tests/test_context_v3_assembly.py (new)
  docs/context-v3/CONTEXT_ASSEMBLY_CORE.md, JSON_CONTRACT.md, CLI_AND_MCP.md,
    INTEGRATED_BENCHMARK.md, INVENTORY.json (new)
  docs/V2_ENGINE_05_FINAL_REPORT.md (new)
  docs/context-v3/ARCHITECTURE.md, ROADMAP.md, VERSION_COMPARISON.md,
    BENCHMARK_METHODOLOGY.md, LIMITATIONS.md (updated)
  ROADMAP.md, CHANGELOG.md, README.md, README.pt-BR.md, SECURITY.md

Remaining P0/P1 blockers: none.

Deferred P2 improvements:
  Precision@K/Recall@K with a labelled set; a bundled exact tokenizer for
  token-reduction measurement; sub-file structural cache granularity;
  cross-process cache locking; a real agent-task evaluation.

Motor 05 completion decision: COMPLETE — all eight cores implemented,
  orchestrated, validated, documented and distributed; positive fixtures keep
  their satisfiable mandatory requirements satisfied; negative fixtures
  detect and propagate the loss.

SQL executed: NO
Database modified: NO
Live database verified: NO
External AI APIs used: NO
Independent audit performed: NO
New production dependencies: NO
Git commit: NO
Git push: NO
Release published: NO

Next engine: Error Intelligence V2
```
