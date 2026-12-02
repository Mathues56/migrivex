# Context Optimizer V3 — Cache & Retrieval Core (Core 07)

Status: implemented. Core 08 remains planned.

Scope: reuse work that is provably still valid, rebuild the rest, and answer
identity queries over an already-admitted snapshot without re-running the
pipeline. It never executes SQL, never rebuilds Motor 01/02, and never claims
invalidation it cannot prove.

```
migration history
    -> STRUCTURAL layer   (Motor 01 AST objects, per file)
    -> TASK layer         (Core 01 classification, per request)
    -> TOKENS layer       (one count, per text + method)
    -> EVIDENCE layer     (validation summary, per selected set)
    -> retrieval          (identity/category queries over admitted units)
```

## Modules

| Module | Responsibility |
| --- | --- |
| `cache_model.py` | Contracts: key, namespace, entry, fingerprint, dependency, status, decision, limits, statistics, coverage, report. |
| `cache_identity.py` | Canonical fingerprinting; migration order preserved; key builder. |
| `cache_store.py` | One JSON record per key, atomic write, defensive read, eviction. |
| `cache_invalidation.py` | Declared upstream graph; dependency validation. |
| `retrieval_model.py` | Contracts: request filter, scope, cursor, unit, coverage, limits, report. |
| `retrieval_index.py` | Exact-match indices over identities; deterministic order. |
| `retrieval_engine.py` | Retrieval pipeline, ambiguity, pagination, stale-cursor refusal. |
| `cache_engine.py` | Layer lookups, structural integration, statistics aggregation. |

## Reused, not rebuilt

The existing `sql_toolkit.incremental_cache` already had a sound discipline:
one JSON file per content key, temp-file write with `os.replace`, defensive
read. Core 07 **reuses that discipline** rather than inventing a second
format, and **reuses `project.resolve_project`** for migration discovery and
symlink safety. It adds what the old cache lacked: typed validation of every
persisted field, a dependency graph, and a byte budget with bounded eviction.

It does **not** modify `context_optimizer.py` (the V2 query path) or the
incremental cache format.

## Which layers are cached, and why

| Layer | Cached | Identity | Why |
| --- | --- | --- | --- |
| Task classification | yes | normalized request + engine version | pure function of the request |
| Structural extraction | yes | file name + content + engine version | expensive, pure |
| Token count | yes | text + method + encoding + mode | exact only for the same method |
| Evidence validation | yes | selected set + contract version | depends on the selected set |

Deliberately **deferred** (not implemented), each because its identity is the
query or budget:

- corpus — rebuilt from cached structural records, cheap enough;
- lexical index — depends on the query terms;
- ranking — query- and budget-dependent;
- compressed representation — mode- and task-dependent;
- budget selection — depends on window and tokenizer;
- final report — query-dependent; reusing it would answer the wrong question.

## Identity, not a filename

A cache key is the SHA-256 of a canonical payload. The migration **order** is
preserved (a reordered history is a different history); the file **name** and
its **content digest** both enter the key (a rename is a different entry). A
timestamp is never used to prove identity, and the same mtime and size with
different content already produce different keys.

The per-project namespace is a hex digest of the project identity, so two
projects never share a namespace and a project name can never traverse out of
the cache directory.

## Fingerprint is not authenticity

A content digest proves the bytes match what was recorded. It does **not**
prove who wrote them: a party that can rewrite both the payload and its digest
defeats it. That is why a persisted record is still treated as untrusted
input and structurally validated on every read (see `CACHE_CONTRACT.md`).

## Invalidation is conservative

An entry is reused only when every dependency it declared still hashes to the
same value. A dependency that changed is `INVALIDATED`; a dependency that can
no longer be proved is `STALE`. A change to migration content or the engine
version invalidates everything downstream; a change to the tokenizer
invalidates only token counts. Selective invalidation is claimed only where a
rule can be shown — otherwise the fallback is global for the project.

## Retrieval is scoped and honest

A retrieval answers one question over one admitted snapshot, in deterministic
identity order:

- **found** — exactly one identity matched;
- **ambiguous** — several identities answered the same filter;
- **not_found** — nothing matched; this is *not* a claim that the object does
  not exist in the database.

A cursor is bound to the snapshot digest it was issued for. A cursor from a
different snapshot is refused (`UNAVAILABLE`, `stale_cursor`) rather than
answering a different context. Pagination walks the same order without
rebuilding the result list.

## What is never claimed

- A write is not a hit. Only lookups count toward the hit rate, and
  `hit_rate` is `None` when nothing was looked up.
- No universal speedup: a warm hit saves only the layers that hit.
- Timings include fingerprint, lookup, validation and serialization.
- No token saving is claimed without a tokenizer.
