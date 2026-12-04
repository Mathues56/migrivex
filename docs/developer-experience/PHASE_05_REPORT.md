# Developer Experience — Phase 05 Report

Real-world evaluation. Adds a reproducible framework that measures the six
existing engines and the CI Action against pinned, licensed real datasets and
synthetic scenarios. No engine was modified, no seventh engine was added, no
SQL was executed and no database was contacted. Version 0.2.0 is unchanged.

## Evaluation architecture

```
evaluation/
  model.py       immutable records (manifest, label, metric, observation)
  registry.py    loads manifests / ground truth / scenarios from JSON
  datasets/      materialize a pinned checkout + verify content hash
  runners/       per-engine runners (ast, graph, security, preflight, context, error)
  evaluate.py    ground-truth comparison (confirmed / partial / not-evaluable)
  metrics.py     precision / recall / F1 / coverage / evidence / determinism
  ci_eval.py     local CI Action evaluation
  runner.py      orchestration + performance profiling
  report.py      JSON / Markdown / CSV
  run.py         CLI: python -m evaluation.run --checkout DIR
```

Reuse/extend/new: **REUSE** the six engine APIs and `project.DEFAULT_DIRECTORIES`;
**NEW** the framework itself. Nothing already functional was duplicated (the
existing `scripts/benchmark_*.py` are micro-benchmarks; this is a correctness
and reproducibility harness, and it does not replace them).

## Dataset sources and licenses

All real datasets are **Supabase** examples.

- Source: https://github.com/supabase/supabase — **Apache-2.0** (verified in
  `LICENSE`).
- Pinned commit: `9a27a1542c690287bc31d00e608e6609fc1a120a`.
- Only directories that actually contain `supabase/migrations/*.sql` were
  selected after reading the real files.

| Dataset | Tier | Files | Bytes | SHA-256 |
| --- | --- | ---: | ---: | --- |
| supabase_employees | A | 2 | 247 | `f6a7202c…` |
| supabase_partitions | B | 3 | 1312 | `94aae52c…` |
| supabase_user_management | B | 1 | 2132 | `5e212e54…` |
| supabase_slack_clone | C | 2 | 7797 | `e9c535b4…` |
| supabase_supachat | C | 1 | 10756 | `1c54a708…` |

Full hashes in `evaluation/manifests/*.json`; every run recomputes and verifies
them (`verified: true` on all five).

## Ground truth methodology

Independent labels, produced by reading the pinned SQL by hand — never the
engine's output. Statuses: `confirmed` (scored), `partial` (reported
separately), `unverified` (not scored), `not-evaluable` (not decided by static
analysis). Precision is scored only when the label list is a complete
enumeration for a kind (marked by a `complete` label); otherwise only recall is
scored. See `docs/evaluation/GROUND_TRUTH.md`.

## Engine results (real datasets)

All five datasets hash-verified; every engine ran successfully on every dataset
(no crashes).

- **Engine 01 (AST).** Table recall 5/5 confirmed cases; precision 6/6 where
  the label set was complete. Slash/supachat/user_management files expose
  `coverage_limited: ["other"]` for unsupported statements (surfaced, not
  dropped).
- **Engine 02 (Graph).** Edge recall 2/2 confirmed FK edges (slack_clone);
  node/edge counts 9–74. Precision suppressed on sampled truth (see notes).
- **Engine 03 (Security).** On the single-snapshot datasets the engine
  returned `partial` / `examined: 0` (reasons `rls:source_missing`,
  `change:source_missing`). The declarations exist but were not examined;
  these cases are `not-evaluable`, not misses.
- **Engine 04 (Preflight).** Ran on all datasets; surfaced 7–14 findings on
  the multi-file datasets, `coverage_complete: false` on thin histories.
- **Engine 05 (Context).** Output bytes measured per query; byte reduction is
  not equated with token reduction (see limitations).
- **Engine 06 (Error).** SQLSTATE classification present for `42P01`; unknown
  code `XX000` reported with `specialized_support: false`, not as a false
  positive.

Confirmed precision/recall: **11/11 evaluations at 1.0** (6 precision, 5
recall). Partial cases (partitions, supachat tables) matched where labelled.

## GitHub Action evaluation (local)

| Case | Exit | Outcome |
| --- | ---: | --- |
| no-change | 0 | passed |
| single-added | 3 | partial |
| added-migration (two files) | 3 | partial |
| destructive-change | 3 | partial |
| policy-violation (fail-on-high) | 2 | policy-violation |

JSON clean in every case. **Remote CI status: not-executed** — the GitHub
Actions workflow has not run on GitHub; results are local in-process runs.

## Performance

Recorded per engine with 1 warmup + 3 timed repetitions (median, P95, min/max)
and `tracemalloc` peak (Python allocation, not RSS). Example medians
(this machine): AST 3–13 ms, Graph 15–37 ms, Preflight 8–99 ms, Security
10–24 ms, scaling with dataset size. Environment and per-run samples are in the
report; only the median is reported, never just the best.

## Defects discovered

1. **Evaluation defect (fixed):** the CI-eval fixture created a base commit
   with no files, so `git commit` failed and `rev-parse HEAD` returned the
   literal `HEAD`; change detection then saw zero changes. Fixed with a real
   base commit; regression covered by the CI-eval test and re-run.
2. **Ground-truth defect (fixed):** table identity comparison failed until the
   evaluator normalized unqualified DDL names to `public.*` on both sides.
3. **Framework defect (fixed):** precision was being scored against sampled
   ground truth, miscounting true extra objects as false positives; precision
   is now scored only when a `complete` marker is present.

No engine defect was found and none was "fixed" by changing expectations.

## Unsupported constructs (recorded, not fixed)

- `CREATE DOMAIN`, `CREATE TYPE ... RANGE` and similar are emitted as
  `kind: "other"` named after the pglast class and listed in
  `coverage.limited`. This is a documented engine limitation.

## Known limitations

Examples only (not production histories); single-file datasets give Preflight
a thin history (`coverage_complete: false`); security cases are `not-evaluable`
where the engine declares it could not examine; P95 over three samples is
indicative; no external-tool ranking (documented, not invented).

## Verification

| Check | Result |
| --- | --- |
| unittest | **2313** (2283 baseline + 30 evaluation) |
| selftest | 103 / 103 |
| MCP regression | ok, 12 tools |
| ruff | clean |
| bandit | gate exit 0 (17 reviewed low) |
| wheel + sdist | built |
| twine check | PASSED |
| isolated install | wheel installs; evaluation imports |
| evaluation reports | JSON + Markdown + CSV produced, deterministic |
| reproducibility | facts identical across runs; only timings vary |
| git diff --check | clean |

## Boundaries

Version 0.2.0 unchanged. No SQL, no database, no credentials, no telemetry, no
network during evaluation. No `git add .`; no push, tag, release or PyPI.
`assets/design-v3/` untouched. Temporary checkouts and caches are excluded from
staging.
