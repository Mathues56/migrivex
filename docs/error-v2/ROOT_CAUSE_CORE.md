# Root Cause Core (Engine 06, Core 03)

Produces bounded, evidence-bound hypotheses. It never runs the other engines,
never contacts a database, and never claims a confirmed cause.

## Hypothesis states

| State | Meaning |
| --- | --- |
| `SUPPORTED_BY_STATIC_EVIDENCE` | supplied facts (e.g. declared/absent/dropped) support the hypothesis |
| `CONSISTENT_WITH_REPORTED_ERROR` | the condition matches without contradicting evidence |
| `INFERRED` | a possibility from the code/message alone; nothing confirms it |
| `UNKNOWN` | nothing to judge |
| `CONTRADICTED_BY_AVAILABLE_EVIDENCE` | supplied facts contradict the hypothesis |

No percentage confidence is used. Weights would imply a calibration this
static engine does not have.

## Rules

Each rule has a stable id, an activation SQLSTATE, a hypothesis *statement*, a
category, its limitations and what additional information would be needed.
Rules are in family families: `ERR-STRUCTURAL-*`, `ERR-DEPENDENCY-*`,
`ERR-INTEGRITY-*`, `ERR-AUTHORIZATION-*`, `ERR-TYPE-*`, `ERR-TRANSACTION-*`,
`ERR-LOCK-*`, `ERR-RESOURCE-*`.

Activation is by **code**, never by message words, so a localized message
never disables a rule. The message is used only to extract object identities.

## Evidence and contradiction

Facts are optional and supplied by the caller, e.g.:

```python
RootCauseEngine().analyze(
    "42P01",
    message='relation "public.orders" does not exist',
    facts={"public.orders": {"declared": True}},
)
```

A supplied fact affects only the rule it directly evidences. A declaration
`True` turns "undefined table" into `CONTRADICTED_BY_AVAILABLE_EVIDENCE`; it
does **not** make "table was dropped" more likely — that would invent
causation from a different fact.

The engine never picks one hypothesis arbitrarily. Several may remain valid.

## Identity extraction

Quoted identifiers, including `"schema"."name"`, are joined into a whole
qualified identity and preserved as written. A bare qualified name
(`public.orders`) is recognized. Unquoted identifiers are not normalized to a
schema by assumption.

## Per-code coverage

| Code | Family | Notes |
| --- | --- | --- |
| 42P01 | structural | not declared / order / dropped — three possibilities |
| 42703 | structural | not declared / generation |
| 42883 | dependency | not declared / overload |
| 3F000 | dependency | schema mismatch |
| 23502/23503/23505/23514/23P01 | integrity | per-constraint hypotheses |
| 2BP01 | dependency | dependent objects exist |
| 42501 | authorization | privilege vs RLS — mechanism not determined |
| 42804/42846/22P02/22001/22003 | type | per-condition |
| 42601 | structural | syntax / version |
| 42P07/42701/42710 | structural | duplicate |
| 40001/40P01/25P02/25001 | transaction | per-condition |
| 55P03 | lock | holder unknown |
| 57014 | resource | cause not established from code |

## Explicit refusals

- A `42501` is never reported as "RLS caused it" merely because RLS exists;
  the rule states the mechanism is undetermined and lists what is needed.
- No rule recommends disabling RLS, granting indiscriminate privileges,
  using SUPERUSER, exposing service_role, or bypassing authorization.
- A cancellation (`57014`) is not assumed to be a `statement_timeout`.
- Absence of an object from the analyzed history is never presented as proof
  of absence in the database.
