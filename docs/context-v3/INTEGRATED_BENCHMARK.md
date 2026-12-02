# Integrated Benchmark (Context Optimizer V3)

`scripts/benchmark_context_optimizer_v3.py` measures the whole pipeline on
fixtures whose ground truth is declared before running. It compares the full
structural rendering with the assembled V3 view and reports cold/warm latency
with medians and spread over repeated runs.

## What is measured

Per fixture, repeated `--repeats` times (default 5):

- integrated cold latency (cache warmed, first call);
- integrated warm latency (second call, cache hit);
- plain (no-cache) latency;
- tight-budget (512-token) status;
- assembled bytes, baseline bytes, estimated tokens and their stated mode;
- cold/warm semantic equivalence of the delivered sections and the
  requirement statuses;
- traced peak Python memory.

Every latency includes task classification, ranking, expansion, compression,
budget, evidence, assembly and serialization. Per-core benchmarks are not
summed; this is the real integrated cost.

## Ground truth, declared up front

| Fixture | Rule |
| --- | --- |
| `rls_positive` | every mandatory RLS requirement that is satisfiable must not be `unsatisfied` |
| `constraints_positive` | `TASK-INT-CONSTRAINTS` satisfied |
| `dependencies_positive` | `TASK-DEP-OBJECT-IDENTITY` satisfied |
| `rls_negative` | `TASK-RLS-STATE` **unsatisfied** (policy without RLS) |
| `ambiguous` / `generations` | analysis completes without inventing a choice |

The benchmark fails (exit 1) if any equivalence, requirement preservation or
ground-truth rule does not hold.

## Honest reading

- `baseline_bytes` is the full structural rendering of the same facts.
  `assembled_bytes` is the delivered agent view, which additionally carries
  mandatory metadata (coverage, limitations, requirements, decisions). They
  measure different things; **this is not a byte-reduction claim**.
- Warm is generally faster than cold because structural extraction is
  reused, but on small fixtures disk variance makes the two comparable; the
  report shows medians and spread rather than a single number.
- Token counts are **estimates** unless an exact tokenizer is supplied. No
  token saving, commercial-token saving or agent-capability gain is claimed.

### Measured on this machine (2026-12-01, 7 repeats)

CPython 3.13.3:

| Fixture | Cold median | Warm median | Status |
| --- | --- | --- | --- |
| rls_positive | ~19 ms | ~14 ms | complete_within_model |
| constraints_positive | ~21 ms | ~13 ms | partial |
| dependencies_positive | ~20 ms | ~10 ms | partial |
| rls_negative | ~15 ms | ~9 ms | partial |
| ambiguous | ~12 ms | ~7 ms | partial |
| generations | ~21 ms | ~13 ms | partial |

- Cold/warm equivalence: PASS on every fixture.
- Requirements preserved across cold and warm: PASS.
- All ground-truth rules met: PASS.
- Traced peak memory ≤ ~80 KB per fixture.
