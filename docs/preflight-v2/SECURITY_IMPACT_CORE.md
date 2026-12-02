# Security Impact Core — Contract

Engine 04, Core 7. This document states what the core reports about the
security impact of a candidate migration, what it consumes from Motor 03,
and what it never claims.

## Objective

Answer, statically and conservatively: *what did this candidate migration do
to the declared security posture, and how does that compare with the
declared historical posture?*

The core **consumes** Engine 03 (Security Intelligence V2). It never builds a
second security engine, never re-analyzes a policy predicate, never
re-implements an authorization check and never assigns a consolidated
severity.

## Package layout

    src/sql_toolkit/preflight_v2/
        security_impact_model.py    immutable contracts
        security_impact_adapter.py  bounded Motor 03 snapshots
        security_impact_catalog.py  SECIMPACT-* rule catalog
        security_impact_rules.py    per-operation correlations
        security_impact_engine.py   orchestration, comparison, shared budget

## Two isolated snapshots

`SecurityImpactEngine.analyze(migrations, candidate, ...)` asks Motor 03's
`SecurityValidationEngine` to review two independent snapshots:

| Snapshot | Input | Purpose |
| --- | --- | --- |
| historical | the ordered migration history | declared pre-candidate posture |
| proposed | the same history **plus** the candidate | declared post-candidate posture |

Each review owns its own state registry, so:

- the historical snapshot is never mutated by the candidate;
- object generations are never mixed between the two;
- no future information reaches a prior conclusion.

Motor 03 exposes no reusable snapshot object, so the historical posture is
rebuilt by an isolated, bounded review. The reconstruction cost is charged
into the Core 07 budget and recorded per snapshot
(`analysis_work_reserved`), and the benchmark separates reconstruction cost
from comparison cost. Motor 03's architecture is unchanged.

`SecurityImpactAdapter` wraps the review and maps Motor 03's
`ValidationCoverage` into the Core 07 budget: files, snapshots, work,
findings and evidence are reserved after each review. Work Motor 03 reports
is **charged**, never silently restarted.

## Security impact model

`SecurityImpactDirection` is one of `POTENTIAL_WEAKENING`,
`POTENTIAL_STRENGTHENING`, `SECURITY_CONTRACT_CHANGED`, `REVIEW_REQUIRED`,
`UNKNOWN`. `UNKNOWN` is never a stand-in for "safe".

`SecurityImpactFinding` carries the rule id, dimension, direction,
knowledge, subject, statement index, message, the Motor 03 rule id and its
original severity **as metadata only**, conditions, limitations, evidence
and declared dependencies. There is deliberately no consolidated severity
field, and the tests assert that it is absent.

`SecurityImpactReport.to_payload()` always emits `sql_executed`,
`database_modified`, `live_database_verified`,
`effective_permissions_verified` and `tenant_isolation_verified` as `False`.

## Diagnostic comparison

Motor 03 diagnostics from both snapshots are grouped by
`(source, rule, identity, generation, change direction)` and compared into
exactly five categories:

| Category | Meaning |
| --- | --- |
| `NEW_POTENTIAL_RISK` | declared only in the proposed snapshot |
| `EXISTING_POTENTIAL_RISK` | declared identically in both snapshots |
| `CHANGED_FINDING` | same rule and object, different declaration |
| `NO_LONGER_OBSERVED` | present historically, absent from a comparable proposed snapshot |
| `INCONCLUSIVE_COMPARISON` | a snapshot is incomplete for the compared source |

`NO_LONGER_OBSERVED` means exactly that: the symptom is not observed. It is
not proof that the condition was fixed, and the message says so.

A source is comparable only when the snapshot reports no reason prefixed
with that source's name (`<source>:source_missing`, `<source>:incomplete`,
...). Incompleteness elsewhere — for example Supabase runtime configuration
that is unknown by design — does not make an unrelated source incomparable,
and a missing source never yields `NO_LONGER_OBSERVED`.

Motor 03's severity is preserved on every comparison as `motor03_severity`;
Core 07 never ranks it.

## Rule catalog

Stable `SECIMPACT-<FAMILY>-NNN` identifiers. `001`–`099` are the five
comparison categories per family; `101` upwards are correlations for a
specific declared change. Families: `RLS`, `POLICY`, `AUTH`, `FUNCTION`,
`VIEW`, `SUPABASE`, `STRUCTURAL`, `INTEGRITY`, `TRANSACTION`, `COVERAGE`.

No Motor 03 rule is duplicated under a new name. Every correlation rule
names the Motor 03 rule or family it relates to, and every emitted finding
is registered in the catalog (a test enforces both).

| Area | Rules |
| --- | --- |
| RLS | `SECIMPACT-RLS-101..104` enable / disable / force / no-force |
| Policy | `SECIMPACT-POLICY-101..104` create / alter / drop restrictive / drop permissive |
| Authorization | `SECIMPACT-AUTH-101..105` PUBLIC grant, named grant, revoke, membership, attribute elevation |
| Function | `SECIMPACT-FUNCTION-101..104` SECURITY DEFINER, missing search_path, drop, explicit search_path review |
| View | `SECIMPACT-VIEW-101..102` security option change, drop |
| Supabase | `SECIMPACT-SUPABASE-101..102` exposed schema, exposure unknown |
| Structural | `SECIMPACT-STRUCTURAL-001..006` dropped table, dropped column, type change, rename, dropped object, Core 03 dependents |
| Integrity | `SECIMPACT-INTEGRITY-001..004` FK removal, unique removal, NOT NULL removal, Core 05 facts |
| Transaction | `SECIMPACT-TRANSACTION-001..003` inside block, Core 06 locks, unknown context |
| Coverage | `SECIMPACT-COVERAGE-001` incomplete historical snapshot, `SECIMPACT-COVERAGE-003` candidate ingestion gap |

## RLS impact

`ENABLE` / `DISABLE` / `FORCE` / `NO FORCE ROW LEVEL SECURITY` are mapped
from Core 02 operations and joined with the Motor 03 change diagnostic at the
same statement. Declared presence is not effective protection and `ENABLE
RLS` is never reported as tenant isolation: every RLS finding carries
`policy_effectiveness_not_verified` and `tenant_isolation_not_verified`.

Policy lifecycle (`CREATE` / `ALTER` / `DROP`), command changes,
`USING` / `WITH CHECK` changes and permissive/restrictive mode come from
Motor 03's policy registry via its change diagnostics. Core 07 does not add
an expression evaluator.

## Authorization impact

`GRANT` / `REVOKE`, `PUBLIC` versus named roles, memberships and role
attribute elevation (`BYPASSRLS`, `SUPERUSER`, `LOGIN`) are correlated with
Motor 03's change diagnostics. A grant whose role Motor 03 could not resolve
is reported as `INCONCLUSIVE` with `motor03_change_absent`, never assumed.
Revocations are recorded without asserting that every access path was
removed, and role membership is never presented as effective permission.

## Function and view security

`SECURITY DEFINER` / `INVOKER`, explicit `search_path`, ownership and view
options come from Motor 03's object registry through its object and change
diagnostics. A function body is never executed or reproduced: only the
declared options and the evidence location are recorded. `SECURITY DEFINER`
is not automatically vulnerable and an explicit `search_path` is not
automatically safe — both are reported for review with
`SECIMPACT-FUNCTION-101` / `-104`.

## Supabase impact

Correlated only when a `SupabaseContext` is explicitly supplied:

- exposed schema → `SECIMPACT-SUPABASE-101`, `INFERRED`;
- exposure declared but unknown → `SECIMPACT-SUPABASE-101`,
  `INCONCLUSIVE`, condition `exposure_unknown`.

Without a context, no Supabase claim is made. Effective exposure is never
asserted.

## Structural, integrity and operational correlation

- Core 03 (`impact=...`): declared dependents of an operation's target yield
  `SECIMPACT-STRUCTURAL-006`; breakage is not asserted.
- Core 01/02: dropped tables, dropped or retyped columns and renames on
  relations with declared security state yield `SECIMPACT-STRUCTURAL-001..004`.
  Because Motor 03 policies carry no column names, a column-level claim is
  made only when the evidence supports it; otherwise the finding is
  table-level and marked `column_level_evidence_insufficient`. A policy is
  never inferred to be broken.
- Core 05 (`integrity=...`): removal of a foreign key, unique/primary key or
  `NOT NULL` yields `SECIMPACT-INTEGRITY-001..003`. A foreign key is not an
  authorization boundary and uniqueness is not tenant isolation; both are
  recorded as limitations.
- Core 06 (`lock=...`): declared lock requirements for a security change
  yield `SECIMPACT-TRANSACTION-002`, "a lock is not an incident", with
  `lock_not_observed` and `duration_not_estimated`.
- Transaction context inside a declared block yields
  `SECIMPACT-TRANSACTION-001`; an unknown context yields
  `SECIMPACT-TRANSACTION-003`. No exposure window is asserted, because
  transaction execution is not observed.

## Resource accounting

One `SecurityImpactLimits` budget spans both snapshots, operation
classification, correlation and comparison. Resources: files, bytes,
operations, relations, objects, policies, comparisons, rules, evidence,
findings, snapshots and work. Reservations are atomic
(`reserve_many`); on exhaustion the core records `<resource>_limit`,
preserves every valid result already produced and never reports complete
coverage.

## Evidence

Each diagnostic carries the candidate statement evidence and, when it came
from one, the Motor 03 evidence with `motor03_rule`, `motor03_source` and
the object generation. Origins are `candidate` for the candidate migration's
own statements and `historical` otherwise. No SQL bodies, credentials or
sensitive values are stored; a test asserts the payload contains no SQL
text.

## Benchmark

`scripts/benchmark_security_impact_v2.py` — static analysis only (never
migration execution time), Windows 10 / Python 3.13:

| Scenario | total ms | snapshot ms | compare ms | ops | comparisons | findings | truncated |
| --- | --- | --- | --- | --- | --- | --- | --- |
| many_rls_tables_40 | 360.1 | 317.8 | 42.3 | 40 | 240 | 80 | no |
| many_policies_160 | 832.5 | 573.4 | 259.1 | 80 | 280 | 160 | no |
| many_privilege_changes_60 | 505.9 | 291.5 | 214.5 | 60 | 180 | 60 | no |
| structural_security_changes_30 | 822.1 | 540.1 | 282.0 | 30 | 150 | 30 | no |
| multiple_candidate_operations | 674.3 | 488.5 | 185.8 | 40 | 164 | 79 | no |
| budget_pressure | 972.7 | 687.7 | 285.1 | 60 | 0 | 0 | yes (`comparisons_limit`, `findings_limit`, `historical:analysis_work_limit`) |

Every scenario is deterministic. `tracemalloc` peak ≈ 2.54 MB
(Python-tracked only).

`snapshot ms` is the cost of the two isolated Motor 03 reviews; `compare ms`
is the remainder, which also contains Core 02 classification. The two are
reported separately and never conflated.

No superiority claim is made: there is no comparable benchmark for this
engine against a third-party implementation.

## Known limitations

- Declared text only. No SQL is executed, no database is contacted and no
  effective permission, tenant isolation, policy effectiveness or live state
  is verified.
- Motor 03 has no reusable snapshot contract, so the historical posture is
  rebuilt per analysis; the cost is charged and reported.
- Motor 03 stops at the first non-`APPLIED` statement, so a candidate using
  an unsupported statement makes the proposed snapshot incomplete. Core 07
  then reports `INCONCLUSIVE_COMPARISON` rather than assuming an absence.
- Core 02 does not resolve the identity of a dropped function; a function
  drop next to declared security functions is reported as an inconclusive
  structural change.
- Column-level structural correlation is only possible with evidence Motor
  03 records, which currently stops at table level.
- Not a severity engine (Core 08) and not a live database verifier.

## References

| Source | Use | License |
| --- | --- | --- |
| PostgreSQL docs: Row Security Policies, CREATE POLICY, GRANT/REVOKE, CREATE FUNCTION (SECURITY DEFINER, search_path), CREATE VIEW (security_invoker), Constraints | semantic authority | PostgreSQL License |
| Supabase docs: API exposure, row level security | semantic authority for declared exposure only | Apache-2.0 |
| [flvmnt/pgfence](https://github.com/flvmnt/pgfence) | design reference | MIT |
| [sbdchd/squawk](https://github.com/sbdchd/squawk) | design reference | Apache-2.0 |

No external code was imported or executed.
