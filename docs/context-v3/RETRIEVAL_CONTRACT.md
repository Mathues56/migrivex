# Retrieval Contract

A retrieval answers "which admitted units satisfy this filter", over one
snapshot, in one deterministic order. It is not another BM25 or PageRank: it
does no scoring and re-runs no engine.

## Filters

| Field | Matches |
| --- | --- |
| `kind` | exact unit kind |
| `name` | exact name |
| `schema` | exact schema (or `None`) |
| `subobject` | exact subobject (column's table, policy's table) |
| `generation` | exact declared generation |
| `signature` | exact function/procedure signature |
| `migration` | evidence site in that file |
| `requirement` | linked to that requirement id |
| `evidence_file` | evidence site in that file |
| `quoted` | declared quoted or not |

An unspecified field constrains nothing. Every specified field must match; the
match is exact, never fuzzy.

## Result status

| Status | Meaning |
| --- | --- |
| `FOUND` | exactly one identity satisfied the filter |
| `AMBIGUOUS` | several distinct identities satisfied it |
| `NOT_FOUND` | nothing in the admitted snapshot matched |
| `UNAVAILABLE` | the query could not run (e.g. stale cursor) |
| `OMITTED` | matched but cut by a limit |
| `UNSUPPORTED` | the filter asked for something not indexable |

`NOT_FOUND` is scoped to the admitted snapshot. It is **not** a statement that
the object does not exist in the database or in the full history.

## Scope

A retrieval runs over a `RetrievalScope`: the project, the ordered migration
names, and a snapshot digest of the admitted identities. Results over the
historical corpus are reported as such; the payload never asserts a live
database claim (`live_database_verified: false`).

## Pagination and cursors

- Results are ordered by identity key, independent of input order.
- A cursor carries `(scope, offset, limit)`, where `scope` is the snapshot
  digest it was issued against.
- A cursor whose scope does not equal the current snapshot is refused
  (`UNAVAILABLE`, `stale_cursor`), never silently answered against a
  different context.
- A cursor cannot widen the scope: the snapshot digest is checked first, and
  `limit` is clamped to `max_results`.
- Pagination walks the stable order; it does not rebuild the full result list
  to produce each page.

A cursor is a position, never an authorisation token.

## Selective evidence retrieval

Retrieval can locate what a requirement needs when it is present in the
admitted sources — a policy for a table, an RLS state fact, a foreign-key
reference, a table identity, historical evidence in a migration.

It cannot invent what the sources do not contain. In particular, it never
claims to retrieve `USING`/`WITH CHECK` expressions when those expressions
are not available in the admitted sources. Recovery of evidence and
resolution of a requirement are different things: a located unit does not by
itself satisfy a requirement; that remains Core 06's fact check.
