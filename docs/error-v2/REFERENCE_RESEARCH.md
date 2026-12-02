# Reference Research (Engine 06)

Sources actually opened for this batch, with the reference version consulted.
No external project was executed and no dependency was installed.

## PostgreSQL — authoritative catalog

| Source | What was read | License | Used for |
| --- | --- | --- | --- |
| `postgres/postgres` `src/backend/utils/errcodes.txt` @ `REL_17_STABLE` | Full class list and condition names | PostgreSQL License | The entire SQLSTATE catalog (Core 02) |
| `master` `src/backend/utils/errcodes.txt` | Class list + conditions for classes 08, 22, 23, 25, 3F, 40, 42, 53, 54, 55, 57, 58, XX | PostgreSQL License | Cross-check of the 17 catalog |
| PostgreSQL docs, `errcodes-appendix` | Class and condition descriptions | PostgreSQL License | Category names |
| PostgreSQL docs, `protocol-error-fields` | Structured field set: severity, message, detail, hint, position, internal_position, schema/table/column/datatype/constraint | PostgreSQL License | The `ErrorField` enum and position semantics (1-based, characters not bytes) |

Reference version recorded in `sqlstate_catalog.CATALOG_VERSION`: **17**.

## Client libraries — diagnostic shape only

| Source | What was read | License | Reused |
| --- | --- | --- | --- |
| `psycopg/psycopg` docs, errors | `Error.sqlstate`, `Error.diag` and the `Diagnostic` field names | LGPL-3.0 | Field vocabulary only; not vendored |
| `jackc/pgx` `pgconn/errors.go` | `PgError` struct fields (Code, Message, Detail, Hint, Position, SchemaName, TableName, ColumnName, DataTypeName, ConstraintName) | MIT | Field vocabulary only; not vendored |

## Migration tools — diagnostic concepts

| Source | What was read | License | Reused |
| --- | --- | --- | --- |
| `sbdchd/squawk` README | Rule report structure: rule id, message, location, evidence span, `help:` recommendation, optional conditional advice | GPL-3.0 | Report/evidence/recommendation *shape* (impact on later cores); no code |
| `ariga/atlas` apply docs | Failure handling: per-file transaction, failing statement + error text + version metadata preserved | Apache-2.0 | The idea of preserving failing statement + version context; no code |
| `flyway/flyway` | Studied conceptually as a migration-failure identifier | Apache-2.0 | Conceptual only |

Honest notes:

- pgx's `PgError` is the closest structured model; this engine's `ErrorField`
  set mirrors the PostgreSQL protocol fields, not pgx's struct, so no code was
  copied.
- Squawk's rule shape informed how a *later* core (Resolution) should present
  a recommendation; Batch 01 implements no recommendations.
- PostgreSQL 17 was chosen because it is the current stable branch and its
  `errcodes.txt` is a superset used by newer clients; a code from a newer
  server that is absent here is reported as `KNOWN_CLASS` or `UNKNOWN`, never
  guessed.
