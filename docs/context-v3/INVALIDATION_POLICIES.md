# Invalidation Policies

An entry is reused only when everything it depends on still hashes the same.
This document states the declared upstream graph and the selective vs. global
split.

## Upstream graph

```
migration_history ─┬─> STRUCTURAL (AST objects for one file)
                   └─> EVIDENCE   (validation summary)
engine_version ──────> STRUCTURAL
task_request ────────> TASK, EVIDENCE
rendered_text ───────> TOKENS
counting_method ─────> TOKENS
selected_keys ───────> EVIDENCE
```

A layer is written only when **every** upstream dependency it declares is
supplied. A missing dependency is refused at write time
(`InvalidationError`), so a record can never be stored with a fabricated or
partial dependency set.

## Dependency validation

Given the stored dependencies and the digests the caller can prove now:

| Condition | Status | Reason |
| --- | --- | --- |
| every stored digest matches | `HIT` | `dependencies_match` |
| a digest changed | `INVALIDATED` | `dependency_changed:<name>` |
| a dependency cannot be proved now | `STALE` | `dependency_not_recorded:<name>` |
| a stored dependency is unknown now | `STALE` | `dependency_unknown_now:<name>` |
| no stored dependencies | `STALE` | `no_dependencies_recorded` |

`STALE` is deliberately distinct from `INVALIDATED`: "cannot confirm" is not
the same as "confirmed wrong", and the report says which happened.

## Selective vs. global

| Change | Invalidates | Scope |
| --- | --- | --- |
| migration content / order | STRUCTURAL, EVIDENCE | global for the project |
| engine version | STRUCTURAL | global for the project |
| task request | TASK, EVIDENCE | task-scoped |
| rendered text | TOKENS | text-scoped |
| counting method / tokenizer | TOKENS | text-scoped |
| selected keys | EVIDENCE | context-scoped |

A change to migration content is treated as global because it can change
identities, generations, the graph, evidence and every downstream result.
When no selective rule can be proved, the fallback is conservative: invalidate
everything derived from the changed upstream rather than reuse a possibly
stale value.

## What is *not* claimed

This is **conservative invalidation**, not perfect incremental invalidation.
The engine invalidates the layers it can attribute. It does not claim that a
change to one table leaves every other table's record valid unless the
dependency on that table's content is actually part of the key — for the
STRUCTURAL layer the key includes the whole file's content digest, so a file
change rebuilds that file's record and nothing it does not depend on.

No dependency-aware PostgreSQL graph is created here. The cache dependency
graph is bookkeeping about *records*, entirely separate from Motor 02's
object dependency graph, and it never re-derives object relationships.
