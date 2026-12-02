# Context Correlation Core (Core 04)

Core 04 relates a reported error to facts the earlier engines already
established. It does not re-derive anything: it reads a report the caller
already has, and labels every match by how sure it is.

## What it does

- Takes a SQLSTATE and one or more `CorrelationTarget` identities.
- Reads optional reports supplied by the caller: AST V2 (`postgres_ast.extract`),
  Dependency Graph V2 (`DependencyGraph`), Security V2, Preflight V2 payloads,
  and a Context Optimizer V3 result.
- Produces one `CorrelationMatch` per (dimension, target), each with a status,
  a reason and the facts that produced it.
- Reports per-dimension coverage. A missing source is `NOT_RUN`; a source the
  policy deliberately does not consult for this code is also `NOT_RUN`, but it
  is listed separately in `sources_not_run`.

## Statuses

| Status | Meaning |
|---|---|
| `exact_match` | exactly one fact matched the target's identity |
| `ambiguous` | more than one fact matched |
| `unresolved` | no fact matched |
| `contradicted` | a fact contradicts the reported claim |
| `unsupported` | the dimension cannot inform this condition |
| `not_run` | the dimension was not consulted |

A lexical match is never treated as an identity match. `public.orders` in an
error does not resolve a `billing.orders` declaration; the adapter compares the
qualified identity.

## Policies

Which dimensions run depends on the code (`correlation_policy.py`):

| Condition | Dimensions consulted |
|---|---|
| `42P01` undefined_table | ast, graph, context |
| `42501` insufficient_privilege | security, ast, context |
| `23505` unique_violation | ast, graph |
| `2BP01` dependent_objects_still_exist | graph |
| `40001`, `40P01`, `25P02`, `57014` | none (no source can inform them) |

Class-level fallbacks exist for `42`, `23`, `22`, `3F`, `2B`.

## Honesty properties

- A source that is wanted but not supplied makes `coverage.complete` false and
  adds `source_unavailable` to the reasons. It is never silently treated as a
  clean zero.
- Transaction and resource codes deliberately consult nothing. A correlation
  report for them has empty matches and a coverage that says why.
- Every fact keeps its provenance (source and reference), so a later stage can
  check it.

## Boundaries

- No SQL, no database connection, no second parser, no second graph.
- The engine does not import the earlier engines to run them; the caller
  passes in reports that already exist.
