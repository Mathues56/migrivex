# Cache Contract

A persisted cache record is untrusted input. This document states what a
record must satisfy to be admitted, and what the store may never trust.

## On-disk record

One JSON object per key, at
`<cache root>/v3/<project hex>/<layer>/<digest>.json`:

```json
{
  "schema_version": 1,
  "key": {"layer": "structural", "project": "<hex>", "digest": "<hex>"},
  "dependencies": [{"name": "migration_history", "digest": "<hex>"}],
  "payload": { "...": "..." }
}
```

## Validation on read

A record is admitted as `HIT` only when **all** of the following hold. Any
failure is a miss or an explicit status, never a crash and never a silent
acceptance:

1. the file is a regular file, within the per-entry byte ceiling;
2. it parses as JSON (invalid JSON → `CORRUPTED`);
3. `schema_version` is an integer; a newer one → `INCOMPATIBLE`; an older or
   malformed one → `CORRUPTED`;
4. the stored key's `digest` equals the requested digest — a record whose own
   key disagrees with its location is a `MISS`;
5. `layer` and `project` match the requested key;
6. `payload` is a mapping;
7. every `dependencies` entry is `{name, digest}` with string fields.

Only after these pass does the engine validate the **dependencies** against
what it can prove now (`cache_invalidation.validate_dependencies`).

## Values that never enter a record

- credentials, tokens, private keys;
- full bodies of functions by default;
- raw SQL beyond what a structural record already carries;
- private information with no technical purpose.

A project identity is hashed before it becomes a path or a key component, so a
raw filesystem path never appears in the cache.

## Path safety

The record path is built only from `("v3", <project hex>, <layer>, <digest>)`,
where every component is validated hex or an enumerated layer. A caller's
string is never joined into a path, so `../` in a project name is refused at
construction (`CacheKey` requires hex), not sanitised at use.

## Atomicity

A write goes to a temporary file in the same directory, then `os.replace`
onto the final name. An interrupted write leaves the previous record intact or
no record — never a truncated valid-looking file. A write whose encoded size
exceeds `max_entry_bytes` is refused (`BYPASSED`), never written truncated.

## Concurrency

Writes are atomic at the filesystem level, so a reader sees either the old or
the new record, not a blend. This core does **not** implement inter-process
locking or a compare-and-swap between two concurrent writers: the last
`os.replace` wins, and both payloads are valid individual records. That is
sufficient for an idempotent key (same key ⇒ same semantic content) but is
**not** a claim of safety under a hostile concurrent writer. Documented as a
limitation, not papered over.

## Eviction

Storage is bounded by `max_total_bytes`. Eviction removes oldest records
first (by modification time, then by path) until the total fits, capped by
`max_evictions`; if the cap is reached with bytes still over budget,
`overflow` is reported rather than looping. The scan is bounded  by the
records present, not by an unbounded walk of the filesystem.

## Corruption behaviour

| Condition | Status | Effect |
| --- | --- | --- |
| missing file | `MISS` | rebuild |
| invalid JSON | `CORRUPTED` | rebuild |
| oversized file | `CORRUPTED` | rebuild |
| newer schema | `INCOMPATIBLE` | rebuild |
| key mismatch | `MISS` | rebuild |
| I/O or permission error | `UNAVAILABLE` | rebuild, never crash |

In every failure case the caller rebuilds the value and, where appropriate,
writes a fresh record. A corrupted record is overwritten by the next
successful write.
