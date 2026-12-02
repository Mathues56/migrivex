# Context Optimizer V3 — Context Assembly Core (Core 08)

Status: implemented. This completes Motor 05.

Scope: run the eight cores as one pipeline over a shared budget, admit
optional Motor 03/04 reports only when a task needs them, serialize a
versioned JSON contract, and expose the result through a Python API, a CLI
command and an MCP tool. It re-derives nothing and never executes SQL.

```
request
  -> Task Intelligence (01)
  -> Relevance & Ranking (02)
  -> Context Graph (03)
  -> Semantic Compression (04)
  -> Token Budget (05)
  -> Evidence Preservation (06)
  -> bounded recovery summary
  -> assembly + verification
  -> versioned JSON contract (serialized, validated)
```

## Modules

| Module | Responsibility |
| --- | --- |
| `assembly_model.py` | Contracts: request, options, result, status, section, reference, metadata, coverage, statistics, limits, decision. |
| `assembly_engine.py` | Build sections from the reports; verify the assembly; derive coverage. |
| `context_contract.py` | Versioned JSON document, validation, bounded serialization with structural reduction. |
| `context_engine.py` | `ContextOptimizerV3` — orchestration, budget, cache warm-up, status. |
| `cli.py` | `migrivex context-v3` command. |
| `context_v3_cli.py` | Thin wrapper for the CLI dispatcher. |

## Status values

| Status | Meaning |
| --- | --- |
| `complete_within_model` | Every required section fit and verified; coverage complete. |
| `partial` | A section was omitted, a requirement unmet, or coverage incomplete. |
| `empty` | No sections could be assembled. |
| `invalid_request` | The request was rejected before analysis. |
| `resource_limit` | A hard limit stopped the run. |
| `tokenizer_unavailable` | An exact count was requested but no exact tokenizer existed. |

`complete_within_model` does **not** mean complete knowledge of the schema,
nor that a live database was verified. The JSON contract always carries
`sql_executed`, `database_modified` and `live_database_verified` as `false`.

## Sections

`task`, `targets`, `structural`, `dependencies`, `security`, `integrity`,
`migration`, `historical`, `evidence`, `unmet`, `coverage`, `limitations`,
`resources`.

Only sections with content are emitted, except the mandatory ones (`task`,
`coverage`, `limitations`) which are always present so a consumer can always
see what was and was not established.

## Assembly fidelity

`verify_assembly` checks the emitted sections against the reports they came
from: mandatory sections present, a selection not silently empty, and an
unmet mandatory requirement always surfacing in the `unmet` section. A
verification failure becomes a coverage reason, not silence.

## Recovery is bounded and honest

The recovery step does not silently re-run extraction. It summarizes, per
unmet requirement, whether the information is recoverable from the admitted
sources and which facts are missing. A requirement whose source genuinely
lacks the fact is reported as unrecoverable rather than retried. The number
of attempts is bounded by `ContextLimits.max_recovery_attempts`.

## Global resource accounting

`ContextLimits` bounds the whole run (files, units, facts, work, output
bytes, recovery attempts, sections). Per-core reports carry their own
resource counts (units examined, comparisons, iterations, recounts), and the
assembled result records the budget and compression resources. Timing is
kept on the in-memory result for benchmarks but excluded from the serialized
contract, so identical runs produce identical documents.
