# Integrated Benchmark: Error Intelligence V2 (Engine 06, Cores 01-08)

Script: `scripts/benchmark_error_intelligence_v2_integrated.py`

Twenty-two scenarios, each with an expectation declared **before** the run
(`SCENARIOS` in the script). The script measures the **unified** pipeline
through `ErrorIntelligenceV2`, so timings include the orchestrator, not a core
in isolation. It exits non-zero if any expectation is unmet.

## What is and is not claimed

**Measured:** wall-clock median and spread per scenario, Python-tracked peak
memory, hypothesis / evidence / recommendation counts, contradictions,
omissions, broken references, determinism, contract validity.

**Not claimed:** live-database root-cause accuracy, resolution success rate,
or token savings. The pipeline is static and no tokenizer is applied.

## Scenario set

| # | Scenario | Expectation |
| --- | --- | --- |
| 01 | undefined table | partial, ≥1 hypothesis, structural |
| 02 | undefined column | ≥1 hypothesis, structural |
| 03 | undefined function | ≥1 hypothesis, dependency |
| 04 | duplicate object | ≥1 hypothesis, structural |
| 05 | unique violation | ≥1 hypothesis, integrity |
| 06 | foreign key violation | ≥1 hypothesis, integrity |
| 07 | NOT NULL violation | ≥1 hypothesis, integrity |
| 08 | check violation | ≥1 hypothesis, integrity |
| 09 | permission denied | ≥1 hypothesis, authorization |
| 10 | type mismatch | ≥1 hypothesis |
| 11 | syntax error | ≥0 hypotheses |
| 12 | deadlock | ≥0 hypotheses |
| 13 | serialization failure | ≥0 hypotheses |
| 14 | failed transaction | ≥0 hypotheses |
| 15 | query canceled | ≥0 hypotheses |
| 16 | incompatible migration | ≥1 hypothesis, with AST |
| 17 | incomplete history | ≥1 hypothesis, with AST |
| 18 | ambiguous identity | ≥1 hypothesis, with AST |
| 19 | contradicted evidence | ≥1 hypothesis, contradicted present |
| 20 | unspecialized code | 0 hypotheses |
| 21 | long input | ≥0 hypotheses |
| 22 | budget pressure | truncated |

## Invariants checked on every run

Every row additionally asserts, for the delivered document:

- every evidence reference resolves to a delivered id (hypotheses and
  recommendations both);
- `validate_document` returns no problems;
- all six contract flags are exactly `false`;
- the JSON text is byte-identical across repeats (determinism).

## Baseline (this environment, 5 repeats)

```text
all_expectations_met : true
scenarios            : 22
total_ms (median of medians) : ~13.9 ms
total_ms max                 : ~20.4 ms
total_ms min                 : ~11.7 ms
peak Python-tracked bytes    : ~79 KB
broken references            : 0
deterministic                : all true
```

These numbers are local and indicative. They are not a performance
guarantee and are not comparable across machines.
