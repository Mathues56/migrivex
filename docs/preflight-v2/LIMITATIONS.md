# Preflight V2 — limitations

These statements bound what Engine 04 establishes. They are not caveats
added at the end; each one is a property of the design.

## Analysis object

- Only migration text is analyzed. Nothing reads a database, a dump, a
  catalog view or a live schema.
- Only declared structure is known. A table created outside the analyzed
  history does not exist for this engine.
- Absence of an object or finding in the analyzed history is never proof of
  absence in a real database.

## Coverage and certainty

- A domain reported `COMPLETE_WITHIN_MODEL` is complete **only within this
  model**; it says nothing about a live database.
- When any domain is incomplete, the observed classification is **not an
  upper bound** on the risk of the migration. A clean partial analysis may
  still miss a CRITICAL consequence.
- `NOT_RUN` is not clean. A component that did not run established nothing.
- `UNKNOWN` is not "no risk". It means the answer could not be established.

## Severity

- Severity is independent of confidence and never derived from it.
- The aggregate severity is a maximum, never a sum, never a probability,
  never a 0–100 score.
- CRITICAL is reserved for a data-destroying rule with direct evidence about
  a declared object.

## Locks, rewrites and scans

- Lock modes are documented PostgreSQL requirements, not observed locks.
- Contention, duration and downtime are never estimated.
- Whether a specific type conversion rewrites is not verified; the answer
  depends on the type pair and the server version.
- A declared `timeout` does not guarantee avoidance of downtime; only the
  declared value is observed.

## Dependencies and security

- A declared dependency is not proof of breakage; it is proof of a
  relationship.
- Security findings describe declared changes. Effective permissions and
  tenant isolation are never verified.
- Motor 03 snapshots are frequently incomplete on ordinary input; that is
  reported as an incomplete security domain, not as an internal error and
  not as an absence of security risk.

## Budget

- The shared ledger's limits are conservative work estimates, not absolute
  CPU or memory isolation.
- When the ledger refuses work the analysis is truncated; the returned
  findings are preserved and the truncation is stated in the response.

## Response size

- The response is bounded. When findings must be omitted to fit, the
  omission is stated explicitly and the serialization domain becomes
  `PARTIAL`. If even the metadata-only response cannot fit, the call raises
  rather than returning a partial envelope.

## What this is not

- Not an audit, not a safety guarantee, not a substitute for testing on a
  copy of the data, and not a verification of effective database state.
