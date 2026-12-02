# Provenance Contract

Every evidence record in Core 06 carries provenance, and every loss names the
stage that caused it. This document states what provenance may and may not
claim.

## Identity of an evidence site

An evidence site is `(file, line, column, engine)`. Two engines reporting the
same source position are two records: they are two independent observations,
and collapsing them would hide one engine's view.

- A record with no usable `file`, or a non-positive `line`/`column`, is
  **not created**. A position is never guessed, interpolated or defaulted.
- `identity_from(evidence)` returns `None` for such a record; the caller keeps
  the omission, it does not invent a location.

## Record deduplication

`record.key()` includes the origins. Two records are the same record only when
they describe the same identity from the same origins. Deduplication never
merges across engines.

## Stage observation

`ProvenanceTracker` observes, per stage, which identity keys were present:

| Stage | Source of membership |
| --- | --- |
| RANKING | `RelevanceReport.ranked` |
| EXPANSION | `ContextGraphReport.units` |
| COMPRESSION | `CompressionReport.units` |
| BUDGET | `TokenBudgetReport.selected` |

For each key, the tracker records `first_seen` and `last_seen` and the ordered
list of stages it appeared in. `disappeared_at(key, final_keys)` returns the
last stage the key was seen at when it is absent from the final set — the
stage it was lost after, not the last stage that happened to run.

## Loss attribution

A loss is created **once**, at the stage it occurred:

- a compression loss becomes an evidence loss at `COMPRESSION`;
- a budget omission at `BUDGET`;
- a mandatory requirement with no supporting fact at `EVIDENCE`;
- a source file missing from the history at `TASK`.

The engine does not re-report one disappearance at each later stage. A unit
dropped at BUDGET appears once, as `budget_omission`, stage `BUDGET`.

## Conflict provenance

`EvidenceConflict` requires two **values**. It does not require two origins.
When one engine read both migrations, that engine is the sole true origin of
both values, and the record says so:

```
conflict on public.orders: rls = disabled | enabled (origin: graph)
```

Repeating that origin to reach a count of two would be fabricated provenance.
The contract therefore validates `values >= 2` and `origins >= 1`, not
`origins >= 2`. This was previously a defect: a policy granted to two roles
produced a "conflict" whose origins collapsed to one and crashed the audit.
Set-valued attributes no longer conflict at all, and a real single-origin
conflict is allowed.

## What provenance is never used for

- It is never inferred from a name, a similarity score or a ranking position.
- It is never attached to a fact that an engine did not actually establish.
- It is never used to claim a requirement is satisfied. Satisfaction is a
  fact check, not a provenance check.
