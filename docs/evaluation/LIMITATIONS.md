# Evaluation limitations

This document is the honest boundary of what the framework measures and what it
does not. Read it before citing any number from a report.

## Scope

- **Real datasets are examples.** The Supabase examples are small (247–10756
  bytes). They exercise real constructs but are not multi-year production
  histories. Conclusions are about *these files*, not about PostgreSQL in
  general.
- **Six engines, static only.** The framework measures declared text. It never
  knows live schema, effective permissions or runtime behaviour.
- **One parser.** All structural extraction goes through pglast 7.24. A
  different parser or PostgreSQL grammar version could differ; the report
  records the parser version.

## Per-engine boundaries

### Engine 01 — AST
- Unsupported statements (`CREATE DOMAIN`, `CREATE TYPE ... RANGE`, rules,
  publications, ...) are emitted as `kind: "other"` named after the pglast
  class, and listed in `coverage.limited`. They are surfaced, not scored.
- Unqualified DDL (`create table employees`) yields an unqualified name; the
  evaluator normalizes both sides to `public.*` for comparison, which assumes
  the default search path.

### Engine 02 — Dependency Graph
- Only structural edges derived from declared references are modelled.
- A node/edge count is not a correctness measure; precision against a sampled
  ground truth is suppressed (see METHODOLOGY).
- Absence of an edge is *absence of evidence* in the static text, not proof of
  no runtime dependency.

### Engine 03 — Security
- On the tested single-snapshot datasets the engine returned `partial` with
  `examined: 0` (reasons: `rls:source_missing`, `change:source_missing`). The
  declarations exist but were not examined; these cases are `not-evaluable`,
  not misses.
- A finding is a *declaration observation*; it is never a claim that a
  production system is vulnerable. The engine never connects to a database.

### Engine 04 — Preflight
- `coverage_complete` is `false` on the thin histories (one or two files)
  tested. The report shows this; a "no findings" preflight result on such
  input is not a safety guarantee.
- Lock classification is a documented rule set, not a measured duration. The
  framework never claims real lock timing.

### Engine 05 — Context
- Output bytes are measured; **tokens are estimated** unless an identified
  tokenizer is supplied. The framework never equates byte reduction with token
  reduction.
- No claim of financial savings or agent improvement is made or measured.

### Engine 06 — Error
- Classification uses the SQLSTATE catalogue. A message without a SQLSTATE
  (plain prose) may not classify; the report distinguishes "classified",
  "unknown", and "declared unknown".
- Root causes are hypotheses with a confidence, never verified causes.

## CI Action

- The CI evaluation is **local only**. The `evaluation.ci_action.remote_status`
  is `not-executed`: the GitHub Actions workflow has not been run remotely and
  the framework does not claim it has.
- Base/head resolution, change detection and policy outcomes are exercised in
  temporary local repositories.

## Environment

- Measurements are single-machine (recorded in `environment`). P95 over three
  repetitions is indicative, not statistically robust; sample counts are
  reported.
- `peak_traced_bytes` is Python allocation, not process RSS.

## Not compared

- No ranking against external tools is produced. A fair comparison would need
  identical inputs, equivalent scope and a reproducible harness; the framework
  documents this as a limitation rather than inventing a benchmark.

## Reproducibility caveat

- Timing sections vary by machine and load; only non-timing sections are
  expected to match across runs.

## Failure classification

Problems found during evaluation are classified (engine, evaluation,
ground-truth, unsupported, dataset, environment). A defect is fixed only when
proven; unsupported capability and dataset incompatibility are documented, not
"fixed" by changing expectations.
