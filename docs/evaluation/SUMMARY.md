# Evaluation summary

A concise, honest summary of the Phase 05 evaluation. The full methodology and
numbers are in the linked documents; the generated reports live in
`evaluation/reports/` and are never rewritten.

## What was evaluated

Six engines and the GitHub Action, against:

- **5 real public datasets** — Supabase examples, common source, fixed
  revision `9a27a1542c690287bc31d00e608e6609fc1a120a`, **Apache-2.0**.
- **6 synthetic scenarios** (Tier D) exercising limitation and failure paths.

Real and synthetic results are separate populations and are never aggregated
into one score.

| Dataset | Tier | Files | Bytes | SHA-256 verified |
| --- | --- | ---: | ---: | --- |
| supabase_employees | A | 2 | 247 | yes |
| supabase_partitions | B | 3 | 1312 | yes |
| supabase_user_management | B | 1 | 2132 | yes |
| supabase_slack_clone | C | 2 | 7797 | yes |
| supabase_supachat | C | 1 | 10756 | yes |

## Results, stated precisely

- **All 5 datasets processed** and hash-verified.
- **All 6 engines ran** on every dataset without a crash.
- **Confirmed ground-truth facts**: 11 precision/recall evaluations, all at
  `1.0`, over **5 datasets** — table identities and foreign-key edges read
  directly from the SQL.

This is **not** a 100% global precision claim. It means: on the confirmed,
hand-checked facts in these five example datasets, every confirmed fact was
found (and, where the label set was complete, none spurious). It says nothing
about unseen SQL, other schemas or production histories.

### What counts as evaluated vs. not

| Category | Treatment |
| --- | --- |
| Dataset processed | file count, bytes, hash verified |
| Coverage effective | engine `coverage_complete` and `coverage.limited` |
| Result evaluated | compared to confirmed/partial ground truth |
| Partial result | reported under `details`, not merged into precision/recall |
| Not evaluable | engine declared it could not examine; excluded from scoring |

### Notable honest findings

- **Engine 03 (Security)** returned `partial`/`examined: 0` on the
  single-snapshot datasets (reasons `rls:source_missing`,
  `change:source_missing`). Those declared RLS/policy cases are
  **not-evaluable**, not misses.
- **Engine 01 (AST)** surfaces unsupported statements (`CREATE DOMAIN`,
  `CREATE TYPE ... RANGE`) as `kind: "other"` and lists them in
  `coverage.limited`. Documented limitation, not a scoring gap.

## Performance

Each engine run uses 1 warmup + 3 timed repetitions; the **median** is
reported, never only the best. `peak_traced_bytes` is `tracemalloc` (Python
allocation), not process RSS.

> **P95 over three samples is indicative only.** Do not read it as a
> statistically robust tail estimate. Sample counts are recorded.

Environment of this run: Migrivex release 0.2.0, pglast 7.24, Python 3.13.3,
Windows 10 (AMD64).

## GitHub Action (local only)

| Case | Exit | Outcome |
| --- | ---: | --- |
| no-change | 0 | passed |
| single-added | 3 | partial |
| added-migration (two files) | 3 | partial |
| destructive-change | 3 | partial |
| policy-violation | 2 | policy-violation |

**Remote CI status: not-executed.** The workflow has not run on GitHub; these
are local in-process runs.

## Reproducibility

Pinned commits + content hashes + deterministic serialization. Facts are
identical across runs; only timing fields vary.

```bash
git clone --depth 1 --filter=blob:none --sparse \
  https://github.com/supabase/supabase checkout
cd checkout && git sparse-checkout set examples
git checkout 9a27a1542c690287bc31d00e608e6609fc1a120a
python -m evaluation.run --checkout /abs/checkout --out evaluation/reports
```

## What is not claimed

- No 100% global precision.
- No statistically robust P95 from three samples.
- No superiority over external tools (no fair comparison was run).
- No commercial token savings.
- No security guarantee from a clean or partial result.

See [METHODOLOGY](METHODOLOGY.md), [DATASETS](DATASETS.md),
[METRICS](METRICS.md), [GROUND_TRUTH](GROUND_TRUTH.md),
[REPRODUCIBILITY](REPRODUCIBILITY.md), [LIMITATIONS](LIMITATIONS.md).
