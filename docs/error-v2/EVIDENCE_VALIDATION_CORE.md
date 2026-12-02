# Evidence Validation Core (Core 06)

Core 06 does not produce evidence. It checks the evidence Cores 01-05 produced
for internal consistency and refuses to let a partial stage look complete.

## Dimensions

Each dimension is validated and reported separately. There is no single
"valid / invalid" verdict.

| Dimension | What is checked |
|---|---|
| `error_parsing` | a record exists; parse coverage is honest; a non-five-char SQLSTATE is labelled invalid |
| `sqlstate_classification` | the classification belongs to the parsed code; class matches code prefix |
| `structural_identity` | no name silently mixes schemas or generations; fact references resolve |
| `root_cause_hypotheses` | a "supported" hypothesis cites evidence; a "contradicted" one cites contra evidence and not support |
| `context_correlation` | contradictions/ambiguities are surfaced; a missing source is a gap, not a defect |
| `resolution` | a `verify_*` names a prerequisite; a destructive rule names a risk; no drop without review; no execution claim |

## States

`complete_within_model` | `partial` | `unknown` | `unsupported` |
`not_run` | `not_applicable`

A dimension at `complete_within_model` cannot carry findings (enforced in the
model). `not_run` means the stage was not supplied - a fact about the run, not
a defect, so it carries no findings.

## Findings

| Kind | Raised when |
|---|---|
| `broken_reference` | a fact's reference has no source file |
| `incompatible_identity` | one name appears under more than one schema |
| `contradictory_evidence` | a match/ hypothesis contradicts itself |
| `coverage_overclaim` | a stage reports incomplete coverage but is treated as complete |
| `unresolved_identity` | a match is ambiguous |
| `missing_stage` | a required stage produced nothing |
| `historical_candidate_mix` | one name appears in more than one generation |
| `unsupported_claim` | a claim cites no support |
| `limit_reached` | a bound cut the work short |

## Integrated flow

`EvidenceEngine().run(error_input, ...)` runs the six cores in order:

```
Error Parsing -> SQLSTATE Intelligence -> Root Cause
              -> Context Correlation -> Resolution -> Evidence Validation
```

It returns `(evidence_report, stages)` where `stages` maps each core to its
report. The flow is internal only. It is deliberately **not** a CLI and **not**
an MCP tool: public integration belongs to a later batch (Core 08).

## Boundaries

- No new evidence, no SQL, no database, no external calls.
- The validator only reads attributes on reports; it imports the earlier
  models only for the field enum, never to re-run a core.
