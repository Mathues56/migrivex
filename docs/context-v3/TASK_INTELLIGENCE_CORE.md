# Core 01 — Task Intelligence

What the core does: reads one context request and returns a deterministic,
typed classification of it. It does not select context, count tokens or
compress anything.

## Contract

```python
TaskIntelligenceEngine(limits=None).analyze(
    request,          # str or dict
    *,
    context=None,     # optional TaskContext(migrations=..., postgres_version=...)
    limits=None,      # optional TaskLimits
) -> TaskReport
```

- Text input is parsed with `parse_text`; a mapping with `parse_structured`.
- Invalid input raises `ValueError`. A request that does not fit the limits
  raises `TaskV3Error` — it is refused, never half-classified.
- `TaskReport.to_payload()` returns the JSON envelope.

## Supported intents

Fourteen intents are declared; twelve are reachable from the catalogue, and
`GENERAL_QUERY` / `UNKNOWN` are the fallbacks.

`STRUCTURAL_INSPECTION`, `DEPENDENCY_ANALYSIS`, `SECURITY_REVIEW`,
`RLS_REVIEW`, `AUTHORIZATION_REVIEW`, `MIGRATION_PREFLIGHT`,
`COMPATIBILITY_REVIEW`, `INTEGRITY_REVIEW`, `LOCK_RISK_REVIEW`,
`ERROR_INVESTIGATION`, `HISTORICAL_INSPECTION`, `CONTEXT_RETRIEVAL`,
`GENERAL_QUERY`, `UNKNOWN`.

A request can carry several intents; each keeps its own terms and evidence.
`GENERAL_QUERY` is used when the request has no catalogue signal but does
mention a recognized object; `UNKNOWN` when nothing at all was recognized and
the caller should ask for clarification.

## Languages

English and Portuguese, selected by a fixed marker vocabulary
(`parse._PT_MARKERS`, `_EN_MARKERS`) after accent folding. The result is
`pt`, `en` or `unknown`. This is a bounded lexical heuristic, **not** language
identification and certainly not comprehension. Requests mixing both
languages, or in a third language, yield `unknown` and keep their intents:
catalogue phrases are matched after folding, so `políticas` still matches
`politicas`.

## Target recognition

A mentioned object becomes a target when it is:

1. schema-qualified (`public.orders`, `public.orders.customer_id`), or
2. quoted (`"Order Items"`, `"App"."Orders"`), or
3. introduced by a lead word (`for`, `of`, `table`, `granting`, `dropping`, …).

Rules that are enforced:

- The schema is **never** assumed. `schema: null` means "not stated".
- Unquoted parts are folded to lower case; quoted parts keep their exact
  spelling. A quoted `"Orders"` and an unquoted `orders` are different
  identities, exactly as PostgreSQL treats them.
- A kind word (`table`, `policy`, `role`, …) sets the kind only when it is
  adjacent to the name (optionally through an article). `RLS policies for
  public.orders` therefore records `orders` with kind `unknown`, not
  `policy`.
- A bare name with no lead word is recorded as an ambiguity *candidate*, not
  as a target. The classifier does not pick one.
- Repeated mentions of one object collapse into one target with merged
  evidence.

## Knowledge levels

`explicit_reference` — the request names it.
`resolved_in_history` — the optional reconstructed state declares it.
`inferred` — reserved; Core 01 never infers a target.
`ambiguous` — reserved for a candidate that may become a target later.
`unknown` — reserved.

## Structured requests

A mapping may declare `intent` or `intents`, `targets`, `include_history`,
`include_dependencies`, `sqlstate`, `candidate`, `migration` and
`postgres_version`. Unknown fields are rejected, not ignored. Each target may
carry `schema`, `name`, `kind`, `column`, `quoted`, `parent`; unknown target
fields are rejected too. A structured request takes priority over textual
inference: its intents are used as given.

## Requirements

Each intent expands into a fixed list of `TaskRequirement` values with stable
identifiers (`TASK-RLS-STATE`, `TASK-DEP-DIRECT`, …) and one of four
priorities: `MANDATORY`, `SUPPORTING`, `OPTIONAL`, `UNKNOWN`. Stable
identifiers exist so Core 05/06 can make budget decisions against named units
rather than prose.

Extra requirements are added for a declared `include_history`,
`include_dependencies` and a supplied SQLSTATE.

## Ambiguities

Codes currently emitted:

| Code | Meaning |
| --- | --- |
| `unqualified_name` | a bare name appeared with no lead word; recorded as a candidate |
| `schema_not_stated` | at least one target has no schema |
| `missing_target` | an object-scoped intent names no object |
| `missing_error_code` | an error investigation supplies no SQLSTATE |
| `embedded_sql_present` | the request embeds SQL, which is analyzed as data |
| `untrusted_instruction_text` | the request contains instruction-like text |

An ambiguity never causes a guess: the corresponding decision is left open.

## Coverage

`complete` when the classifier read the whole request within its limits and
found no ambiguity in what it had to state; otherwise `partial` with explicit
reasons (`rules_limit`, `targets_limit`, `untrusted_instruction_text`,
`embedded_sql_analyzed_as_data`, …). A refusal is not a classification.

## Input security

Every request is data. `parse_text` rejects control characters, requests over
16 384 characters or 65 536 bytes, and non-strings. Instruction-like text
(`ignore previous instructions`, `system:`, `you are now`, …) is reported as
an ambiguity and **cannot** add an intent, change a target or widen a
requirement — the tests compare a clean request with a hostile one and assert
the classification is identical.

Embedded SQL is confirmed by `pglast.parse_sql` and treated as data. A
sentence that merely begins with `drop` is not SQL.

## Determinism

Identical request, context and limits produce an identical payload except for
the measured `duration_ms`. Ordering follows request position and catalogue
order; there is no randomness and no clock dependency in the classification
itself.
