# Engine 05 Final Report (Core 04 cycle)

```text
MIGRIVEX V2 | ENGINE 05

Core 01: Task Intelligence — implemented (previous cycle).
Core 02: Relevance & Ranking — implemented (previous cycle).
Core 03: Context Graph — implemented (previous cycle).
Core 04: Semantic Compression — implemented in this cycle.

Implementation status:
  Core 04 complete and validated. Cores 05–08 not implemented. Baseline
  preserved: all 1,602 pre-existing tests still pass; 1,663 total.

RLS evidence investigation:
  Root cause found in two places, both real defects:
  (1) The AST pass reports a policy unqualified while the graph node is
      qualified, so the two never merged; `_normalize` then dropped the
      unqualified AST record (which carried the location) in favour of the
      qualified graph node (which carried none).
  (2) Motor 02 was fed one concatenated string named "history.sql", so any
      edge evidence it could supply named a synthetic file.
  Fixed: files are fed one at a time through one shared Motor 02 collector,
  so edge evidence names the real migration file; `_normalize` now merges
  the unqualified record's evidence into the survivor instead of discarding
  it; and a node the AST never located takes its evidence from its own graph
  edges. No evidence is fabricated and none is borrowed from a similarly
  named object. `tests/test_context_v3_compression.py` asserts a policy now
  carries evidence naming the real file.

Graph coverage propagation:
  Undescribable graph nodes now count as `undescribed_relations` and make
  Core 03 coverage incomplete (`undescribed_relation_omitted`); an
  unparseable file yields `graph_partial:<file>` rather than nullifying the
  graph. Compression receives those truncations and does not report a partial
  graph as complete.

Structural normalization:
  Facts come from AST V2 (columns, constraints, index shape, policy
  attachment), Preflight's reconstructed state (column type, modifiers,
  array bounds, NOT NULL, default) and Motor 02 edges (foreign keys, view
  references, policy roles, RLS state, schema membership, expression
  columns). Quoted identifiers keep case; a missing value is `unknown`, never
  false; no parser and no graph engine is written.

Representation modes:
  structured_full, compact, reference, identity_only. Protection overrides a
  requested narrowing; the decision and its reason are recorded.

Semantic deduplication:
  By structural identity (kind, schema, name, subobject, signature,
  generation) and fact key, plus origin. The same fact from two engines is
  kept with both origins; only a repeated (fact, origin) is removed.

Historical compression:
  Generations stay distinct; CREATE→DROP→CREATE stays three declarations.
  No historical event is collapsed.

Security compression:
  Policies, roles, RLS state and grants are kept as declared. USING and
  WITH CHECK are not rendered as expressions because no engine exposes them;
  expression *columns* are recorded and never invented.

Optional Security/Preflight integration:
  Preflight's SchemaState is accepted when the caller supplies it and is the
  only source of column types. Security V2 is not run to compress; its
  diagnostics are not elevated to vulnerabilities, and that absence is
  documented.

Mandatory fact protection:
  Units linked to a MANDATORY requirement render at STRUCTURED_FULL. A
  dropped protected unit makes coverage incomplete
  (`mandatory_context_unfulfilled`).

Evidence protection:
  Evidence is carried per unit and in every fact; the RLS gap above is
  closed and tested.

Loss accounting:
  A closed set of loss kinds; duplicate removal, representation substitution,
  omissions, limit truncation and preserved conflicts are distinguished.
  Information absent from the engine is not counted as a compression loss.

Conflict preservation:
  Two facts with the same subject/attribute but different values are both
  kept and reported as `conflicting_fact_preserved`.

Resource accounting:
  One CompressionLimits budget: units, facts, comparisons, transformations,
  evidence, results, output bytes (UTF-8, on a character boundary) and work.
  Hard limits are never exceeded; truncation is specific and the valid
  partial rendering is kept.

Determinism:
  Byte-identical output and stable unit order across runs; the benchmark
  asserts it for every strategy and scenario.

Original bytes: 40,648 (aggregated over the twelve scenarios).
Compressed bytes: 20,875.
Byte reduction: 48.6 % (compact and task-aware; structured full 0.7 %).

Fact Recall: 1.000 (every scenario without a budget truncation).
Evidence Recall: 1.000.
Mandatory Requirement Recall: 1.000.

Benchmark:
  scripts/benchmark_semantic_compression_v3.py — twelve scenarios, four
  strategies, 3.4–116 ms, traced peak up to 467 KB, all deterministic,
  truncations only under the deliberately constrained budget scenario. Bytes
  and characters only; no token count and no agent-quality claim.

New tests: 61
Total tests: 1,663
Selftests: 103
MCP regression: 47 stdio checks over 10 tools, unchanged
Ruff: clean (src tests scripts)
Bandit: 0 Medium, 0 High (5 Low, pre-existing and reviewed in SECURITY.md);
  scripts/check_bandit.py passes
Dependency integrity: pip check clean; no new production dependency
Wheel validation: wheel and sdist built in a temp dir, twine check PASSED for
  both, all 24 context_v3 modules present, installed in an independent venv
  and CompressionEngine exercised there

Known limitations:
  Synthetic fixtures only; reduction is relative to the full rendering of the
  same units, not to source SQL; column types require Preflight state; USING
  /WITH CHECK expressions and index predicates are not available from any
  engine and are never invented; bytes and characters are not tokens; a
  protected unit costs bytes by design.

Modified files:
  src/sql_toolkit/context_v3/compression_model.py (new)
  src/sql_toolkit/context_v3/structural_normalizer.py (new)
  src/sql_toolkit/context_v3/semantic_deduplicator.py (new)
  src/sql_toolkit/context_v3/representation_catalog.py (new)
  src/sql_toolkit/context_v3/compression_rules.py (new)
  src/sql_toolkit/context_v3/compression_engine.py (new)
  src/sql_toolkit/context_v3/__init__.py (exports)
  src/sql_toolkit/context_v3/relevance_corpus.py (per-file graph evidence,
    evidence-preserving normalization)
  src/sql_toolkit/context_v3/context_graph_engine.py (undescribed coverage)
  tests/test_context_v3_compression.py (new)
  scripts/benchmark_semantic_compression_v3.py (new)
  docs/context-v3/SEMANTIC_COMPRESSION_CORE.md, COMPRESSION_CONTRACT.md,
    V2_ENGINE_05_CORE_04_REPORT.md (new)
  docs/context-v3/ARCHITECTURE.md, ROADMAP.md, BENCHMARK_METHODOLOGY.md,
    LIMITATIONS.md (updated)
  CHANGELOG.md, README.md, README.pt-BR.md

Remaining blockers: none for Core 04.

Next core: Token Budget Intelligence

SQL executed: NO
Database modified: NO
External AI APIs used: NO
New production dependencies: NO
Git commit: NO
Git push: NO
Release published: NO
```
