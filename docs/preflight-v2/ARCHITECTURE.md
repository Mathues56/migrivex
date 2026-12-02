# Preflight V2 — Engine 04 Architecture

Status: Engine 04, **Core 1 (Migration State), Core 2 (Operation
Intelligence), Core 3 (Impact Analysis), Core 4 (Compatibility), Core 5
(Integrity), Core 6 (Lock & Execution Risk), Core 7 (Security Impact) and
Core 8 (Risk & Diagnostic) implemented**.
Scope: static reconstruction of *declared* structural state and semantic
classification of SQL operations from migration text. No SQL is executed, no
database is contacted and no live or effective schema state is claimed.

## Package layout

    src/sql_toolkit/preflight_v2/
        __init__.py             public exports
        model.py                immutable contracts (identities, states, report)
        limits.py               bounded resource accounting
        schema_state.py         read-only inspection helpers
        transitions.py          immutable historical registry (source of truth)
        ast_adapter.py          conservative pglast -> state operations
        migration_state.py      orchestrator (reconstruct + propose)      [Core 1]
        operation_model.py      operation contracts                     [Core 2]
        operation_catalog.py    centralized operation definitions
        operation_classifier.py AST -> operation records
        operation_rules.py      initial semantic signals (no severity)
        operation_engine.py     operation orchestration (txn/version/state)
        impact_model.py         impact contracts                         [Core 3]
        impact_adapter.py       thin adapter over Dependency Graph V2
        impact_rules.py         operation -> investigation intent
        impact_engine.py        impact orchestration (shared budget)
        compatibility_model.py  compatibility contracts                   [Core 4]
        type_compatibility.py   declared-type comparison
        compatibility_catalog.py deterministic rule catalog
        compatibility_rules.py  rule application per operation
        compatibility_engine.py compatibility orchestration + sequential state
        integrity_model.py      integrity contracts                       [Core 5]
        constraint_registry.py  declared constraint/index registries
        integrity_catalog.py    deterministic INT-* rule catalog
        integrity_engine.py     constraint/index ingestion + findings
        lock_model.py           lock contracts                            [Core 6]
        lock_matrix.py          8x8 table-lock conflict matrix
        lock_catalog.py         deterministic LOCK/REWRITE/SCAN rules
        lock_rules.py           operation -> documented lock modes
        rewrite_analysis.py     rewrite and scan status
        execution_risk.py       declared timeout + txn incompatibility
        lock_engine.py          lock orchestration + Core 05 enrichment
        security_impact_model.py      security impact contracts         [Core 7]
        security_impact_adapter.py    bounded Motor 03 snapshots
        security_impact_catalog.py    deterministic SECIMPACT-* catalog
        security_impact_rules.py       operation -> security correlation
        security_impact_engine.py      orchestration + diagnostic compare
        risk_model.py           consolidated diagnostic contracts      [Core 8]
        risk_catalog.py         deterministic PREFLIGHT-* catalog
        risk_classifier.py      seven reports -> catalogued findings
        diagnostic_collector.py merge, correlate, assemble coverage
        diagnostic_contract.py  validate the serialized response
        diagnostic_serialization.py  bounded deterministic JSON
        preflight_engine.py     unified eight-core orchestrator
        cli.py                  preflight-v2 command
        mcp_adapter.py          inspect_preflight_v2 MCP tool

Each module earns its place; no empty modules or unused abstractions exist.
Core 1, Core 2 and Core 3 are independent: the operation engine classifies
statements even when Core 1 declines to fold them, and the impact engine
correlates those operations with the graph even when a target is not
structurally foldable.

## Data flow

    migration text (ordered)
        -> MigrationAstAdapter.ingest            (parse, bound, dispatch)
        -> _Registry.<operation>                 (atomic reservation, then
                                                  a new immutable state)
        -> SchemaState + StructuralTransition    (append-only history)
        -> MigrationStateOrchestrator            (fold history, replay
                                                  candidate on a copy)
        -> MigrationStateReport                  (historical + proposed +
                                                  coverage + resources)

## Immutability and isolation

`SchemaState`, `TableState`, `ColumnState`, `StructuralTransition` and every
other model are frozen dataclasses. Each registry operation builds a **new**
`SchemaState`; the previous object is never mutated. This gives two
guarantees the tests rely on:

1. A consumer holding a state object sees a consistent, unchanging value.
2. `MigrationStateOrchestrator.propose` folds the history once, then
   restores a *separate* registry from the historical snapshot and replays
   only the candidate there. `historical_state` is the same instance it was
   before the candidate ran; the report records `candidate_isolated` after
   checking that identity invariant.

## Identity and generations

`ObjectIdentity(kind, schema, name, generation, quoted)`:

- `schema is None` means "not stated". It is deliberately different from an
  explicit `public`; the adapter never assumes a default schema.
- `generation` starts at 1. A `DROP` then `CREATE` of the same name yields a
  new generation, so a recreated object is never confused with its
  predecessor.
- `quoted` is set when an identifier could only survive PostgreSQL's
  case-folding because it was quoted (any upper-case character). This keeps
  `"App"."Users"` distinct from `app.users` without inventing a tokenizer.

## Transition model

Every supported change appends a `StructuralTransition` carrying the object
identity, the operation, the before/after state, `StructuralEvidence`
(file, line, column, offset, statement type) and a historical position.
Dropped objects remain in history with `active=False`; the log is never
rewritten.

## Coverage

`CoverageState` reports whether reconstruction is complete and, when not,
explicit reasons (`parse_error`, `byte_limit`, `tables_limit`, …) plus a
per-domain state. Domains are `schemas`, `tables`, `columns`, `constraints`
and `indexes`. When an unsupported statement could have changed a domain,
that domain becomes `unknown` and completeness is false; the engine never
reports a whole state after losing information.

Absence of an object in the analyzed history is never treated as proof that
it does not exist in a real database.

## Resource accounting

`MigrationLimits` bounds files, bytes, declarations, schemas, tables,
columns, constraints, indexes, transitions, evidence and analysis work.
Reservations are atomic (`reserve_many` reserves all or nothing) and always
happen **before** a state mutation, so a failed reservation leaves the prior
state untouched and records `<resource>_limit`. These budgets are
conservative work estimates, not absolute CPU or memory isolation.

## External references

Studied as design references only. No code, framework, parser, telemetry or
dependency was imported or executed; the implementation is original.

| Project | Focus | License |
| --- | --- | --- |
| [stripe/pg-schema-diff](https://github.com/stripe/pg-schema-diff) | structural diff between two schema states (priority reference) | MIT |
| [sbdchd/squawk](https://github.com/sbdchd/squawk) | migration linting and safety heuristics | Apache-2.0 |
| [flvmnt/pgfence](https://github.com/flvmnt/pgfence) | schema-diff tooling | MIT |

Concepts borrowed conceptually (previous/next state, object identity,
structural diff, conservative coverage) — not their code or APIs.

## Known limitations

- Supported DDL is a small, verifiable subset (see `MIGRATION_STATE_CORE.md`).
- Constraints and indexes are represented in the Core 01 model but not
  folded there; their declared semantics live in Core 05, which reuses the
  same AST and the same Core 01 reconstructed structure for FK target and
  type resolution. Core 01 still marks the constraints/indexes domains
  unknown when it sees a form it does not fold, and Core 05 never invents
  state from that.
- Default expressions are rendered as stable text for change detection, not
  evaluated semantically.
- Not a live schema; not an effective-permission check.
- Filesystem and parser race behavior follows the existing engines; no
  absolute isolation is claimed.

## Core 2 — Operation Intelligence

See `OPERATION_INTELLIGENCE_CORE.md`. It classifies operations in
non-exclusive categories, records declared transaction context, applies
version-gated notes only with a known server version, and enriches type
changes from Core 1 state without inventing types. It emits semantic
signals without severity (severity belongs to a later core).

## Core 3 — Impact Analysis

See `IMPACT_ANALYSIS_CORE.md`. It correlates the targets of candidate
operations with the historical Dependency Graph V2 (public API only, no
algorithm change), reports direct and transitive dependents, paths and
table-vs-column precision, applies CASCADE/RESTRICT intent, and shares one
resource budget across all operations. Column-level precision is claimed
only when a genuine column edge exists; views and `SELECT *` stay at table
level. The historical graph is read-only.

Engine 04 status: Core 1, Core 2, Core 3 and Core 4 implemented.

## Core 4 — Compatibility

See `COMPATIBILITY_CORE.md`. It compares the historical declared state with
candidate operations and reports compatibility on independent dimensions
(`structural`, `type_conversion`, `data`, `dependent_objects`,
`external_applications`, `postgres_version`). Each operation is judged
against the state preceding it (a working copy, never the snapshot). Type
comparison is conservative: unresolved or unknown types are `UNSUPPORTED`/
`UNKNOWN`, never assumed equivalent. No severity, no safety claim.


## Core 6 — Lock & Execution Risk

See `LOCK_EXECUTION_RISK_CORE.md` and `LOCK_MATRIX.md`. It maps Core 02
operations to the documented table-level lock modes, evaluates them against
the 8x8 PostgreSQL conflict matrix (blocking reads/writes), and reports
rewrite, scan, transaction and timeout status with a shared budget. It never
observes a lock, never estimates duration, and never assigns severity. It
consumes an optional Core 05 report to enrich foreign-key locks
(`SHARE ROW EXCLUSIVE` on the referenced table), classify scans by actual
constraint kind, and record cross-core disagreement as an explicit unknown.

## Core 5 — Integrity

See `INTEGRITY_CORE.md`. It reads *declared* constraint and index history
from the same AST Core 01 uses, resolves foreign-key targets conservatively
(omitted referenced columns only via an unambiguous primary key; never
assumes `public`; never asserts orphan rows), classifies declared type
compatibility through Core 04's parser, and reports findings without
severity. Validation state is what the migration declared, never what a
database enforced.

Engine 04 status: Core 1–8 implemented.

## Core 7 — Security Impact

See `SECURITY_IMPACT_CORE.md`. It consumes Motor 03 (Security Intelligence
V2) rather than re-analyzing security: `SecurityValidationEngine` reviews
two isolated snapshots (the historical history and the history plus the
candidate), and Core 07 correlates each candidate operation with the
declared security change Motor 03 observed at that statement across RLS,
policy, authorization, function, view, Supabase, structural, integrity and
transaction dimensions. Both snapshots' diagnostics are compared into the
five documented categories (`NEW_POTENTIAL_RISK`,
`EXISTING_POTENTIAL_RISK`, `CHANGED_FINDING`, `NO_LONGER_OBSERVED`,
`INCONCLUSIVE_COMPARISON`). Motor 03 severity is preserved as metadata
only; Core 07 assigns no consolidated severity. Core 03 (`impact=`) and
Core 06 (`lock=`) reports are optional and only add declared correlation
facts; Core 05 (`integrity=`) is joined for constraint removals. Every
snapshot's Motor 03 work is charged into one shared budget.

## Core 8 — Risk & Diagnostic

See `RISK_DIAGNOSTIC_CORE.md`, `JSON_CONTRACT.md`, `CLI_AND_MCP.md` and
`LIMITATIONS.md`. It consolidates the reports of Cores 01–07 into catalogued
`PREFLIGHT-*` findings with an explicit per-domain coverage statement, a
versioned JSON contract and one shared analysis budget.

Design invariants:

- It writes no second parser, no second graph and no second security engine;
  it reads the reports the orchestrator already produced.
- Severity is independent of confidence, is never summed, and reaches
  CRITICAL only for `PREFLIGHT-DATA-001` with direct evidence about an
  object the reconstructed historical state declares.
- Every finding carries evidence. Upstream object-level findings are
  anchored on Core 02's own record for that statement; evidence from a
  different statement is never reused.
- Deduplication keeps observations of the same structural fact together and
  never merges different objects, statements or consequences.
- Coverage treats `NOT_RUN` as not clean and a truncated domain as not
  complete; an observed classification is never an upper bound when any
  domain is incomplete.

### Shared budget

Each earlier core builds its own private budget inside `analyze()`, so
Engine 04 does not rewrite them. `MigrationPreflightEngine` instead owns one
**admission ledger**: it clamps each core's limits to what remains, admits
each core in order, charges every core's reported usage afterwards, and
stops when a resource is exhausted. Repeated work is charged explicitly —
Integrity's second structural reconstruction and Security Impact's two
Motor 03 snapshot reconstructions plus its own operation parse — so the same
cost is never presented as a fresh budget.

### Graph

One historical graph is built from the history text only, before the
candidate is analyzed; the candidate never enters it. When the graph cannot
be built the dependency domain is reported as `UNKNOWN` and that limitation
propagates into the result rather than being silently dropped.

### CLI and MCP

`migrivex preflight-v2 --project . --candidate migration.sql` preserves the
V1 `preflight` command. The MCP server gains exactly one tool,
`inspect_preflight_v2`, bound to the authorized project, with no path
parameter and with symlink, traversal and out-of-directory candidates
rejected. Ten tools total.
