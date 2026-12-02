# Context Optimizer V3 — Benchmark Methodology

Two scripts, two questions:

- `scripts/benchmark_task_intelligence_v3.py` — classification cost (Core 01).
- `scripts/benchmark_relevance_v3.py` — retrieval quality and cost (Core 02).

Neither answers a third question: whether the ranking helps an AI agent. That
requires an agent experiment which has not been run.

## What is measured

**Classification only.** The benchmark times
`TaskIntelligenceEngine.analyze` on a fixed request, optionally with a small
`TaskContext(migrations=...)`. It is explicitly **not** a measurement of
context retrieval: no migration is loaded from disk beyond the two-line
fixture, no graph is built through Motor 02, no document is assembled and no
tokenizer is involved. The headline of this document is therefore not reducible
to "context size reduction".

## Scenarios

| Scenario | Shape |
| --- | --- |
| `short_rls` | one short English request |
| `long_request` | ~370 bytes, six intents, five targets |
| `multi_intent` | RLS + grants + dependencies + lock in one request |
| `many_objects` | 40 qualified targets |
| `ambiguous` | bare name, no schema |
| `unknown` | no recognizable signal |
| `structured` | 20 structured targets with history/dependencies flags |
| `portuguese` | multi-intent request in Portuguese |
| `untrusted_instruction` | RLS request with injected instruction text and embedded SQL |
| `budget_pressure` | limits `max_rules=3`, `max_targets=2` against 40 targets |

## Reported numbers

Per scenario: status, request bytes, total and mean wall-clock time over
`--repeat` runs (default 3), the number of intents, targets, requirements and
ambiguities, the knowledge levels seen, the detected language, the coverage
state and its reasons, the evaluated-rule and examined-term counters,
tracemalloc peak, and whether two runs produced identical payloads.

tracemalloc measures the Python allocation peak during the measured call, not
process RSS. A warmup call runs before the first scenario so one-time imports
are not attributed to `short_rls`.

## Interpretation rules

- A time here is classification latency, not context latency and not total
  request latency.
- A truncation reason is the point of `budget_pressure`: the benchmark asserts
  the engine reports `rules_limit`/`targets_limit` rather than silently
  returning a shorter answer.
- No comparison with another tool is claimed, and no percentage improvement is
  reported. The 70–90 % context-reduction goal stated for later cores is a
  target to be evaluated in localized tasks against a reproducible baseline —
  it is **not** a result of this cycle.
- Reducing context while dropping a mandatory evidence item is a failure, not
  a saving. That rule belongs to Core 06 and is recorded here so the metric is
  not mistaken for a size-only objective.

## Measured on this machine (2026-11-30)

Windows 10, CPython 3.13.3, `--repeat 3`, warmup applied:

| Scenario | Mean | Intents | Targets | Requirements | Ambiguities | Deterministic |
| --- | --- | --- | --- | --- | --- | --- |
| short_rls | 5.0 ms | 1 | 1 | 7 | 0 | yes |
| long_request | 13.7 ms | 6 | 5 | 29 | 2 | yes |
| multi_intent | 7.2 ms | 5 | 3 | 25 | 1 | yes |
| many_objects | 24.0 ms | 1 | 40 | 2 | 1 | yes |
| ambiguous | 3.2 ms | 1 | 1 | 1 | 1 | yes |
| unknown | 3.8 ms | 1 | 0 | 1 | 1 | yes |
| structured | 3.7 ms | 1 | 20 | 7 | 0 | yes |
| portuguese | 7.2 ms | 3 | 3 | 17 | 0 | yes |
| untrusted_instruction | 7.5 ms | 4 | 3 | 25 | 2 | yes |
| budget_pressure | 6.8 ms | — | 2 | — | — | — |

Peak Python allocation stayed between 18 KB and 75 KB for every scenario.
`budget_pressure` reported `rules_limit` and `targets_limit`.

These figures are indicative of one machine and are rerun by the script; the
table is a record of a run, not a guarantee.

## Core 02 — relevance evaluation

Script: `scripts/benchmark_relevance_v3.py`.

Datasets are synthetic and their **relevant set is defined in the script
before any ranking runs**, so the metric cannot be tuned to the result:

| Dataset | Shape | Expected relevant set |
| --- | --- | --- |
| `small_project` | 4 objects, policy, index, FK | depends on the query (RLS → table+policy; dependencies → customer+orders; constraints → table+constraint) |
| `medium_project` | 20 tables, 19 FK constraints | dependency query → seed + direct dependent |
| `ambiguous_schema` | `public.orders` and `billing.orders` | both tables |
| `lexical_noise` | a lexically loud irrelevant table + a quiet FK pair | customer + orders |

Metrics per strategy — exact only, BM25 only, PageRank only, fused:

- Precision@K, Recall@K, MRR, NDCG@K (binary relevance), plus a diagnostic
  count of BM25 top-K false positives.
- Wall-clock ranking time, tracemalloc peak, units examined, edges examined,
  iterations, convergence and truncations.

### Interpretation rules

- These are synthetic fixtures. A high NDCG here is **not** evidence that the
  ranking is good on real projects, and low NDCG is not evidence that it is
  wrong: the relevant set is small and hand-chosen.
- K = 5 by default; a ranked unit set smaller than K lowers Precision@K by
  construction.
- Convergence is reported per dataset. A non-converged run is not presented as
  converged, and its metrics are reported like any other.
- No token saving, context reduction or agent-quality claim is made here.

### Measured on this machine (2026-11-30)

CPython 3.13.3, default limits, K = 5. Aggregated over the six queries (mean):

| Strategy | Precision@5 | Recall@5 | MRR | NDCG@5 |
| --- | --- | --- | --- | --- |
| exact only | 0.233 | 0.583 | 1.000 | 0.678 |
| BM25 only | 0.267 | 0.667 | 0.389 | 0.417 |
| PageRank only | 0.367 | 0.917 | 1.000 | 0.911 |
| fused (RRF) | 0.367 | 0.917 | 1.000 | 0.870 |

Per-dataset observations, stated plainly:

- Exact matching has perfect MRR but limited recall: it finds the target and
  nothing else, which is the expected behaviour of an identity matcher.
- BM25 finds relevant units but orders them poorly and pulls in lexically loud
  irrelevant objects: 2–4 of its top-5 were false positives in every dataset.
- PageRank recovers dependents and policies that neither of the other signals
  ranks well.
- Fusion matches PageRank on precision and recall, keeps its MRR of 1.0 and
  has a slightly lower mean NDCG than PageRank alone (0.870 vs 0.911) because
  RRF promotes the exact target ahead of a dependent on one query. That trade
  is reported rather than hidden.

Cost: 6–171 ms per ranking; tracemalloc peak 22–384 KB; edges examined 7–106;
iterations 1–118 (the one-node ambiguous case converges on the first iteration,
the cyclic graph needs 118); every dataset converged; no truncations.

These figures will change as the fixtures change; the script is the record,
this table is a snapshot.

## Core 03 — context graph evaluation

Script: `scripts/benchmark_context_graph_v3.py`.

Five strategies over the same four synthetic datasets, whose relevant sets are
declared before any expansion runs:

| Strategy | Meaning |
| --- | --- |
| `ranking_only` | Core 02 ranking, no expansion |
| `direct` | expansion with depth 1 |
| `transitive` | expansion with depth 3 |
| `task_aware` | the intent policy's own depth and relations |
| `generic` | one fixed bidirectional policy (depth 1) for every query |

Metrics: Precision@K, Recall@K, MRR, Evidence Recall (share of returned
relevant units that carry an evidence record), units added (returned units not
in the plain Core 02 top-K), nodes and edges examined, paths, time, traced
peak memory, truncations and determinism.

### Interpretation rules

- Synthetic fixtures with hand-chosen relevant sets. A higher NDCG here is not
  evidence that expansion helps a real project.
- `units_added` is measured against the Core 02 **top-K**, because that is
  what would actually be sent; comparing against the whole ranking would make
  every strategy look like it added nothing.
- No token saving, context reduction, agent-quality or cost claim is made.
- A strategy that scores better while examining more edges is reported with
  both numbers; neither alone is "better".

### Measured on this machine (2026-12-01)

CPython 3.13.3, default limits, K = 5, `--repeat 2`, mean over the six queries:

| Strategy | Precision@5 | Recall@5 | MRR | NDCG@5 | Evidence recall |
| --- | --- | --- | --- | --- | --- |
| ranking only | 0.367 | 0.778 | 1.000 | 0.778 | 0.917 |
| direct (depth 1) | 0.433 | 0.889 | 1.000 | 0.906 | 0.917 |
| transitive (depth 3) | 0.500 | 1.000 | 1.000 | 0.984 | 0.917 |
| task-aware | 0.500 | 1.000 | 1.000 | 0.984 | 0.917 |
| generic | 0.433 | 0.889 | 1.000 | 0.884 | 0.917 |

Per-dataset observations, stated plainly:

- Expansion raises recall over ranking alone on every query where a
  relationship exists; on the RLS query the ranking already contained the
  policy, so expansion added nothing.
- `transitive` and `task-aware` tie on these fixtures because the policies
  happen to be deep enough. On the chain dataset the depth-1 strategies stop
  at `mid` and miss `root`, which is why they lose recall.
- `generic` examines more edges than the task-aware policy (up to 9 vs 3) for
  lower NDCG: a fixed policy follows relations the task does not need.
- The `noise` dataset shows the ranking already returns the right objects
  among 31 candidates; expansion narrows it to 2, but that is a *selectivity*
  gain, not a token saving, which Core 05 must measure.
- The `ambiguous` dataset: both same-named tables are seeded, and the report
  records the ambiguity rather than choosing one.

Cost: 0.01–10 ms per call, traced peak 0–11 KB, 0–6 edges, all deterministic,
no truncation except the intended `depth_limit` on depth-1 strategies.

Cross-core note: Core 02's PageRank-only NDCG@5 of 0.911 on *its* datasets and
Core 03's expansion figures are not comparable — different datasets, different
relevant sets. They are reported separately and neither is claimed to beat the
other.

## Core 04 — semantic compression evaluation

Script: `scripts/benchmark_semantic_compression_v3.py`.

Twelve scenarios (small project, many tables, many columns, composite
constraints, indexes, policies, functions/views, repetitive history,
rebuilds, diagnostics, a no-redundancy corpus and budget pressure). Four
strategies on the same admitted units:

| Strategy | Meaning |
| --- | --- |
| `structured_full` | every fact, the byte baseline |
| `dedup` | structured full with duplicate `(fact, origin)` removed |
| `compact` | the default compact rendering |
| `task_aware` | protection-driven modes |

Metrics: UTF-8 bytes and characters, byte reduction, Fact Recall, Evidence
Recall, Mandatory Requirement Recall (all measured against the
`structured_full` rendering of the same scenario), redundancies removed,
omissions, latency, traced peak, truncations and determinism.

### Interpretation rules

- The baseline is the full rendering of the same units, not the source SQL.
  The reduction measures what the rendering changed, not what the engines
  failed to extract.
- Bytes and characters are **not** tokens; no token figure is produced.
- No context-reduction, token-saving or agent-quality claim is made.
- `budget_pressure` deliberately truncates and reports `facts_limit`,
  `results_limit` and `output_bytes_limit`.

### Measured on this machine (2026-12-01)

CPython 3.13.3, `--repeat 2`, aggregated over the twelve scenarios:

| Strategy | Original bytes | Compressed bytes | Byte reduction |
| --- | --- | --- | --- |
| structured full | 40,648 | 40,383 | 0.7 % |
| dedup | 40,648 | 40,383 | 0.7 % |
| compact | 40,648 | 20,875 | 48.6 % |
| task-aware | 40,648 | 20,875 | 48.6 % |

- Fact Recall, Evidence Recall and Mandatory Requirement Recall were 1.0 for
  every strategy on every scenario without a budget truncation. The compact
  rendering removes the repeated `kind.` prefix, not a fact.
- `dedup` reduces by only 0.7 % here because these fixtures rarely restate one
  fact from two engines; where they do, both origins are kept and nothing is
  removed, which is why `dedup` and `structured_full` tie on several rows.
- `task_aware` ties with `compact` on the fixtures because every protected
  unit also happens to be the target table; on a corpus where the protected
  unit is large and the rest small, `task_aware` would be the larger output.
- Latency 3.4–116 ms, traced peak up to 467 KB (many-tables scenario), every
  run deterministic.

Cross-core note: Core 02/03 figures are retrieval quality; Core 04 figures are
byte reduction. They measure different things and are not combined.

## Core 05 — token budget evaluation

Script: `scripts/benchmark_token_budget_v3.py`.

Six scenarios (small project, many tables, many columns, Unicode-heavy,
long identifiers, policies) each budgeted at 512, 1024, 2048, 4096, 8192 and
16384 tokens, under two counting modes:

| Mode | Counter |
| --- | --- |
| `estimated` | the local estimator (the only method available without an optional tokenizer) |
| `exact_test` | a deterministic word counter injected through the public API, **not** any model's tokenizer |

Metrics per row: original and selected bytes, byte reduction, selected tokens
and their mode, whether the token limit was verified, units selected and
total, budget utilization, Fact/Evidence/Mandatory Recall measured against
the compression report, recounts, latency, traced peak, truncations and
determinism.

### Interpretation rules

- `exact_test` exercises the exact-counting code path. Its numbers are not a
  commercial token saving and are labelled `provider_equivalent = false`.
- `estimated` figures are the local estimator's central values. They are not
  exact counts, and `token_limit_verified` is `false` for every such row.
- **No provider tokenizer was available on this machine.** The build has no
  mandatory tokenizer and does not download one; `count_modes_available`
  in the payload reports `exact: false` for the default install.
- Bytes are exact and are always reported alongside tokens.

### Measured on this machine (2026-12-01)

CPython 3.13.3, 72 rows (6 scenarios × 6 windows × 2 modes):

| Mode | Rows | Mean byte reduction | Token limit verified | Truncations |
| --- | --- | --- | --- | --- |
| estimated | 36 | 0.466 | 0 / 36 | `units_omitted_by_budget` |
| exact_test | 36 | 0.425 | 36 / 36 | none |

- Budget utilization under the estimator ranged 0.02–0.99; the estimator
  reserves 15 % headroom and its spread can push a run over, which is why
  the verifier re-measures and may omit a unit.
- At the 512-token window with 20 mandatory units (`many_tables`), mandatory
  units do not fit; the run reports `mandatory_budget_insufficient`, lists
  the unmet requirements and marks coverage incomplete. This is the intended
  honest outcome, not a bug.
- Latency 1.5–53 ms, traced peak 7–121 KB, every row deterministic.

Cross-core note: Core 04's byte reduction (48.6 %) and Core 05's selected
bytes are different quantities. Core 05 selects a subset of the compressed
context; its reduction includes omission, which is not compression.

## Core 06 — evidence preservation evaluation

`scripts/benchmark_evidence_preservation_v3.py` runs twelve scenarios. Each
declares, before the audit, the omission it deliberately introduced; the
benchmark then checks the audit **detects that omission**. It does not claim
to detect unknown losses and it does not report a 100 % evidence recall.

Two separate things are measured and never conflated:

1. **Detection of introduced omissions.** Scenarios that withhold an RLS
   state, drop policy expressions, force a budget choice, cap the registry,
   inject an absent source, or supply a partial Security/Preflight report.
   This is the number the benchmark leads with.
2. **Internal retention.** `fact_recall`, `evidence_recall`,
   `mandatory_requirement_recall` over the model's own declarations, pooled by
   denominator (not a mean of per-scenario ratios). These are *below* 1.0 on
   purpose: the budget-pressure scenarios drop units.

Scenario invariants — properties that must hold regardless of what was
detected — are asserted separately, so a benchmark that detected nothing
cannot pass by silence: references must resolve, evidence must be accounted
(`original = preserved + omitted`), omission must be reported, conflicts must
not be resolved, ambiguity must not be silently decided.

### Measured on this machine (2026-12-01)

CPython 3.13.3, 12 scenarios:

| Quantity | Value |
| --- | --- |
| Introduced omissions | 8 |
| Detected omissions | 8 |
| Detection rate of introduced | 1.0 (introduced only) |
| Invariant failures | 0 |
| Pooled evidence recall | 0.906 |
| Pooled mandatory requirement recall | 0.381 |
| Pooled fact recall | 0.215 |

- Latency 1.2–6.5 ms, traced peak 47 KB or less, every row deterministic.
- Pooled fact recall is low because two scenarios render 299 and 867 facts
  under a 100–400 token window; this is budget pressure reported honestly, not
  a preservation failure the audit hid.
- Scope note: "8/8 detected" means the audit caught every omission this
  benchmark introduced. It does not mean it would catch an omission nobody
  declared.

## Core 07 — cache & retrieval evaluation

`scripts/benchmark_cache_retrieval_v3.py` runs thirteen scenarios, each
repeated (default 7) in its own temp cache directory. The report carries the
**median** and the **spread**, never one lucky number.

What is measured:

- cold and warm extraction latency, including fingerprint, lookup, validation
  and serialization — cache costs are never excluded to inflate a speedup;
- cache hit rate, with its denominator stated (lookups only; writes excluded);
- reconstructions avoided;
- traced peak Python memory;
- observed cache statuses per scenario (`hit`, `miss`, `invalidated`,
  `corrupted`), so a scenario that only ever misses cannot look like a hit.

What is asserted:

- `cold_warm_equivalence`: identical facts, selected units, ranking order,
  requirement statuses and coverage between a cold and a warm pass. Any
  difference in facts, evidence, coverage or requirements is a failure, not a
  permitted variation.

### Measured on this machine (2026-12-01)

CPython 3.13.3, 13 scenarios × 5 repeats:

| Quantity | Value |
| --- | --- |
| Cold/warm equivalence | pass (facts, ranking, requirements, coverage) |
| Two-file cold extraction (median) | ~13 ms |
| Two-file warm extraction (median) | ~3.5 ms |
| Hit rate (per file, cold then warm) | 0.5 |
| Reconstructions avoided (two files) | 2 |
| 60-migration cold / warm | ~259 ms / ~87 ms |
| Retrieval of one identity | ~0.15 ms, 9 units examined |
| Storage under pressure | 22 evicted, 7,974 bytes remaining, no overflow |

Honest reading:

- Hit rate `0.5` is correct for a cold-then-warm pair: one miss, one hit per
  file. It is not dressed up as `1.0`.
- "Reconstructions avoided" counts warm hits only; a cold run avoids nothing.
- Warm is faster because Motor 01 extraction is skipped, not because of any
  token claim. No token saving is asserted — there is no bundled tokenizer.
- Timing includes the cache's own overhead. A single-file project may see
  little gain; the cache exists for repeated analyses of the same history.

## Core 08 — integrated evaluation

`scripts/benchmark_context_optimizer_v3.py` measures the whole pipeline, not
summed per-core numbers. See `INTEGRATED_BENCHMARK.md` for the full account.

Key honesty rules enforced by the script:

- `baseline_bytes` (full structural rendering) and `assembled_bytes` (the
  delivered view, which adds mandatory metadata) are reported separately and
  never subtracted to claim a reduction.
- Token counts are estimates unless an exact tokenizer is supplied; the mode
  is in the budget block.
- Ground truth is declared before the run and the script exits non-zero if
  any rule fails.
- Cold/warm semantic equivalence of delivered sections and requirement
  statuses must hold.
