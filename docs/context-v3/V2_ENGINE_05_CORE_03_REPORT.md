# Engine 05 Final Report (Core 03 cycle)

```text
MIGRIVEX V2 | ENGINE 05

Core 01: Task Intelligence — implemented (previous cycle).
Core 02: Relevance & Ranking — implemented (previous cycle).
Core 03: Context Graph — implemented in this cycle.

Implementation status:
  Core 03 complete and validated. Cores 04–08 not implemented. Baseline
  preserved: all 1,535 pre-existing tests still pass.

Core 02 directed audit:
  A. Mandatory vs. absolute limits — DEFECT CONFIRMED. Mandatory units were
     re-appended after the result cap and could exceed max_results. Fixed:
     the re-append is a preference, max_results is a hard limit, and a
     mandatory unit that does not fit is reported in
     resources.mandatory_context_unfulfilled with
     coverage reason mandatory_context_unfulfilled and its requirement left
     unmet. Regression tests added.
  B. Structural identity — DEFECT CONFIRMED. A graph node with an empty name
     (the implicit/default schema) raised while building the corpus, so any
     history using unqualified identifiers crashed. Fixed by skipping a
     nameless node; no unqualified AST record is promoted to an identity.
     Tests cover unqualified history and two schemas.
  C. PageRank accounting — DEFECT CONFIRMED. Parallel edges were counted once
     per destination (`edges_examined += 1`) while all were summed into the
     weight, and exhausting the budget left later nodes reported as dangling.
     Fixed: every physical edge is charged, aggregated relations are reported
     separately (relations_used), the edge budget ends the walk instead of
     producing false dangling nodes, and uninspected nodes keep zero score
     and are excluded from the ranking.

Hard limit enforcement:
  max_results, max_relationships, max_nodes, max_edges, max_seeds,
  max_paths and max_work are never exceeded. Exceeding them is recorded as
  a truncation with a specific reason and the valid partial result is kept.

Graph reuse:
  RelevanceReport now carries the Motor 02 graph it ranked. Core 03 reuses
  it; only when no report is supplied does it build the graph once, through
  the same extractor. No second parser and no second graph engine.

Task-aware expansion:
  Data-only policies per intent, merged conservatively: union of relations
  and directions, smallest depth bound. RLS review reads dependents at depth
  1; dependency analysis is bidirectional at depth 2; structural inspection
  does not expand.

Expansion directions:
  dependencies -> forward, dependents -> reverse, bidirectional -> both,
  none/unknown -> none. Never flipped; the chosen direction is in the
  report. Tested in both senses (a view depending on a table vs the table
  beneath the view).

Direct dependencies:
  Found at depth 1 for both directions; verified with FK, view_references
  and policy_on fixtures.

Transitive dependencies:
  Depth 2 reaches a grandparent through a view -> table -> table chain;
  depth is configurable downward and cannot exceed the policy's bound.

Path reconstruction:
  Motor 02's reconstruct_path, wrapped. Each path keeps seed, keys, real
  relation names, depth and a completeness flag with its partial reason.

Cycle handling:
  BFS with a visited set over a two-table FK cycle terminates and keeps one
  unit per identity; diamond graphs do not duplicate the shared node;
  parallel edges do not duplicate a unit.

Mandatory context:
  Only a seed named by a target-scoped MANDATORY requirement stays
  mandatory. A discovered relationship is never promoted to mandatory.
  Mandatory units sort first and survive only up to the hard result cap;
  the dropped ones are reported, never silently dropped.

Structural identity:
  Units are mapped to graph nodes explicitly by kind, schema, name and
  subobject. Generations stay distinct on the unit side; quoted identifiers
  keep their case; a name in two schemas seeds both and is recorded as
  ambiguous, never one silently chosen.

Security/Preflight integration:
  No Security V2 or Preflight V2 analysis is run in this cycle. Their
  reports are accepted only conceptually: a structural edge is recorded as
  structural, and no diagnostic is elevated to a proven vulnerability.
  Absent integrations are documented as limitations, not claimed.

Resource accounting:
  One GraphContextLimits budget for the whole run: seeds, nodes, edges,
  paths, relationships, units and total work. Motor 02's own examined-edge
  count is added to it; the budget is not restarted per seed or direction.
  Undescribable graph nodes are counted separately, not as truncation.

Evidence tracking:
  Relationships carry the UnitEvidence of each edge. A returned unit without
  evidence is marked referenced-not-declared, and evidence recall is
  measured in the benchmark.

Determinism:
  Identical orderings, path lists and edge counts across repeated runs;
  the benchmark reports bit-identical results for every strategy.

Precision@K: ranking only 0.367 | direct 0.433 | transitive 0.500 |
             task-aware 0.500 | generic 0.433 (K = 5, mean of six queries).
Recall@K:    0.778 | 0.889 | 1.000 | 1.000 | 0.889.
Evidence Recall: 0.917 for every strategy (per-query: 1.0 on five datasets,
  0.5 on the RLS query, where the policy unit carries no evidence record in
  the fixture).

Benchmark:
  scripts/benchmark_context_graph_v3.py — 0.01–6.9 ms per call, traced peak
  0–11 KB, 0–9 edges per strategy, 2–31 units returned, all deterministic,
  only depth_limit truncations. No token-saving, context-reduction or
  agent-quality claim.

New tests: 67
  (60 in tests/test_context_v3_context_graph.py, 7 directed-audit
  regressions in tests/test_context_v3_relevance.py)
Total tests: 1,602
Selftests: 103
MCP regression: 47 stdio checks over 10 tools, unchanged
Ruff: clean (src tests scripts)
Bandit: 0 Medium, 0 High (5 Low, pre-existing and reviewed in SECURITY.md)
Dependency integrity: pip check clean; no new production dependency
Wheel validation: wheel and sdist built in a temp dir, twine check PASSED for
  both, all 18 context_v3 modules present, installed in an independent venv
  and ContextGraphEngine exercised there

Known limitations:
  Synthetic fixtures only; expansion finds only relationships the analyzed
  migrations declare; the intent policy is as good as Core 01's
  classification; depth is a bound, not importance; at most three ranked
  candidates seed an expansion; graph_coverage and budget_statement are
  deferred to later cores; paths name the first edge where parallel edges
  connect the same pair; resource limits are admission bounds, not
  isolation guarantees.

Modified files:
  src/sql_toolkit/context_v3/context_graph_model.py (new)
  src/sql_toolkit/context_v3/context_graph_adapter.py (new)
  src/sql_toolkit/context_v3/expansion_policy.py (new)
  src/sql_toolkit/context_v3/context_graph_engine.py (new)
  src/sql_toolkit/context_v3/__init__.py (exports)
  src/sql_toolkit/context_v3/relevance_model.py (graph field)
  src/sql_toolkit/context_v3/relevance_engine.py (directed-audit fixes,
    graph in report)
  src/sql_toolkit/context_v3/relevance_corpus.py (nameless node fix)
  src/sql_toolkit/context_v3/graph_ranker.py (edge accounting fix)
  tests/test_context_v3_context_graph.py (new)
  tests/test_context_v3_relevance.py (audit regressions)
  scripts/benchmark_context_graph_v3.py (new)
  docs/context-v3/CONTEXT_GRAPH_CORE.md, EXPANSION_POLICIES.md,
    V2_ENGINE_05_CORE_03_REPORT.md (new)
  docs/context-v3/ARCHITECTURE.md, ROADMAP.md, BENCHMARK_METHODOLOGY.md,
    LIMITATIONS.md (updated)
  CHANGELOG.md, README.md, README.pt-BR.md

Remaining blockers: none for Core 03.

Next core: Semantic Compression

SQL executed: NO
Database modified: NO
External AI APIs used: NO
New production dependencies: NO
Git commit: NO
Git push: NO
Release published: NO
```
