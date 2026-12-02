# Operation Intelligence Core — Contract

Engine 04, Core 2. This document states what the operation intelligence
layer recognizes, how it classifies, and what it never asserts.

## Objective

Interpret SQL operations semantically: their declared nature, their
declared effects and their potential consequences. Recognition is
independent of whether the Migration State Core (Core 01) can fold the
operation into structural state — an operation Core 01 declines may still be
recognized here. Recognition is syntactic; it never proves the statement
would execute, nor its effect on a live database.

## Location in the package

    src/sql_toolkit/preflight_v2/
        operation_model.py       immutable contracts
        operation_catalog.py     centralized operation definitions
        operation_classifier.py  AST -> operation records
        operation_rules.py       initial semantic signals (no severity)
        operation_engine.py      orchestration (txn, version, state)

## Four separated things

Every record keeps these distinct, and never merges them:

- **Declared changes** (`declared_changes`): what the statement says it does.
- **Potential effects** (`potential_effects`): what may follow, stated as a
  possibility, never a proof.
- **Unknowns** (`unknowns`): what the analysis could not establish.
- **Unrecognized**: `OperationKind.UNRECOGNIZED` for statements outside the
  modelled set.

## Categories (non-exclusive)

`STRUCTURAL`, `DESTRUCTIVE`, `DATA_MANIPULATION`, `CONSTRAINT`, `INDEX`,
`TRANSACTION`, `SECURITY`, `MAINTENANCE`, `UNKNOWN`.

An operation may carry several. Examples: `DROP COLUMN` is `STRUCTURAL` and
`DESTRUCTIVE`; `TRUNCATE` is `DATA_MANIPULATION` and `DESTRUCTIVE`;
`DROP INDEX` is `INDEX`, `STRUCTURAL` and `DESTRUCTIVE`. No record collapses
these into a single exclusive category.

## Registered operation families

| Family | Kinds |
| --- | --- |
| Structural | `CREATE_SCHEMA`, `CREATE_TABLE`, `ALTER_TABLE`, `DROP_TABLE`, `ADD_COLUMN`, `DROP_COLUMN`, `RENAME_COLUMN`, `RENAME_OBJECT`, `ALTER_COLUMN_TYPE`, `SET_DEFAULT`, `DROP_DEFAULT`, `SET_NOT_NULL`, `DROP_NOT_NULL` |
| Data manipulation | `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE` |
| Constraints | `ADD_CONSTRAINT`, `DROP_CONSTRAINT`, `VALIDATE_CONSTRAINT` |
| Index | `CREATE_INDEX`, `DROP_INDEX`, `REINDEX` |
| Security | `GRANT`, `REVOKE`, `CREATE_POLICY`, `ALTER_POLICY`, `DROP_POLICY`, `ENABLE_RLS`, `DISABLE_RLS`, `FORCE_RLS`, `NO_FORCE_RLS` |
| Transactions | `TRANSACTION_CONTROL` (BEGIN/COMMIT/ROLLBACK/SAVEPOINT/RELEASE/ROLLBACK TO) |
| Maintenance | `VACUUM`, `ANALYZE`, `REFRESH_MATERIALIZED_VIEW` |
| Fallback | `OTHER_DDL`, `UNRECOGNIZED` |

`CREATE INDEX CONCURRENTLY`, `DROP INDEX CONCURRENTLY`,
`REINDEX ... CONCURRENTLY` and `REFRESH MATERIALIZED VIEW CONCURRENTLY` are
recognized through their flags and carry the
`concurrent_requires_outside_transaction` unknown. `NOT VALID` constraints
carry `not_valid_deferred_validation`.

## Declared transaction context

`TransactionContext` records only what the text proves:

- `outside_declared_block` — the statement is a `BEGIN` (which is outside
  any block it opens).
- `inside_declared_block` — inside an explicit `BEGIN ... COMMIT/ROLLBACK`.
- `unknown` — no `BEGIN` was seen; nothing is assumed about a runner.
- `external_unmodelled` — reserved for an external context.

Absence of `BEGIN` does **not** prove the migration runs outside a
transaction; the executor's behavior is never presumed.

## PostgreSQL version context

`analyze(..., postgres_version=N)` accepts an integer server version. Version
notes (for example PG11 constant-default rewrite, PG12 `SET NOT NULL` scan
avoidance, PG12 `REINDEX CONCURRENTLY`) are applied only when the version is
known and at least the note's minimum. With an unknown version, those notes
are withheld rather than guessed. The parser's internal version is never
used as the server version.

## Integration with Core 01

When a Core 01 `SchemaState` is supplied, an `ALTER COLUMN TYPE` operation is
enriched with the previously declared type as
`previous_declared_type:<label>`. If the prior state is unknown, the reason
(`previous_state_object_unknown`, `previous_state_column_unknown`,
`previous_state_type_unknown`, `previous_state_schema_not_stated`) is added
to `unknowns` and no type is invented. `annotation_for_type_change` exposes
the structured distinction:

    Operation:  ALTER_COLUMN_TYPE
    Target:     public.orders.customer_id
    Previous declared type: from prior state, or unknown
    Structural change: identified
    Conversion compatibility: not_verified
    Table rewrite: not_verified
    Effective database state: not_verified

## Rules (no severity)

`operation_rules.evaluate(record)` returns `RuleSignal`s for: declared
object removal, `UPDATE`/`DELETE` without `WHERE`, `TRUNCATE`, type change,
rename, nullability/default change, constraint change and `NOT VALID`,
index change, security change, transaction incompatibility, conditional
operations and effects that depend on unknowns. Signals carry **no
severity**; severity belongs to the future Risk & Diagnostic Core and lock
modelling to the Lock & Execution Risk Core.

## Resource accounting

Reuses `MigrationLimits` and the atomic budget. Each statement reserves
declarations + work; each classified operation reserves `operations`, plus
`targets` when it names one; evidence is reserved before it is recorded.
Limits always stop cleanly, record `<resource>_limit`, and never report
`complete` when analysis was insufficient.

## What this core never does

- Never executes SQL, connects to a database, or modifies data.
- Never counts affected rows and never evaluates predicates.
- Never assigns severity or models locks.
- Never claims a statement would succeed or that a declared state is live.
