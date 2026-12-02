# Lock & Execution Risk Core — Contract

Engine 04, Core 6. This document states what the engine reports about locks,
rewrites, scans, transactions and timeouts, and what it never claims.

## Core 05 integration

Core 05 (Integrity Intelligence) now exists (see `INTEGRITY_CORE.md`). This
core consumes it **optionally**: `LockEngine.analyze(...,
integrity=report)` joins the two cores on statement evidence and uses the
declared constraint facts to

- add a `SHARE ROW EXCLUSIVE` requirement on a foreign key's referenced
  table when Core 05 proves the constraint is a foreign key (covering the
  inline `CREATE TABLE` case whose referenced table the coarse Core 02 flag
  may not name),
- classify scans by the *actual* constraint kind (foreign key scans both
  tables; `PRIMARY KEY`/`UNIQUE` builds an index; `CHECK` scans the table;
  `NOT VALID` defers the scan),
- record cross-core disagreement (`fk_flag_disagreement`,
  `fk_state_disagreement`) as an explicit unknown rather than silently
  preferring one core.

When no Core 05 report is supplied the engine behaves exactly as before and
uses only what Core 02 exposes on the operation.

## Objective

Investigate, statically and conservatively:

- the table-level lock modes an operation *may* take,
- whether those modes can block concurrent reads or writes,
- possible table rewrites and scans,
- declared transaction incompatibility (CONCURRENTLY),
- declared timeout settings,

and represent every limitation explicitly. The engine **never** asserts that
a lock was acquired, never estimates duration, and never assigns severity.

## Package layout

    src/sql_toolkit/preflight_v2/
        lock_model.py        immutable contracts
        lock_matrix.py       the 8x8 documented conflict matrix
        lock_catalog.py      deterministic rule catalog
        lock_rules.py        operation -> lock requirements
        rewrite_analysis.py  rewrite + scan status
        execution_risk.py    timeouts / transaction helpers
        lock_engine.py       orchestration, shared budget

## Lock model

`LockMode` holds the eight table modes plus `ROW_LEVEL`, `ADVISORY`,
`UNKNOWN`. `LockScope` distinguishes `TABLE`, `ROW`, `ADVISORY`, `UNKNOWN`.
Row/advisory modes are never fed to the table matrix.

`LockRequirement` records mode, scope, target, conditions, knowledge,
limitations and evidence. A single operation may produce several
requirements on several objects (for example a foreign key on the source and
the referenced table).

## Lock conflict matrix

See `LOCK_MATRIX.md`. Immutable, symmetric, matching the documented conflict
counts. The engine derives "blocks reads" (conflicts with `ACCESS SHARE`)
and "blocks writes" (conflicts with `ROW EXCLUSIVE`).

## Operation → lock mapping (documented)

| Operation | Table lock (documented) |
| --- | --- |
| `DROP TABLE`, `TRUNCATE` | ACCESS EXCLUSIVE |
| `ALTER TABLE` column/constraint changes | ACCESS EXCLUSIVE |
| `ADD CONSTRAINT ... REFERENCES` | ACCESS EXCLUSIVE on source **and** ROW SHARE on the referenced table |
| `VALIDATE CONSTRAINT` | SHARE UPDATE EXCLUSIVE |
| `CREATE INDEX` | SHARE |
| `CREATE INDEX CONCURRENTLY` | SHARE UPDATE EXCLUSIVE |
| `DROP INDEX` | ACCESS EXCLUSIVE (on the index) |
| `REINDEX` | SHARE; `REINDEX CONCURRENTLY` (PG12+) SHARE UPDATE EXCLUSIVE |
| `VACUUM` | SHARE UPDATE EXCLUSIVE; `VACUUM FULL` ACCESS EXCLUSIVE |
| `ANALYZE` | SHARE UPDATE EXCLUSIVE |
| `REFRESH MATERIALIZED VIEW` | EXCLUSIVE (CONCURRENTLY: SHARE UPDATE EXCLUSIVE) |
| `INSERT`/`UPDATE`/`DELETE` | ROW EXCLUSIVE + row-level locks |
| `LOCK TABLE` | the explicitly declared mode |
| `CREATE TABLE` | ACCESS EXCLUSIVE, but no conflict signal (no prior access) |

Referenced tables, declared lock modes and flags come from the parser via
minimal Core 02 extensions (`related_targets`, `flags`); nothing is invented.

## Rewrite intelligence

| Case | Status |
| --- | --- |
| `VACUUM FULL` | `REWRITE_REQUIRED_WITHIN_MODEL` |
| `DROP COLUMN` | `REWRITE_NOT_REQUIRED_WITHIN_MODEL` |
| `ADD COLUMN` (no default) | `REWRITE_NOT_REQUIRED_WITHIN_MODEL` |
| `ADD COLUMN` with default, PG < 11 | `REWRITE_REQUIRED_WITHIN_MODEL` |
| `ADD COLUMN` with default, PG ≥ 11 | `REWRITE_POSSIBLE` (volatile default may still rewrite; volatility not evaluated) |
| `ADD COLUMN` with default, version unknown | `UNKNOWN` |
| `ALTER COLUMN TYPE` | `REWRITE_POSSIBLE` (conversion not verified per type) |

No claim that every type change or every `ADD COLUMN ... DEFAULT` rewrites.

## Scan intelligence

| Case | Status |
| --- | --- |
| `SET NOT NULL`, PG < 12 | `SCAN_REQUIRED_WITHIN_MODEL` |
| `SET NOT NULL`, PG ≥ 12 | `SCAN_POSSIBLE` (a valid CHECK may avoid it; not verified) |
| `ADD CONSTRAINT` | `SCAN_REQUIRED_WITHIN_MODEL` |
| `ADD CONSTRAINT ... NOT VALID` | `SCAN_NOT_REQUIRED_WITHIN_MODEL` (VALIDATE still scans) |
| `VALIDATE CONSTRAINT` | `SCAN_REQUIRED_WITHIN_MODEL` |
| `CREATE INDEX [CONCURRENTLY]` | `SCAN_REQUIRED_WITHIN_MODEL` |

No row counts, no duration.

## Transaction intelligence

Uses Core 02 `TransactionContext`. `CONCURRENTLY` inside a declared `BEGIN`
block yields `transaction_incompatible = True` and `LOCK-TRANSACTION-CONCURRENT`.
An unknown context (no `BEGIN` seen) is reported as
`transaction_context_unknown`; the absence of `BEGIN` proves nothing about an
external runner.

## Timeout intelligence

Recognises `lock_timeout`, `statement_timeout`,
`idle_in_transaction_session_timeout`. Parses a bare integer (ms) or a
documented unit (`us`, `ms`, `s`, `min`, `h`, `d`); anything else is unknown.
Distinguishes `session`, `local` (`SET LOCAL`) and `reset`. A declared value
never guarantees avoidance of downtime and the effective server setting is
unknown.

## PostgreSQL version context

Version-gated behaviour (PG11 defaults, PG12 scan avoidance, PG12
`REINDEX CONCURRENTLY`) applies only with a known version; otherwise it is
reported as unknown. The parser version is never the server version.

## Resource accounting

One `LockLimits` budget is shared across all operations (operations,
targets, rules, comparisons, relations, evidence, findings, work).
Truncation stops cleanly, records `<resource>_limit`, preserves valid
results and never reports complete coverage.

## Evidence

Signals and requirements carry candidate evidence (`origin: "candidate"`).
No SQL bodies or values are stored.

## Benchmark

`scripts/benchmark_lock_v2.py` — static analysis only (never migration
execution time), Windows 10 / Python 3.13:

| Scenario | ms | ops | lock comparisons | truncated | deterministic |
| --- | --- | --- | --- | --- | --- |
| many_ddl_500 | 114.1 | 500 | 1000 | no | yes |
| many_indexes_300 | 53.1 | 300 | 600 | no | yes |
| many_foreign_keys_200 | 68.4 | 200 | 800 | no | yes |
| extended_transaction | 53.3 | 200 | 400 | no | yes |
| budget_pressure | 11.5 | 50 | 100 | yes (operations_limit) | yes |

`tracemalloc` peak ≈ 2.02 MB (Python-tracked only).

Re-measured after the Core 05/06 integration. Wall-clock (`perf_counter`,
no `tracemalloc`) is unchanged for every scenario; the FK scenario rises
from the earlier 58.1 ms because the referenced-table lock mode is now
`SHARE ROW EXCLUSIVE` (correct) instead of `ROW SHARE`, so it correctly
emits 200 more `LOCK-CONFLICT-WRITES` signals (600 total vs 400). Under
`tracemalloc` each additional immutable signal allocation adds tracking
cost; without it the FK scenario is ~15.6 ms. The change is semantic, not
algorithmic: comparisons and relations examined are identical.

## References

| Source | Use | License |
| --- | --- | --- |
| PostgreSQL docs: Explicit Locking, ALTER TABLE, CREATE/DROP INDEX, REINDEX, LOCK, Client Connection Defaults | semantic authority | PostgreSQL License |
| [flvmnt/pgfence](https://github.com/flvmnt/pgfence) | design reference | MIT |
| [sbdchd/squawk](https://github.com/sbdchd/squawk) | design reference | Apache-2.0 |
| [stripe/pg-schema-diff](https://github.com/stripe/pg-schema-diff) | design reference | MIT |

No external code was imported or executed.

## Known limitations

- Static requirements only; locks are never observed, durations never
  estimated, downtime never predicted, deadlocks never predicted.
- Core 05 (Integrity) is optional; when supplied, declared constraint facts
  enrich FK locks and scans, and any disagreement between the cores is
  recorded as an unknown. Without it, constraint/index facts come only from
  Core 02.
- Concurrency level, row counts, table sizes, active locks, infrastructure
  and effective configuration are unknown.
- No severity (Core 08); no automatic execution; no MCP surface here.
