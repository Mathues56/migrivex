# Engine 05 Final Report (Core 05 cycle)

```text
MIGRIVEX V2 | ENGINE 05

Core 01: Task Intelligence — implemented (earlier cycles).
Core 02: Relevance & Ranking — implemented.
Core 03: Context Graph — implemented.
Core 04: Semantic Compression — implemented.
Core 05: Token Budget Intelligence — implemented in this cycle.

Implementation status:
  Core 05 complete and validated. Cores 06–08 not implemented. Baseline
  preserved: all 1,663 pre-existing tests still pass; 1,727 total.

Directed compression audit:
  DEFECT CONFIRMED. The Core 04 UTF-8 truncation cut at a character
  boundary, which is not a semantic boundary: at max_output_bytes 40/60/90
  it produced fragments such as `column:public.orders.customer_id\n  type `
  and `column:pu`, splitting identifiers, facts and unit boundaries.
  Fixed: the engine now admits whole unit blocks atomically
  (`compression_rules.admit_by_bytes`), keeps a smaller later block even when
  an earlier one was too large, and records each omitted unit as a
  `truncated_by_limit` loss. No mandatory unit is cut; an omitted protected
  unit leaves coverage incomplete. `truncate_to_bytes` is retained but no
  longer used by the engine.
  Also verified: two schemas sharing an object name are not attached by
  guess. AST attachment now requires the (kind, name, subobject) triple to be
  unique on both the graph and the AST side.
  Regression tests: `AtomicTruncationAuditTest` (7 tests).

Exact token counting:
  Via a consumer-supplied `TokenCounter` wrapped by `InjectedCounter`. Returns
  EXACT with the declared encoding, method and version. A local encoding is
  marked `provider_equivalent = false`; only a counter that declares
  provider equivalence is reported without that caveat.

Estimated token counting:
  `LocalEstimator`: word/punctuation segmentation, a SQL ratio (~3.2) vs a
  natural ratio (~3.9), and a documented spread (~-25 %/+35 %). Never labelled
  exact; the spread is a heuristic, not a bound.

Tokenizer availability:
  No tokenizer is bundled. Without a caller-supplied counter the mode is
  ESTIMATED; `STRICT_EXACT` returns `exact_tokenizer_unavailable` and selects
  nothing. A failure, oversized input or non-integer/negative result is
  UNAVAILABLE (tokens = None), never zero.

Encoding:
  Reported from the injected counter's capabilities; `None` for the local
  estimator, which has no encoding.

Offline operation:
  The estimator is dependency-free and offline. The optional `tiktoken`
  adapter imports lazily, raises a clear error when absent, and never
  downloads inside the count path. `adapter_available()` reports the truth.

Budget reservation:
  `ContextBudget` with instruction/history/tool/response/metadata reserves and
  a safety margin; `available = max(0, window - reserves)`. No default window
  is assumed.

Budget allocation:
  Priority-first, then intent-weighted categories; multiple intents are summed
  and normalized; unused category capacity redistributes. No universal
  percentages.

Mandatory priority:
  A unit carrying a MANDATORY requirement or marked protected by Core 04 is
  reserved first and never downgraded below STRUCTURED_FULL.

Adaptive representation:
  Non-mandatory units degrade STRUCTURED_FULL -> COMPACT -> REFERENCE ->
  IDENTITY_ONLY before omission; each choice is recorded.

Dependency-aware selection:
  Group keys (policy/column/constraint/index -> their table) are structural;
  groups are admitted whole or not at all. No relationship is invented.

Final budget verification:
  The final rendering is measured, not summed (a tokenizer is not additive;
  the benchmark's concatenation test proves the difference). Whole optional
  units are dropped within `max_recounts`; a mandatory unit is never dropped
  by the loop.

Hard byte limit:  always enforced (clamped to BudgetLimits.max_bytes).
Exact token limit: enforced and verified only under STRICT_EXACT with a
  supplied tokenizer.
Estimated budget limitations: 15 % headroom reserved; `token_limit_verified`
  false; `token_limit_is_estimated_not_provider_verified` in limitations.

Resource accounting:
  One BudgetLimits budget: units, characters, bytes, count calls, tokens
  processed, comparisons, groups, transformations, selection attempts,
  recounts, decisions, omissions, results and work. Hard limits are never
  exceeded and shortfalls become findings, not crashes:

Determinism:
  Identical output and stable order across runs, asserted in tests and in
  every benchmark row.

Original bytes:  aggregated over the benchmark; reported per row.
Selected bytes:  reported per row.
Byte reduction:  0.466 mean estimated, 0.425 mean exact-test (6 scenarios ×
  6 windows).

Original exact tokens: not claimed. No provider tokenizer is available.
Selected exact tokens: produced only under the injected test counter.
Exact token reduction: **not claimed.** The test counter is not a model's
  tokenizer, so no commercial token saving is stated.
Original estimated tokens: estimator central values, reported per row.
Selected estimated tokens: reported per row; labelled `estimated`.
Estimated token reduction: reported as an estimate only.

Fact Recall / Evidence Recall / Mandatory Recall:
  estimated: mean 0.862 / 0.917 / 0.911.
  exact-test: mean 0.957 / 0.980 / 0.979.
  Recall below 1.0 means units were omitted by budget; every omission is a
  decision record and, for mandatory units, `mandatory_budget_insufficient`.
Budget utilization: 0.02–0.99 (estimated), 0.005–0.999 (exact-test).
Budget violations: none — bytes were always within the limit; token limits
  were verified only where an exact counter existed (36/36 exact-test rows).

Benchmark:
  scripts/benchmark_token_budget_v3.py — 72 rows, 1.5–53 ms, traced peak
  7–121 KB, all deterministic. `count_modes_available.exact` is false for the
  default install.

New tests: 64 (58 in tests/test_context_v3_token_budget.py, 6 net new audit
  regressions in tests/test_context_v3_compression.py)
Total tests: 1,727
Selftests: 103
MCP regression: 47 stdio checks over 10 tools, unchanged
Ruff: clean (src tests scripts)
Bandit: 0 Medium, 0 High (5 Low, pre-existing, reviewed in SECURITY.md);
  scripts/check_bandit.py passes
Dependency integrity: pip check clean; no new production dependency; the
  wheel contains no tokenizer
Wheel validation: wheel and sdist built in a temp dir, twine check PASSED for
  both, all 30 context_v3 modules present, installed in an independent venv
  without tiktoken and exercised there (`adapter_available()` false, run
  succeeded as ESTIMATED)

Known limitations:
  No provider tokenizer; counts cover rendered context only; estimator spread
  is heuristic; selection is greedy; mandatory units forfeited only to the
  hard window and always reported; priority is ordinal; tiktoken optional.

Modified files:
  src/sql_toolkit/context_v3/token_model.py (new)
  src/sql_toolkit/context_v3/token_counter.py (new)
  src/sql_toolkit/context_v3/budget_allocator.py (new)
  src/sql_toolkit/context_v3/budget_selector.py (new)
  src/sql_toolkit/context_v3/budget_verifier.py (new)
  src/sql_toolkit/context_v3/token_budget_engine.py (new)
  src/sql_toolkit/context_v3/__init__.py (exports)
  src/sql_toolkit/context_v3/compression_rules.py (admit_by_bytes)
  src/sql_toolkit/context_v3/compression_engine.py (atomic admission, AST
    uniqueness gate)
  tests/test_context_v3_token_budget.py (new)
  tests/test_context_v3_compression.py (audit regressions)
  scripts/benchmark_token_budget_v3.py (new)
  docs/context-v3/TOKEN_BUDGET_CORE.md, TOKEN_COUNTING_CONTRACT.md,
    BUDGET_POLICIES.md, V2_ENGINE_05_CORE_05_REPORT.md (new)
  docs/context-v3/ARCHITECTURE.md, ROADMAP.md, BENCHMARK_METHODOLOGY.md,
    REFERENCE_RESEARCH.md, LIMITATIONS.md (updated)
  CHANGELOG.md, README.md, README.pt-BR.md

Remaining blockers: none for Core 05.

Next core: Evidence Preservation

SQL executed: NO
Database modified: NO
External AI APIs used: NO
New production dependencies: NO
Git commit: NO
Git push: NO
Release published: NO
```
