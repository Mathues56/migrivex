# Context Optimizer V3 — Semantic Compression Core (Core 04)

Status: implemented. Cores 05–08 remain planned.

Scope: re-render facts the existing engines already established, at the
narrowest representation that keeps them honest. It selects no context
(`context_selected: false`), counts no tokens and never claims the compact
text is equivalent to the SQL it came from.

```
TaskReport (Core 01)
  + RelevanceReport (Core 02, optional)
  + ContextGraphReport (Core 03, optional)
  + declared Preflight SchemaState (optional; column types)
    -> admitted units (ranking order, then graph expansion)
    -> normalized facts (AST V2, Motor 02 edges, Preflight state)
    -> deduplication by structural identity + fact key + origin
    -> task-aware mode per unit (protection first)
    -> rendering + recorded losses
    -> CompressionReport
```

## Modules

| Module | Responsibility |
| --- | --- |
| `compression_model.py` | Immutable contracts: fact, identity, evidence, unit, decision, loss, limits, coverage, report. |
| `structural_normalizer.py` | Turn engine records into `SemanticFact`; never derive a new fact. |
| `semantic_deduplicator.py` | Merge by structural identity and fact key, preserving every origin. |
| `representation_catalog.py` | The four renderings and the byte baseline. |
| `compression_rules.py` | Protection, mode choice, dedup outcomes, truncation. |
| `compression_engine.py` | Pipeline, budget, losses, metrics, coverage. |

## Representation modes

| Mode | Renders |
| --- | --- |
| `STRUCTURED_FULL` | every fact, `kind.attribute = value` |
| `COMPACT` | every fact, header already carries identity; no `kind.` prefix |
| `REFERENCE` | header plus the evidence site `file:line:col` |
| `IDENTITY_ONLY` | header only |

None of these is an equivalence proof. `REFERENCE` does not replace a
mandatory fact: a unit carrying a MANDATORY requirement is kept at
`STRUCTURED_FULL` regardless of the requested mode, and that decision is in
the report.

## Facts and origins

A fact is one structural statement: a column exists, a type is
`numeric(12,2)`, a policy is attached to a table, an index covers a column.
Each fact records which engine established it (`ast`, `graph`, `preflight`,
`task`).

The same fact established by two engines is **not** a duplicate: both records
are kept, each with its own origin, and the unit lists both engines. Only a
repeated `(fact, origin)` pair is removed, and that is recorded as
`duplicate_fact_removed`.

## Where facts come from

| Fact | Source |
| --- | --- |
| columns, constraints, index shape, policy attachment | AST V2 |
| column type, modifiers, array bounds, NOT NULL, default | Preflight reconstructed state |
| foreign keys, view references, policy roles, RLS state, schema membership | Motor 02 typed edges |
| policy expression columns | Motor 02 `policy_expression_reference` |

A fact that no source provides is **not** produced. A declared column type
without Preflight state renders as `type = unknown`, never as a guess. A
missing `NOT NULL` is `unknown`, never `false`.

## Deduplication rules

Merged only on identical structural identity: kind, schema, name, subobject,
signature and generation. Never merged:

- the same name in two schemas;
- two generations of one name;
- two function overloads;
- two policies with different declarations;
- two facts that disagree (kept, with `conflicting_fact_preserved`).

## Protection and loss

Units linked to a MANDATORY requirement are `protected`: they render at
`STRUCTURED_FULL` and are counted in `coverage.mandatory_preserved`. If a hard
limit drops one, coverage is incomplete and the reason is reported.

Every transformation records a `CompressionLoss` with a closed kind:
`duplicate_fact_removed`, `compressed_representation`, `identity_only_
rendering`, `referenced_to_origin`, `mandatory_evidence_missing`,
`unsupported_representation`, `conflicting_fact_preserved`,
`truncated_by_limit`, `optional_description_omitted`,
`historical_detail_referenced`, `expression_not_available`.

Information that is absent from the engines is `not_available_in_source` and
is **not** counted as a reduction this core achieved.

## Metrics

`metrics` reports UTF-8 bytes and characters before and after, the byte
reduction `1 - compressed/original`, unit and fact counts, evidence records
and loss count. `measurement` states in the payload that these are bytes and
characters, not tokens.

The baseline is the same admitted units rendered at `STRUCTURED_FULL`, not the
source migrations. Comparing against source text would credit the compressor
for facts the engines never extracted; comparing full-versus-rendered measures
only what the rendering changed. Payload metadata is never excluded from the
baseline to inflate a reduction.

## What is not done here

- No token count and no token budget (Core 05).
- No final context selection (Core 08).
- No LLM-based equivalence judgement; nothing is decided by similarity.
- No SQL executed and no database contacted.
