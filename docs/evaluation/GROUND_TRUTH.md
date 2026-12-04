# Ground truth

Ground truth is the independent reference the engines are scored against. It is
**never** the engine's own output. This document explains how it was built and
what each status means.

## Sources

| Dataset / case | Anchor | How |
| --- | --- | --- |
| supabase_employees / tables | the SQL text | `create table ... employees` read directly |
| supabase_slack_clone / tables | the SQL text | five `create table public.X` read directly |
| supabase_slack_clone / edges | the SQL text | `references public.X` clauses read directly |
| supabase_partitions / tables | the SQL text | `create table sales/customers/products` read directly |
| supabase_user_management / tables | the SQL text | `create table profiles` read directly |
| supabase_user_management / security | the SQL text | `enable row level security`, three `create policy` present |

Every label was produced by reading the pinned files by hand, not by running
Migrivex. The SQLSTATE expectations (error engine) and the coverage
expectations (unsupported constructs) are anchored to the PostgreSQL catalogue
and the engines' own *declared* coverage lists, which are specifications baked
into the engines, not claims about any particular dataset.

## Status vocabulary

| Status | Meaning | How it is scored |
| --- | --- | --- |
| `confirmed` | independently checked fact | precision (when complete) / recall |
| `partial` | part of a fact, or a category not an exact id | recall only, reported under `details`, never merged |
| `unverified` | documented expectation, not checked | none |
| `not-evaluable` | static analysis cannot decide, or the engine declared it could not examine | none (listed under `not_evaluable`) |

A `complete` marker label declares that the label list enumerates **every**
object of a kind in the dataset. Only then is precision meaningful; without it
the label list is a sample and only recall is scored.

## Important honest cases

### Engine 03 (Security) on `supabase_user_management`

The file declares RLS and three policies. The engine returns
`status: partial`, `examined: 0`, with reasons including `rls:source_missing`
and `change:source_missing`. The declarations *exist* in the text, but on a
single-snapshot dataset (no prior state to diff against, plus a reference to
the undeclared managed `auth` schema) the engine could not examine them. This
case is therefore labelled **`not-evaluable`**: scoring it as a recall miss
would misrepresent an honest "I could not examine this" as a wrong answer.

### Engine 01 unsupported constructs

`CREATE DOMAIN` and `CREATE TYPE ... RANGE` are emitted by the AST engine as
`kind: "other"` objects named after the pglast statement class
(`CreateDomainStmt`, `CreateRangeStmt`), and the engine lists `other` in
`coverage.limited`. This is a known engine behaviour: unsupported statements
are *surfaced* (not silently dropped) but not given a semantic kind. It is
recorded as a limitation, not a ground-truth defect.

## What is not claimed

- No label claims a vulnerability exists in any real system.
- Absence of a finding is never ground truth for "safe".
- Cases the text cannot decide statically are `not-evaluable`, not guessed.
