# Engine 05 Final Report (Core 02 cycle)

```text
MIGRIVEX V2 | ENGINE 05 | CONTEXT OPTIMIZER V3

Core 01 — Task Intelligence: implemented in the previous cycle.
  Deterministic intents, targets (schema/quoted/column aware), requirements,
  ambiguities and coverage over text or structured requests, English and
  Portuguese. 84 unittest tests.

Core 02 — Relevance & Ranking: implemented in this cycle.
  Exact identity matching, BM25, personalized PageRank over the existing
  Dependency Graph V2, and reciprocal rank fusion, with mandatory-context
  preservation, explainable per-unit reasons and one shared resource budget.

Implementation status: Core 02 complete and validated. Cores 03-08 not
  implemented. Baseline preserved: 1,462 existing tests still pass.

Reference source inspection:
  Aider-AI/aider  aider/repomap.py — READ (Apache-2.0). Algorithm summary
    recorded in docs/context-v3/REFERENCE_RESEARCH.md.
  mksglu/context-mode — README only, source NOT read (Elastic License 2.0).
  yamadashy/repomix — landing page only (MIT).
  microsoft/LLMLingua — landing page only (MIT).
  Robertson & Zaragoza BM25 survey — NOT read: ACM landing page HTTP 403.
  Cormack/Clarke/Buttcher RRF (SIGIR 2009) — NOT read: PDF mirrors
    redirected without a body.
  The formulas used were specified for this core and are checked by
  hand-computed tests; no claim is made that the papers were inspected.

License review:
  Aider Apache-2.0 — concepts only, no code copied.
  Context Mode Elastic License 2.0 — incompatible with redistribution;
    nothing copied, only general published algorithm ideas considered.
  Repomix MIT, LLMLingua MIT — no code copied.
  No third-party source text exists in the repository.

Corpus intelligence:
  Units are built from Motor 01 (postgres_ast.extract) and Motor 02
  (dependency_graph_v2.extract_structured), deduplicated by structural
  identity and generation, with unqualified AST records collapsed into the
  qualified graph records. Requirement links are by category and target
  scope; no unit is invented.

Exact match:
  Structural identity only: kind, schema, name, subobject, signature,
  generation and quoted spelling. `public.orders` is distinct from
  `billing.orders`, `public.order_items` and `public.orders_archive`.
  The schema is never assumed; a bare name is kept as an ambiguity.

BM25 implementation:
  tokenize -> bounded inverted index -> IDF(t) = ln(1 + (N - df + 0.5)/(df + 0.5)),
  score = sum IDF(t) * f * (k1 + 1) / (f + k1 * (1 - b + b * |D| / avgdl)),
  k1 = 1.2, b = 0.75, validated finite and ranged. Lexical normalization is
  separate from SQL identity resolution. Scores are relevance scores, never
  probabilities.

BM25 mathematical validation:
  Two-document hand computation: a = ln(1.2) * (2.2 / 1.9),
  b = ln(1.2) * (4.4 / 3.5). df case: ln(1 + 1.5/3.5) * (2.2 / 2.2).
  Tests cover empty corpus, empty document, unknown term, Unicode,
  snake_case and qualified names, and tie ordering.

Personalized PageRank:
  Power iteration over Motor 02's public interface only:
  r_next = alpha * P^T * r + (1 - alpha) * personalization,
  alpha = 0.85, max_iterations = 30, tolerance = 1e-8 (engine budget 200).
  Deterministic init, normalized personalization, folded parallel edges,
  dangling redistribution, explicit direction chosen by the task, edge
  budget charged per iteration, non-convergence reported honestly.

PageRank mathematical validation:
  Independently calculated expectations for a line, a diamond, a cycle, a
  dangling node and a disconnected node; sums to 1 within tolerance;
  personalization and direction asserted; 1-iteration run asserted
  non-converged.

Convergence handling:
  ln(1e-8) / ln(0.85) ≈ 113 iterations on a cyclic graph. The engine budget
  is 200; a run that does not converge is reported with converged: false
  and a coverage reason, never presented as exact.

Reciprocal Rank Fusion:
  score = sum over rankings of 1 / (k + position), k = 60. Duplicate identity
  inside one ranking is an error. Empty, invalid, tied, missing and
  work-limited inputs are validated; ordering is deterministic
  (-score, identity_key). BM25 and PageRank scores are never added.

Mandatory context handling:
  Requirements with MANDATORY priority form a separate layer. A mandatory
  unit is re-appended if the result cap would drop it. A mandatory
  requirement that links to nothing is recorded in unmet_requirements; no
  unit is invented to satisfy it.

Ranking explainability:
  Every ranked unit carries reasons from exact_target_match, lexical_match,
  structural_relationship, task_requirement, mandatory_context and
  historical_reference, its per-signal scores and positions, the fusion
  score, identity, origin and limitations. No confidence percentage and no
  claim that the top unit is universally the most important.

Dependency Graph integration:
  Reuse only: extract_structured(...).freeze(), registry lookups and the
  graph's adjacency for forward/reverse traversal. No second parser, no
  second graph engine, no NetworkX.

Resource accounting:
  One RelevanceLimits budget shared by every stage (units, bytes, terms,
  postings, nodes, edges, iterations, comparisons, rankings, evidence,
  results, work). No stage restarts it. Truncation preserves the valid
  partial result and is reported with a specific reason.

Determinism:
  Two runs over identical input produce identical orderings, scores and
  payloads apart from the measured duration; benchmark metrics are
  bit-identical across repetitions.

Precision@K: 0.233 exact, 0.267 BM25, 0.367 PageRank, 0.367 fused (K = 5).
Recall@K: 0.583 exact, 0.667 BM25, 0.917 PageRank, 0.917 fused.
MRR: 1.000 exact, 0.389 BM25, 1.000 PageRank, 1.000 fused.
NDCG@K: 0.678 exact, 0.417 BM25, 0.911 PageRank, 0.870 fused.
  Means over the six synthetic queries; relevant sets declared before
  ranking. Fusion's lower NDCG than PageRank alone is reported, not hidden.

Benchmark:
  scripts/benchmark_relevance_v3.py — 6-108 ms per ranking, tracemalloc
  peak 22-384 KB, 7-106 edges examined, 1-118 iterations, all converged,
  no truncations. No token-saving and no agent-performance claim.

New tests: 73 (tests/test_context_v3_relevance.py).
Total tests: 1,535.
Selftests: 103.
MCP regression: 47 stdio checks over 10 tools, unchanged.
Ruff: clean (src tests scripts).
Bandit: 0 Medium/High findings.
Dependency integrity: pip check reports no broken requirements; no new
  production dependency (no NetworkX, NumPy or SciPy).
Wheel validation: wheel and sdist built in a temporary directory, twine
  check PASSED for both, all 14 context_v3 modules present in the wheel,
  installed into an independent venv and RelevanceEngine used there.

Known limitations:
  Synthetic fixtures only; BM25 k1/b and RRF k are published defaults, not
  tuned here; PageRank non-convergence is reported rather than hidden;
  requirement links are by category, not proof; units without a graph node
  have no structural score; the corpus is capped before ranking and the
  omission is reported.

Modified files:
  src/sql_toolkit/context_v3/relevance_model.py (new)
  src/sql_toolkit/context_v3/relevance_corpus.py (new)
  src/sql_toolkit/context_v3/exact_ranker.py (new)
  src/sql_toolkit/context_v3/lexical_ranker.py (new)
  src/sql_toolkit/context_v3/graph_ranker.py (new)
  src/sql_toolkit/context_v3/rank_fusion.py (new)
  src/sql_toolkit/context_v3/relevance_engine.py (new)
  src/sql_toolkit/context_v3/__init__.py (exports)
  tests/test_context_v3_relevance.py (new)
  scripts/benchmark_relevance_v3.py (new)
  docs/context-v3/RELEVANCE_RANKING_CORE.md (new)
  docs/context-v3/RANKING_ALGORITHMS.md (new)
  docs/context-v3/ARCHITECTURE.md, ROADMAP.md, REFERENCE_RESEARCH.md,
    BENCHMARK_METHODOLOGY.md, LIMITATIONS.md, V2_ENGINE_05_CORE_02_REPORT.md
  CHANGELOG.md, README.md, README.pt-BR.md

Remaining blockers: none for Core 02.

Next core: Context Graph

SQL executed: NO
Database modified: NO
External AI APIs used: NO
New production dependencies: NO
Git commit: NO
Git push: NO
Release published: NO
```
