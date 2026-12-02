# Migration State Core — Contract

Engine 04, Core 1. This document states exactly what the core understands,
what it refuses, and what it never claims.

## Objective

Fold an ordered migration history into a *declared* structural state, then
optionally replay one candidate migration against a copy of that state. The
result distinguishes known, proposed, removed, recreated, changed,
unsupported and unknown structure, and marks coverage incomplete whenever
the history cannot be reconstructed whole.

It never confuses declared state with effective database state.

## Supported operations

| SQL | Registry operation | Notes |
| --- | --- | --- |
| `CREATE SCHEMA s` | `create_schema` | duplicate schema is a conflict |
| `CREATE TABLE s.t (...)` | `create_table` | columns, types, `NOT NULL`, `DEFAULT` |
| `DROP TABLE s.t` | `drop_table` | `RESTRICT` only; object kept in history, `active=False` |
| `ALTER TABLE s.t ADD COLUMN c ...` | `add_column` | one definition |
| `ALTER TABLE s.t DROP COLUMN c` | `drop_column` | |
| `ALTER TABLE s.t RENAME COLUMN a TO b` | `rename_column` | never modelled as drop + create |
| `ALTER TABLE s.t ALTER COLUMN c TYPE ...` | `alter_column_type` | modifiers and array bounds recorded |
| `ALTER TABLE s.t ALTER COLUMN c SET NOT NULL` | `set_not_null` | |
| `ALTER TABLE s.t ALTER COLUMN c DROP NOT NULL` | `drop_not_null` | |
| `ALTER TABLE s.t ALTER COLUMN c SET DEFAULT e` | `set_default` | expression rendered as text |
| `ALTER TABLE s.t ALTER COLUMN c DROP DEFAULT` | `drop_default` | |

`CREATE TABLE` accepts column types (qualified names, modifiers such as
`numeric(12,2)`, array bounds) and column-level `NOT NULL`/`DEFAULT`. A
column that carries a `PRIMARY KEY`, `UNIQUE`, `FOREIGN KEY`, `CHECK` or
`EXCLUSION` constraint is recorded with `constraint_coverage = PARTIAL`, and
the `constraints` domain is marked unknown. The declared constraint and
index semantics — target resolution, validation state, generations — are
implemented in Core 05 (`INTEGRITY_CORE.md`), which reuses this AST and the
reconstructed structure; Core 01 itself still does not fold them.

## Unsupported operations

The following are reported and never partially applied. When they can
change structural state, the affected domain is marked unknown:

- Unqualified names, or any name whose schema is not stated (`tables`).
- `CREATE TABLE IF NOT EXISTS` / `DROP TABLE IF EXISTS` (presence unknown).
- `DROP TABLE ... CASCADE` (cascade target set unknown).
- Multi-action `ALTER TABLE ... , ...` (atomic order not guessed).
- `ALTER TABLE` commands other than the supported subtypes.
- `CREATE INDEX`, triggers, enum/domain creation, `ALTER TYPE`
  (`constraints`/`indexes` unknown in Core 01; Core 05 records declared
  indexes).
- Transactions (`transactions` unknown).
- Temporary/unlogged tables, inheritance, partitioning, `OF type`.
- Explicit table `RENAME` (only column rename is modelled).
- Invalid SQL (parse failure): the rest of the file and every later
  migration cannot be ordered, so reconstruction stops and `tables` is
  unknown.

## Evidence

Every transition carries `StructuralEvidence(file, line, column, offset,
statement_type)`, resolved by the shared `SourceLocator`. Evidence is
preserved for the whole history, including dropped objects.

## Resource limits

`MigrationLimits` (all atomic, reserved before mutation):

    max_files, max_bytes, max_declarations, max_schemas, max_tables,
    max_columns, max_constraints, max_indexes, max_transitions,
    max_evidence, max_work

When a reservation fails, the operation is not applied, the previous state
is preserved, the reason (`<resource>_limit`) is recorded, and coverage is
incomplete.

## Isolation guarantees (verified by tests)

- `SchemaState` and every model are frozen.
- `propose` never mutates the historical snapshot; the candidate runs on a
  separate registry restored from that snapshot.
- `candidate_isolated` is reported true only after the identity invariant is
  checked.

## Result contract

`MigrationStateReport` always sets:

    sql_executed = False
    database_modified = False
    live_database_verified = False
    effective_schema_verified = False

`to_payload()` mirrors these and always reports
`scope = "historical_migrations"`.

## Explicit non-goals (this core)

Risk scoring, lock analysis, operational recommendations, MCP integration
and automatic fixes belong to later cores and are **not** implemented here.
