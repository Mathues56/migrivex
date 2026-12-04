# Metrics

All metrics are computed in `evaluation/metrics.py`. Every metric carries a
sample count, and an empty denominator yields **not applicable** (`value:
null`), never a fabricated `0.0` or `1.0`.

## Formulas

```
Precision  = TP / (TP + FP)
Recall     = TP / (TP + FN)
F1         = 2 * P * R / (P + R)
Coverage   = evaluated / eligible
Evidence retention = retained required evidence / expected required evidence
Determinism = identical canonical outputs / repeated executions
```

## Precision, recall, F1

- **TP** — a fact in both the confirmed ground truth and the engine output.
- **FP** — an engine fact not in the ground truth.
- **FN** — a ground-truth fact the engine did not produce.

Precision is only meaningful when the ground truth is a *complete*
enumeration of that kind. For a sampled subset it is suppressed and only
recall is reported (see `METRICS` semantics in `evaluate.py`).

## Not applicable vs zero

| Situation | Value | Meaning |
| --- | --- | --- |
| no expected facts, no observed | `null` | not applicable |
| expected facts exist, none found | `0.0` | a real miss |
| expected facts exist, all found | `1.0` | a real hit |

The framework never converts an unverifiable case into `0.0` or a success.

## Per-engine metric families

| Engine | Metrics |
| --- | --- |
| 01 AST | table recall (and precision when complete); unsupported-construct coverage |
| 02 Graph | edge recall (and precision when complete); node counts |
| 03 Security | not scored where the engine declares it could not examine |
| 04 Preflight | findings surfaced by dimension; coverage completeness |
| 05 Context | output bytes, budget compliance, evidence count |
| 06 Error | SQLSTATE catalog match, classification present, unknowns declared |
| CI Action | exit code, JSON cleanliness, outcome per scenario |

## Performance

- `median_ms`, `p95_ms`, `min_ms`, `max_ms` from repeated timed runs.
- `peak_traced_bytes` from `tracemalloc` — **Python-level allocation**, not
  process RSS. The report labels it as such.
- One warmup run is discarded before timing.
- The same input is run `REPETITIONS` (3) times; the median is reported, never
  only the best sample.

## Determinism

For each engine, the canonical JSON of its structured facts is hashed across
repeated runs. `determinism = identical_digests / repetitions`. Timings and
memory are excluded from the canonical form, so a slow or busy machine does
not appear non-deterministic.

## Aggregation

Metrics are reported **per dataset and per engine**. Real and synthetic
populations are never combined into a single score. Totals, when shown, are
sums of sample counts, not averages of ratios.
