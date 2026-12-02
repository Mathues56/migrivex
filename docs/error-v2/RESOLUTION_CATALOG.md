# Resolution Catalog

Every rule is data in `error_v2.resolution_catalog.RULES`. Rules are
conditional, never executable.

## Rule families

| Prefix | Category | Conditions |
|---|---|---|
| `RES-STRUCTURAL-` | structural | `42P01`, `42703`, `42601`, `42P07` |
| `RES-DEPENDENCY-` | dependency | `42883`, `3F000`, `2BP01` |
| `RES-INTEGRITY-` | integrity | `23502`, `23503`, `23505`, `23514`, `23P01` |
| `RES-AUTHORIZATION-` | authorization | `42501` |
| `RES-TYPE-` | type | `42804`, `42846`, `22P02`, `22001`, `22003` |
| `RES-TRANSACTION-` | transaction | `40001`, `40P01`, `25P02` |
| `RES-LOCK-` | lock | `55P03` |
| `RES-RESOURCE-` | resource | `57014` |

## Rules

| Rule | SQLSTATE | Status |
|---|---|---|
| `RES-STRUCTURAL-VERIFY-IDENTITY` | 42P01 | verify_declaration |
| `RES-STRUCTURAL-VERIFY-ORDER` | 42P01 | verify_runtime_state |
| `RES-STRUCTURAL-COLUMN-VERIFY` | 42703 | verify_declaration |
| `RES-DEPENDENCY-FUNCTION-VERIFY` | 42883 | verify_dependency |
| `RES-DEPENDENCY-SCHEMA-VERIFY` | 3F000 | verify_configuration |
| `RES-INTEGRITY-NOT-NULL-VERIFY` | 23502 | verify_input |
| `RES-INTEGRITY-FOREIGN-KEY-VERIFY` | 23503 | verify_input |
| `RES-INTEGRITY-UNIQUE-VERIFY` | 23505 | verify_input |
| `RES-INTEGRITY-CHECK-VERIFY` | 23514 | verify_input |
| `RES-INTEGRITY-EXCLUSION-VERIFY` | 23P01 | verify_input |
| `RES-DEPENDENCY-OBJECTS-VERIFY` | 2BP01 | verify_dependency (destructive) |
| `RES-AUTHORIZATION-VERIFY-ROLE` | 42501 | verify_runtime_state |
| `RES-AUTHORIZATION-LEAST-PRIVILEGE` | 42501 | conditional_recommendation |
| `RES-TYPE-VERIFY-DECLARED` | 42804 | verify_declaration |
| `RES-TYPE-CANNOT-COERCE` | 42846 | verify_declaration |
| `RES-TYPE-VERIFY-INPUT` | 22P02 | verify_input |
| `RES-TYPE-TRUNCATION` | 22001 | verify_declaration |
| `RES-TYPE-NUMERIC-RANGE` | 22003 | verify_declaration |
| `RES-STRUCTURAL-SYNTAX-VERIFY` | 42601 | verify_declaration |
| `RES-STRUCTURAL-DUPLICATE-VERIFY` | 42P07 | verify_declaration |
| `RES-TRANSACTION-SERIALIZATION` | 40001 | verify_configuration |
| `RES-TRANSACTION-DEADLOCK` | 40P01 | verify_runtime_state |
| `RES-TRANSACTION-FAILED-VERIFY` | 25P02 | verify_runtime_state |
| `RES-LOCK-VERIFY` | 55P03 | verify_runtime_state |
| `RES-RESOURCE-CANCEL-VERIFY` | 57014 | verify_configuration |

25 rules across 8 families.

## Least-privilege rules

`RES-AUTHORIZATION-LEAST-PRIVILEGE` states explicitly: do not disable RLS,
grant ALL, set BYPASSRLS or use SUPERUSER to work around the error. The
`RES-AUTHORIZATION-VERIFY-ROLE` rule records that the denial mechanism (missing
grant vs RLS) is not determined statically.

## Timeout honesty

`RES-RESOURCE-CANCEL-VERIFY` (57014) states that the SQLSTATE alone does not
establish a `statement_timeout`; the cancellation source (timeout, user cancel,
admin) must be determined.

## Adding a rule

A new rule must declare: a code that exists in the verified catalog, a status,
evidence, at least one prerequisite for a `verify_*` status, risks for a
destructive rule, and the limitations it does not cover. A rule must never
suggest an executable fix or a privilege bypass.
