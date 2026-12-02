# Compatibility Core — Contract

Engine 04, Core 4. This document states what the compatibility engine
compares, which dimensions it reports, and what it never asserts.

## Objective

Compare the historical declared structural state with a candidate migration
and report compatibility **per dimension**. There is deliberately no single
global compatibility boolean, and no migration is declared safe here.

## Package layout

    src/sql_toolkit/preflight_v2/
        compatibility_model.py     immutable contracts
        type_compatibility.py      declared-type comparison
        compatibility_catalog.py   deterministic rule catalog
        compatibility_rules.py     rule application per operation
        compatibility_engine.py    orchestration + sequential state

## Dimensions (independent, never collapsed)

`STRUCTURAL`, `TYPE_CONVERSION`, `DATA`, `DEPENDENT_OBJECTS`,
`EXTERNAL_APPLICATIONS`, `POSTGRES_VERSION`.

A conversion PostgreSQL permits does not prove:
- that existing rows fit (`DATA`),
- that dependent objects keep working (`DEPENDENT_OBJECTS`),
- that external applications keep working (`EXTERNAL_APPLICATIONS`).

## Statuses

`COMPATIBLE_WITHIN_MODEL`, `POTENTIALLY_INCOMPATIBLE`,
`DECLARED_CONTRACT_CHANGED`, `EXPLICIT_CONVERSION_REQUIRED`, `UNKNOWN`,
`UNSUPPORTED`, `NOT_APPLICABLE`.

A `COMPATIBLE_WITHIN_MODEL` verdict always carries the conditions it rests
on (for example `existing_data_not_verified`) and its dimension.

## Supported type families

Integers (`smallint`/`integer`/`bigint` and `int2/4/8`), numerics
(`numeric`/`decimal`, `real`, `double precision`), text (`text`, `varchar`,
`character varying`, `character`, `char`), `uuid`, temporal (`date`,
`timestamp[tz]`, `time[tz]`), and `boolean`, `json`, `jsonb`, `bytea`.
Modifiers (length, precision, scale) and array dimensionality are parsed.

Aliases are resolved only from a documented table; an unknown name is never
folded into another type. A schema-qualified non-`pg_catalog` type (enum,
domain, composite) is `UNSUPPORTED` (`user_defined_type`).

A type **without** a modifier is treated as *unknown*, never as unlimited.

## Type conversions analysed

| Case | Result (within the model) |
| --- | --- |
| `smallint -> integer`, `integer -> bigint` | compatible; capacity preserved |
| `bigint -> integer` | potentially incompatible (capacity may reduce) |
| `varchar(50) -> varchar(255)` | compatible (modifier widened) |
| `varchar(255) -> varchar(50)`, `text -> varchar(50)` | potentially incompatible |
| `numeric(12,2) -> numeric(8,2)` | potentially incompatible |
| `numeric(12,2) -> numeric(14,4)` | compatible |
| `json -> jsonb` | compatible (implicitly convertible) |
| `integer -> uuid`, `timestamp -> timestamptz` | explicit conversion required |
| same type | `NOT_APPLICABLE` |
| unresolved / user type | `UNSUPPORTED` |
| missing modifier on either side | `UNKNOWN` |

A `USING` clause is recorded (`COMP-TYPE-USING`) and marks the conversion as
a declared change; the expression is **never evaluated** and success is not
assumed. Implicit / assignment / explicit cast classes are described only
where documented; the full PostgreSQL cast matrix is not reproduced.

## Structural findings

Column add (additive), column drop / rename (declared contract change), set
NOT NULL (data dimension, existing NULLs unverified), drop NOT NULL, set /
drop default (existing rows are not rewritten), drop table / rename object.
Operations whose prior state could not be resolved produce
`COMP-STATE-UNKNOWN` rather than an invented type, default or nullability.

## Dependencies (Core 03 reuse)

The impact report is consumed, never recomputed. A genuine column-level
dependency yields `COMP-DEPENDENCY-DIRECT`; a table-level edge yields
`COMP-DEPENDENCY-TABLE-LEVEL` with status `UNKNOWN` — a table-level edge is
never promoted to a proven column incompatibility. The historical graph does
not incorporate candidate operations; that limitation is propagated.

## Sequential state (Core 01 reuse)

Each operation is judged against the state *preceding it*. Minimal reversible
effects (declared type, nullability) are applied to a working copy so a
second `ALTER COLUMN TYPE` compares against the first's declared type, not
the initial snapshot. Later declarations never retroactively change earlier
findings. The historical snapshot is never mutated (models are frozen).

## PostgreSQL version

`analyze(..., postgres_version=N)` accepts a server version. When it is
unknown, `COMP-VERSION-UNKNOWN` is reported and version-gated behaviour is
not applied. The parser version is never used as the server version; no
extension or custom cast is assumed.

## Resource accounting

One `CompatibilityLimits` budget is shared across every operation
(operations, comparisons, rules, evidence, findings, work). Truncation stops
cleanly, records `<resource>_limit`, and never reports complete coverage.

## Evidence

Findings carry the candidate operation evidence (`origin: "candidate"`) and,
where available, the historical column evidence (`origin: "historical"`).
No SQL bodies or values are included.

## Result contract

`CompatibilityReport.to_payload()` always sets `sql_executed`,
`database_modified`, `live_database_verified`, `effective_schema_verified`
and `same_schema_verified` to `False`.

## References

Semantic authority: PostgreSQL documentation (Data Types, Type Conversion,
CREATE CAST, ALTER TABLE, Constraints). Studied design references only — no
code imported or executed:

| Project | Focus | License |
| --- | --- | --- |
| [stripe/pg-schema-diff](https://github.com/stripe/pg-schema-diff) | structural diff, type changes | MIT |
| [sbdchd/squawk](https://github.com/sbdchd/squawk) | classification, compatibility checks | Apache-2.0 |
| [flvmnt/pgfence](https://github.com/flvmnt/pgfence) | schema diffing | MIT |

## Known limitations

- Declared compatibility only; existing data, external applications and
  effective database state are never verified.
- User-defined types, domains and enums are `UNSUPPORTED` (not resolved).
- Cross-family conversions without a documented safe path are `UNKNOWN`.
- The full PostgreSQL cast matrix is intentionally not reproduced.
- No severity (Core 08), no locks, no integrity engine, no execution.
