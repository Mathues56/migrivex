# Core 05 — Integrity Intelligence

Status: implemented (Engine 04, fifth core). Scope: *declared* constraint
and index history read from migration text. No SQL is executed, no database
is contacted, no rows are read and no physical index state is claimed.

## Purpose

Core 05 answers three questions about the declared history:

1. Which constraints (primary key, foreign key, unique, check, not-null,
   exclusion) and indexes (including `UNIQUE`, `CONCURRENTLY`, `INCLUDE`,
   partial and expression) were declared, with what properties?
2. Where a foreign key omits its referenced columns, can they be resolved
   *without guessing*? PostgreSQL resolves them only against a unique or
   primary key on the referenced table; this core attempts exactly that and
   nothing more.
3. What integrity facts should Core 06 (Lock & Execution Risk) know about
   constraint operations, so its lock, rewrite and scan analysis reflects
   the *actual* constraint rather than a coarse classifier flag?

It never asserts that a constraint holds, that existing rows satisfy it,
that an index is valid, or that an index is a usable foreign-key target —
those require reading data or the live catalog, which this engine never
does.

## Modules

| Module | Responsibility |
| --- | --- |
| `integrity_model.py` | immutable contracts: `ConstraintKind`, `ValidationState`, `IntegrityEvidence`, `ConstraintState`, `IndexState`, `IntegrityFinding`, `IntegrityLimits`, `IntegrityCoverage`, `IntegrityReport` |
| `constraint_registry.py` | append-only `ConstraintRegistry` / `IndexRegistry` with atomic reservations and generations |
| `integrity_catalog.py` | 26 deterministic `INT-*` rules (conditions, dimension, limitations, reference) |
| `integrity_engine.py` | ingestion of declared constraints/indexes from the same pglast AST Core 01 uses, then per-operation findings |

## Declared vs actual state

Every `ConstraintState.validation` records what the *migration declared*:

- `valid` — the statement did not say `NOT VALID` (PostgreSQL still checks
  existing rows at creation; that check is not observed here),
- `not_valid` — `NOT VALID` was declared; existing rows stay unchecked until
  `VALIDATE CONSTRAINT`,
- `validated_later` — a later `VALIDATE CONSTRAINT` was seen,
- `unknown` / `unsupported` — the state could not be folded.

The value never means "the database enforced this". `INT-VALIDATION-VALIDATED`
explicitly notes that the scan itself and its success are not observed.

## Constraints

Supported declarations: inline column constraints and table-level
constraints in `CREATE TABLE`; `ALTER TABLE ... ADD/DROP/VALIDATE
CONSTRAINT`. Recorded per constraint: kind, schema, table, declared name
(`None` when unnamed), columns, referenced schema/table/columns, validation,
deferrability, initially-deferred, match type, `ON DELETE` / `ON UPDATE`,
generation and evidence.

Identity and naming:

- A **named** constraint is identified by `(schema, table, name)`.
- An **unnamed** constraint keeps `name=None`. PostgreSQL generates the name,
  and this core never invents it. Two unnamed constraints are told apart by
  kind and columns, so they never collide and no fabricated name appears in
  a report. `INT-STATE-UNNAMED` records the fact.
- Dropping and re-creating a name yields a new `generation`;
  `INT-STATE-RECREATED` records it and history keeps both.

## Foreign-key intelligence

- The referenced table is taken from the parser, never assumed. An
  unqualified name stays unqualified; `public` is never implied.
- **Omitted referenced columns** are resolved only when the referenced table
  has a single declared primary key (`INT-FK-TARGET-RESOLVED`). No unique
  index or unique constraint is used as a fallback, because PostgreSQL only
  accepts a unique/primary key and deciding *which* of several unique
  objects applies would be a guess. When no unambiguous key exists, the
  result is `INT-FK-TARGET-AMBIGUOUS`; the columns are left empty.
- **Referenced table absent from the analyzed history** →
  `INT-FK-TARGET-UNKNOWN`. Absence in the history is not proof the table
  does not exist in a database.
- **Type compatibility** is checked only when both tables and all involved
  column types are present and resolve to the same canonical declared type
  through Core 04's `parse_type`. Same canonical type →
  `INT-FK-TYPE-COMPATIBLE`; anything unresolvable (missing type, user-defined
  type, differing canonical type) → `INT-FK-TYPE-UNKNOWN`. Type equality is
  never presented as proof that rows satisfy the constraint; casts are not
  modelled.
- Column-count mismatch (`INT-FK-COLUMN-COUNT-MISMATCH`) and `NOT VALID`
  (`INT-FK-NOT-VALID`) are reported separately.
- No orphan rows are ever asserted; referential state is not read.

## Index intelligence

`CREATE [UNIQUE] INDEX [CONCURRENTLY]`, `DROP INDEX` and constraint-backed
indexes are handled. A constraint-backed index (`isconstraint`) is *not*
duplicated as a standalone index; it is represented by its constraint.
Recorded: schema, table, declared name (or `None`), key columns, `INCLUDE`
columns, access method, uniqueness, partial (`WHERE`), expression, generation
and evidence.

Conservative rules:

- An anonymous index keeps `name=None` and is keyed by table and columns, so
  two unnamed indexes never collide.
- `INT-INDEX-UNIQUE` explicitly states that a unique index is **not**
  automatically a valid foreign-key target.
- Physical validity, build success and `CONCURRENTLY` invalidation are never
  inferred.

## Sequential state and generations

Each operation is interpreted against the declared state preceding it. The
registries are append-only: a drop marks `active=False` and stays in history;
a re-created name gets the next generation. `DROP TABLE` drops the table's
constraints and indexes by their own identity (including unnamed ones).

## Coverage and resources

`IntegrityCoverage` reports completeness and reasons (`parse_error`,
`*_limit`, `structural_state_unknown`, `integrity_state_incomplete`). Limits
(`IntegrityLimits`) bound constraints, indexes, columns, relations,
operations, comparisons, rules, transitions, evidence, findings and work.
Every reservation is atomic (`reserve_many` reserves all or nothing) and
happens **before** a registry mutation, so a failed reservation leaves the
previous state untouched and records `<resource>_limit`.

### Accounting ownership (Core 01 vs Core 05)

Core 01 (`MigrationLimits`) declares `max_constraints` and `max_indexes`,
but its transition model only folds schemas, tables and columns. It never
reserves `constraints` or `indexes`, and it deliberately marks those two
domains unknown whenever a statement could touch them (see
`MIGRATION_STATE_CORE.md`). That is correct: Core 01 does not own those
objects, so it cannot account for them.

The **real** accounting for constraints and indexes is Core 05's own
registries, bounded by `IntegrityLimits.max_constraints` /
`max_indexes` and charged through `reserve_many` before every mutation
(add, drop, rename, drop-table cascade). Core 05 reads Core 01 only to
resolve FK targets and column types; it does not reuse Core 01's
`constraints`/`indexes` budget, because those resources are never spent
there.

Decision: keep Core 01's frozen behaviour unchanged. Its `constraints`/
`indexes` limits remain declared for forward compatibility but are not
consumed; Core 05 is the single source of constraint/index accounting.
Duplicating the charge across both cores would double-count and could
truncate a stream for resources Core 01 never modelled.

## Rule catalog

| Rule | Meaning |
| --- | --- |
| `INT-PK-DECLARED` / `INT-PK-MISSING` | primary key present / absent in declared history |
| `INT-FK-DECLARED` | foreign key declared |
| `INT-FK-TARGET-UNKNOWN` | referenced table not stated or not in history |
| `INT-FK-TARGET-AMBIGUOUS` | referenced columns omitted, no unambiguous key |
| `INT-FK-TARGET-RESOLVED` | omitted referenced columns resolve to the target PK |
| `INT-FK-COLUMN-COUNT-MISMATCH` | referencing/referenced column counts differ |
| `INT-FK-TYPE-COMPATIBLE` / `INT-FK-TYPE-UNKNOWN` | same canonical type / not verified |
| `INT-FK-NOT-VALID` | foreign key declared `NOT VALID` |
| `INT-UNIQUE-DECLARED` / `INT-CHECK-DECLARED` / `INT-NULL-DECLARED` | constraint kind declared |
| `INT-CHECK-NOT-VALID` | check declared `NOT VALID` |
| `INT-VALIDATION-DECLARED` / `INT-VALIDATION-VALIDATED` | declared valid at creation / validated later |
| `INT-STATE-UNNAMED` / `INT-STATE-RECREATED` / `INT-STATE-INCOMPLETE` | naming, generation and history completeness |
| `INT-INDEX-UNIQUE` / `-PARTIAL` / `-EXPRESSION` / `-INCLUDE` / `-CONCURRENTLY` / `-DROPPED` | index characteristics |
| `INT-DEPENDENCY-DECLARED` | Core 03 found declared dependents |

## Integration with Core 06

`LockEngine.analyze(operations, postgres_version=..., integrity=report)`
accepts a Core 05 report. It joins the two cores on statement evidence
(same file/line/column) and:

- adds a `SHARE ROW EXCLUSIVE` requirement on the referenced table when Core
  05 proves a foreign key (covers cases like an inline `CREATE TABLE`
  foreign key whose target the coarse classifier might not flag),
- classifies scans by *actual* constraint kind — a foreign key scans both
  tables, `PRIMARY KEY`/`UNIQUE` builds an index, `CHECK` scans the table,
  and `NOT VALID` defers the scan,
- records agreement/disagreement (`fk_flag_disagreement`,
  `fk_state_disagreement`) as an explicit unknown instead of silently
  preferring one core.

The lock rules themselves are never weakened by Core 05; the report only
adds facts and explicit unknowns.

## Known limitations

- Validation state is what was declared, not what a database enforced.
- Type compatibility is declared-type equality through Core 04's parser;
  casts, implicit conversions and row values are not evaluated.
- Only a single declared primary key resolves omitted FK columns; unique
  constraints/indexes are not used as a fallback.
- Unsupported constraint/index forms (e.g. `EXCLUDE` details, partitioned
  index attachment) are recorded coarsely or mark coverage incomplete.
- Not a live catalog; not a physical index-state check.
