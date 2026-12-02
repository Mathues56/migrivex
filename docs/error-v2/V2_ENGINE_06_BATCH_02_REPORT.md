# Engine 06 - Error Intelligence V2 - Batch 02 Report

Status: Cores 04, 05 and 06 complete. Cores 07-08 pending.

## 1. Scope delivered

| Core | Delivered |
|---|---|
| 04 Context Correlation | `correlation_model`, `correlation_policy`, `correlation_adapter`, `correlation_engine` |
| 05 Resolution Intelligence | `resolution_model`, `resolution_catalog`, `resolution_engine` |
| 06 Evidence Validation | `evidence_model`, `evidence_validator`, `evidence_engine` |

The six cores are integrated internally by `EvidenceEngine().run(...)`. No CLI
and no MCP tool were added: public integration belongs to Core 08.

## 2. Directed Batch 01 audit

### A. SQLSTATE catalog completeness

**Before:** 109 conditions. **After:** 261 named conditions across 42 classes,
transcribed from the same source (`postgresql/errcodes.txt@REL_17_STABLE`,
PostgreSQL 17). Provenance, determinism and compatibility preserved:
`CATALOG_VERSION` stays `"17"`, the table shape and `build_catalog()` contract
are unchanged. Specialized rules were **not** inflated: `SPECIALIZED_SUPPORT`
stays at 26 codes; the other 235 resolve as known conditions without a
dedicated rule. Verified: `2202E` -> `array_subscript_error`, `P0001` ->
`raise_exception`, `HV001` -> `fdw_out_of_memory`.

### B. Contradiction interpretation

`_fact_for` and the module docstring were rewritten to state that a
contradiction is scoped to the declared history the caller supplied. A
declaration contradicts "not declared here"; it does **not** refute the
reported SQLSTATE and does **not** prove live existence. The limitation
`fact_matched_by_bare_name` is added when a bare-name fallback is used.

### C. Sensitive-data minimization

A duplicate-key `DETAIL: Key (email)=(a@b.c) already exists.` no longer retains
the value: `minimize_detail()` redacts it as `Key (email)=(<redacted>)`, on by
default, opt-out via `ErrorParseLimits(minimize_detail_values=False)`. This is
minimization, not universal sanitization; the limitation is documented.

### D. Identity resolution

`_fact_for` no longer resolves an identity by name similarity. It matches the
fully-qualified identity exactly; a bare last segment is accepted only when it
is unique and is then labelled. A `public.orders` target cannot resolve a
`billing.orders` fact.

## 3. Core 04 - Context Correlation

- Correlates a SQLSTATE and one or more targets against optional reports:
  AST V2, Dependency Graph V2, Security V2, Preflight V2, Context V3.
- One match per (dimension, target); status `exact_match`, `ambiguous`,
  `unresolved`, `contradicted`, `unsupported`, `not_run`.
- Selective policy: `42P01` -> ast/graph/context; `42501` ->
  security/ast/context; `40001`/`40P01`/`57014` -> nothing.
- A wanted-but-missing source is a gap (`source_unavailable`), never a clean
  zero. Deliberate skips are listed separately.

## 4. Core 05 - Resolution Intelligence

- 25 conditional rules across 8 families (structural, dependency, integrity,
  authorization, type, transaction, lock, resource).
- Statuses: `verify_declaration`, `verify_runtime_state`,
  `verify_configuration`, `verify_dependency`, `verify_input`,
  `conditional_recommendation`, `insufficient_evidence`, `unsupported`.
- Deterministic ordering: destructive last, actionable first, then priority,
  then id. Destructive rule (`2BP01`) always ranked last and always needs
  review.
- Least privilege preserved verbatim: no rule disables RLS, grants ALL, sets
  BYPASSRLS or uses SUPERUSER.
- No executable SQL; no statement ends in `;`. Payload flags
  `recommendations_executed: false`, `automatic_fix: false`.

## 5. Core 06 - Evidence Validation

- Validates six dimensions separately: error parsing, SQLSTATE
  classification, structural identity, root causes, context correlation,
  resolution.
- States: `complete_within_model`, `partial`, `unknown`, `unsupported`,
  `not_run`, `not_applicable`. A complete dimension cannot carry findings.
- Findings: broken references, incompatible identities, contradictory
  evidence, coverage overclaim, unresolved identity, missing stage,
  historical/candidate mix, unsupported claim, limit reached.
- A missing stage is `not_run` (a fact about the run), not a defect. Evidence
  reuse: the validator reads existing reports; it does not re-run a core.

## 6. Tests

- `tests/test_error_v2.py`: 66 tests (Batch 01 + audit regressions).
- `tests/test_error_v2_batch02.py`: 39 tests.
- Total Error V2: **105 tests, all passing.**
- Full suite: see validation section.

## 7. Benchmark

`scripts/benchmark_error_correlation_v2.py`, 16 scenarios, all expectations
met. Latency medians in the 1-6 ms range; peak memory ~45 KB. Expectations are
properties of the pipeline, not an accuracy claim.

## 8. Documentation

New: `CONTEXT_CORRELATION_CORE.md`, `CORRELATION_POLICIES.md`,
`RESOLUTION_INTELLIGENCE_CORE.md`, `RESOLUTION_CATALOG.md`,
`EVIDENCE_VALIDATION_CORE.md`, `EVIDENCE_CONTRACT.md`.
Updated: `ARCHITECTURE.md`, `ROADMAP.md`, `LIMITATIONS.md`,
`BENCHMARK_METHODOLOGY.md`, `SQLSTATE_CATALOG.md`.

## 9. Validation

See the session validation run (nine-command suite). No version bump, no
commit, no push, no publish.

## 10. Pending

Cores 07 (Diagnostic Assembly) and 08 (Unified Integration: orchestrator, JSON
contract, CLI, MCP) were explicitly not started.

Next batch: Core 07 - Diagnostic Assembly, Core 08 - Unified Integration.
