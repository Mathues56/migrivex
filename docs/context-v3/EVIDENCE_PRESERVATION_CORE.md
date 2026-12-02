# Context Optimizer V3 — Evidence Preservation Core (Core 06)

Status: implemented. Cores 07–08 remain planned.

Scope: detect precisely which information each earlier core preserved, which
was omitted, why it was omitted, and what that omission costs the coverage of
the final context. It re-runs none of the earlier engines and fabricates no
fact, evidence site or provenance label.

```
TaskReport (Core 01)
  + RelevanceReport (Core 02)
  + ContextGraphReport (Core 03)
  + CompressionReport (Core 04)
  + TokenBudgetReport (Core 05)
  + optional Security V2 / Preflight V2 reports
    -> evidence registry (identity-keyed, deduplicated, provenance kept)
    -> requirement verification against facts, not category links
    -> reference validation (every reference must resolve)
    -> conflict detection on single-valued attributes
    -> per-stage loss attribution (where, not "last stage")
    -> per-dimension coverage (never one merged percentage)
    -> EvidenceReport
```

## Modules

| Module | Responsibility |
| --- | --- |
| `evidence_model.py` | Contracts: knowledge, status, coverage, stage, twelve loss kinds, record, requirement, loss, conflict, validation, limits, report. |
| `evidence_registry.py` | Build records from Core 04 units; deduplicate on the full evidence key including engine. |
| `provenance_tracker.py` | Observe which identities reached each stage; report where one disappeared. |
| `evidence_validator.py` | Verify each requirement against the fact it is about. |
| `loss_analyzer.py` | Compare stage membership; attribute losses; collect mandatory and source losses. |
| `evidence_engine.py` | Pipeline, coverage dimensions, metrics, resources, report. |

## What "preserved" means here

A requirement is **satisfied** only when a selected unit carries the *fact*
the requirement is about. A unit linked by category is **association**; the
audit reports `linked_units_selected_but_no_supporting_fact` and marks the
requirement `UNSATISFIED`. This is the Core 05 defect corrected.

- `rls_state` needs a `security.rls` fact. A policy can exist while RLS is
  never enabled; that is `UNSATISFIED`, never `SATISFIED`.
- `policies` needs `policy.on_table`.
- `roles` needs `authorization.policy_role`.
- `grants` needs `authorization.acl`.
- `security_evidence` needs `expression.policy_expression`.
- A category the model cannot verify is `UNSUPPORTED` — not satisfied.

Full mapping: [REQUIREMENT_VERIFICATION.md](REQUIREMENT_VERIFICATION.md).

## Twelve loss kinds, one stage each

| Kind | Stage | Meaning |
| --- | --- | --- |
| `source_unavailable` | TASK | Evidence file is not among the migrations. |
| `retrieval_omission` | RANKING | An object ranked out. |
| `expansion_omission` | EXPANSION | A neighbour not expanded. |
| `representation_omission` | COMPRESSION | A fact not rendered at its mode. |
| `budget_omission` | BUDGET | A unit did not fit. |
| `mandatory_evidence_missing` | EVIDENCE | A mandatory requirement has no supporting fact. |
| `broken_reference` | EVIDENCE | A unit references an identity the registry lacks. |
| `ambiguous_identity` | EVIDENCE | A target matched more than one object. |
| `conflicting_evidence` | EVIDENCE | Two values for one single-valued attribute. |
| `unsupported_fact` | EVIDENCE | The representation cannot carry the fact. |
| `coverage_incomplete` | EVIDENCE | An upstream report declared itself partial. |
| `resource_limit` | EVIDENCE | A limit truncated the audit itself. |

A loss is recorded at the stage it happened, once, via the provenance
tracker — not at every stage it was absent from.

## Single-valued vs set-valued facts

A conflict is two values for one **single-valued** attribute (`security.rls`,
`column_type.type`). Set-valued attributes are several true statements at
once and never conflict:

- a policy granted to two roles is one policy with two roles;
- a table with two foreign keys has two dependencies.

Treating these as conflicts is a false alarm, and it is why the older
detector crashed on a multi-role policy. See
[PROVENANCE_CONTRACT.md](PROVENANCE_CONTRACT.md).

## Twelve coverage dimensions, reported separately

`structural_identity`, `facts`, `dependencies`, `evidence`, `requirements`,
`security`, `preflight`, `historical_continuity`, `representation`, `budget`,
`references`.

There is no single number. A run that preserves every fact but cannot verify
half its requirements is not "80 % covered"; it is two facts about two
different questions. `security` and `preflight` are `NOT_RUN` when those
reports were not supplied — not "complete".

## Metrics, and what they are not

| Metric | Denominator |
| --- | --- |
| `fact_recall` | Facts of all admitted Core 04 units. |
| `evidence_recall` | Evidence sites in the registry. |
| `mandatory_requirement_recall` | Mandatory requirements from Task Intelligence. |
| `broken_reference_rate` | Unit references validated. |

These are **internal retention** numbers over the model's own declarations.
They are not ground-truth recall, and a value of `1.0` says only that the
model kept what it itself declared. A zero denominator yields `None`, never
`0.0`. No metric is presented as "100 % evidence recall" — the audit is
honest that it cannot see what was never declared.

## What this core will not do

- It will not fabricate a position for evidence it cannot locate.
- It will not promote an inference to a direct observation.
- It will not report a requirement satisfied on a category link.
- It will not merge two stages' coverage into one percentage.
- It will not resolve a conflict — it preserves it and says so.
- It will not claim it detected what it did not.
