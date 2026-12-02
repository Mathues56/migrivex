# Migrivex V2 — Engine 05 — Core 07 Report

```
MIGRIVEX V2 | ENGINE 05

Core 01: Task Intelligence
Core 02: Relevance & Ranking
Core 03: Context Graph
Core 04: Semantic Compression
Core 05: Token Budget Intelligence
Core 06: Evidence Preservation
Core 07: Cache & Retrieval Intelligence

Implementation status: complete — 8 new modules, 59 tests, benchmark, docs,
  validated. No earlier engine was rebuilt; the V2 optimizer contract is
  untouched.

Existing cache audit:
  - `incremental_cache.py`: JSON record per content key, sha256 fingerprint
    of (engine signature, project key, filename, content), SCHEMA_VERSION 2,
    atomic temp-file + os.replace write, defensive read, 64 MB ceiling.
    Classification: REUSE the discipline and store shape; EXTEND with typed
    validation, a dependency graph, and bounded eviction.
  - `paths.cache_directory()`: per-user platform path, overridable.
    REUSE unchanged.
  - `project.resolve_project()`: symlink-safe migration discovery.
    REUSE unchanged for retrieval scope.
  - `context_optimizer.py` (V2 path): NOT_REQUIRED; not modified.
  - `mcp_server.py`, `cli.py`: no cache consumer change; no new tool.

Reused components:
  incremental_cache's atomic-write discipline and JSON-per-key layout;
  project.resolve_project for file/link safety; Motor 01 postgres_ast.extract
  and Motor 02 through the existing relevance corpus; Core 02 ranking and Core
  06 evidence for retrieval scope and cold/warm equivalence.

Implemented cache layers:
  STRUCTURAL (AST objects per file, keyed by filename + content + engine
  version), TASK (classification per request), TOKENS (count per text +
  method + encoding + mode), EVIDENCE (validation summary per selected set).

Deferred cache layers (with reasons, not forgotten):
  corpus (rebuilt from cached structural records), lexical index (depends on
  query terms), ranking (query/budget-dependent), compressed representation
  (mode/task-dependent), budget selection (window/tokenizer-dependent), final
  report (query-dependent — reuse would answer the wrong question).

Core 06 retention investigation:
  Fact Retention 0.215 was driven by two budget-pressure scenarios rendering
  299 and 867 facts under a 100–400 token window — insufficient budget, not a
  retrieval defect, and never hidden. Mandatory Requirement Retention 0.381
  came from categories that are UNSATISFIED because the source genuinely
  lacks the fact (no RLS state in a query-only task) plus UNSUPPORTED
  categories with no fact spec, each counted separately by scenario in the
  Core 06 benchmark. Evidence Retention 0.906 reflected unit omission in the
  same pressure scenarios. Denominators differ per metric and per scenario;
  they were compared only where the denominator and meaning matched. No
  ground truth was altered and no defect in Core 06 retrieval was found; the
  numbers were correctly reported as internal retention, not ground truth.

Cache identity:
  sha256 of a canonical payload containing engine version, schema version,
  the migration history digest, and — per layer — the request, the selected
  set, or the counting method. Migration order is preserved; the file name
  and its content digest both enter the key. A project is hashed before
  becoming a namespace, so no raw path and no cross-project sharing.

Fingerprint validation:
  sort_keys for mappings, list order preserved, NaN refused, depth capped at
  32, bytes capped. A fingerprint proves content equality, never authorship.

Project isolation:
  Namespaces are `v3/<project hex>/<layer>/`. A `../` project name is refused
  at CacheKey construction; no user string is joined into a path. Verified by
  test and by a symlink test.

Invalidation:
  Declared upstream graph per layer; a stored dependency whose digest changed
  is INVALIDATED, one that cannot be proved now is STALE, no stored
  dependencies is STALE. A change to migration content or engine version is
  global for the project; a tokenizer change invalidates only token counts.

Dependency-aware invalidation:
  Implemented conservatively and honestly. Selective invalidation is claimed
  only where a rule is declared; otherwise the fallback is global. Perfect
  incremental invalidation is not claimed.

Atomicity:
  Temp file in the same directory, then os.replace. An interrupted write
  leaves the previous record or none; an oversized entry is BYPASSED, never
  written truncated.

Concurrency:
  File-level atomic replace only. No inter-process lock or compare-and-swap;
  two writers to one key both produce valid records, last replace wins. Safe
  for an idempotent key, not claimed safe under a hostile concurrent writer.

Corruption handling:
  Invalid JSON → CORRUPTED; newer schema → INCOMPATIBLE; key mismatch → MISS;
  oversized file → CORRUPTED; I/O/permission → UNAVAILABLE. Every case
  rebuilds, never crashes, never accepts silently. Tested.

Cache security:
  Persisted records are untrusted: schema, key, layer, project, payload shape
  and dependency shape are all validated on read. No pickle, no eval, no
  execution of retrieved content. No credentials, tokens, private keys or
  unnecessary raw SQL are stored.

Storage limits:
  max_entries, max_total_bytes, max_entry_bytes, max_reads, max_writes,
  max_evictions, max_comparisons, max_work, max_migrations,
  max_payload_depth. Eviction is oldest-first by mtime with a path tie-break,
  capped, and reports overflow rather than looping.

Selective retrieval:
  Exact-match filters by kind, name, schema, subobject, generation,
  signature, migration, requirement, evidence file, quoted. Deterministic
  identity order. No BM25, no PageRank, no engine re-run.

Pagination:
  Cursor carries (snapshot digest, offset, limit). A cursor from another
  snapshot is refused (UNAVAILABLE, stale_cursor); limit is clamped; scope
  cannot be widened. Pagination walks the stable order without rebuilding.

Evidence retrieval:
  Reuses Core 02 units and Core 06 identity space. A located unit does not by
  itself satisfy a requirement — that stays Core 06's fact check. Expressions
  absent from the sources are never claimed.

Partial result handling:
  Partial upstream coverage is carried through the scope and never presented
  as complete; the retrieval coverage states whether it examined everything
  and why not.

Token count cache:
  Keyed by text + method + encoding + mode, so an ESTIMATED count can never
  satisfy an EXACT lookup. A changed counting method is INVALIDATED. A failed
  tokenization is never stored as zero — nothing is written for it.

Evidence validation cache:
  Keyed by the selected set, so a validation over a larger context is not
  reused to declare a subset intact. Tested (superset ≠ subset).

Resource accounting:
  One CacheLimits shared across a batch; eviction counted separately; a
  successful write is not a hit. Lookup, validation and eviction are counted.

Determinism:
  Sorted identity order, sorted eviction, canonical fingerprints. Identical
  inputs produce byte-identical structural payloads (tested).

Cold/warm semantic equivalence:
  PASS — identical facts, selected units, ranking order, requirement statuses
  and coverage between cold and warm passes. Any difference would be a
  failure; none was found.

Cold cache latency: ~13 ms median per two-file history (includes the write).
Warm cache latency: ~3.5 ms median for the same two files (reuse).
Fingerprint overhead: included in both; not subtracted.
Cache hit rate: 0.5 for a cold-then-warm pair per file (1 miss, 1 hit);
  reported with the denominator (hits + misses), None when nothing looked up.
Reconstructions avoided: 2 per two-file warm pass; 60 for the 60-migration
  scenario.
Storage bytes: bounded; under a 8 KB pressure limit, 22 records evicted,
  7,974 bytes remaining, no overflow.
Fact Retention: unchanged from Core 06 (1.0 in every non-pressure scenario;
  budget-pressure scenarios reported as such). Not a cache metric.
Evidence Retention: unchanged from Core 06 (0.906 pooled; pressure-driven).
Mandatory Requirement Retention: unchanged from Core 06 (0.381 pooled;
  unsatisfied + unsupported, per scenario).
  These three are carried through and not altered by caching; the cold/warm
  equivalence asserts they are identical.

Benchmark:
  scripts/benchmark_cache_retrieval_v3.py — 13 scenarios × 5 repeats,
  medians + spread, hit rate with denominator, reconstructions avoided,
  traced peak memory, observed statuses per scenario, and a cold/warm
  equivalence assertion that must pass.

New tests: 59 (tests/test_context_v3_cache_retrieval.py)
Total tests: 1,829
Selftests: 103
MCP regression: 47 stdio checks over 10 tools, unchanged
Ruff: clean (src tests scripts)
Bandit: 0 High; the 5 LOW reviewed findings in SECURITY.md are unchanged and
  none is in context_v3; scripts/check_bandit.py passes
Dependency integrity: pip check clean; no new production dependency; no lock
  file, no tokenizer
Wheel validation: wheel and sdist built in a temp dir; twine check PASSED for
  both; 44 context_v3 modules present; no cache, credential or temp files in
  the distribution; installed in an independent venv without tiktoken and
  exercised there (cold miss, warm hit, identical payloads)

Known limitations:
  Fingerprint is integrity not authenticity; concurrency is atomic replace
  without a cross-process lock; invalidation is conservative not perfect;
  structural key is per-file not sub-file; final reports/ranking/compression/
  budget are not cached; retrieval is exact-match only and scoped to the
  admitted snapshot; eviction is oldest-first, not frequency-aware;
  hit_rate is None for an empty run; benchmark is synthetic in a temp cache.

Modified files:
  src/sql_toolkit/context_v3/cache_model.py (new)
  src/sql_toolkit/context_v3/cache_identity.py (new)
  src/sql_toolkit/context_v3/cache_store.py (new)
  src/sql_toolkit/context_v3/cache_invalidation.py (new)
  src/sql_toolkit/context_v3/retrieval_model.py (new)
  src/sql_toolkit/context_v3/retrieval_index.py (new)
  src/sql_toolkit/context_v3/retrieval_engine.py (new)
  src/sql_toolkit/context_v3/cache_engine.py (new)
  src/sql_toolkit/context_v3/__init__.py (exports)
  tests/test_context_v3_cache_retrieval.py (new)
  scripts/benchmark_cache_retrieval_v3.py (new)
  docs/context-v3/CACHE_RETRIEVAL_CORE.md, CACHE_CONTRACT.md,
    INVALIDATION_POLICIES.md, RETRIEVAL_CONTRACT.md,
    V2_ENGINE_05_CORE_07_REPORT.md (new)
  docs/context-v3/ARCHITECTURE.md, ROADMAP.md, REFERENCE_RESEARCH.md,
    BENCHMARK_METHODOLOGY.md, LIMITATIONS.md (updated)
  CHANGELOG.md, README.md, README.pt-BR.md

Remaining blockers: none for Core 07.

Next core: Context Assembly

SQL executed: NO
Database modified: NO
External AI APIs used: NO
New production dependencies: NO
Git commit: NO
Git push: NO
Release published: NO
```
