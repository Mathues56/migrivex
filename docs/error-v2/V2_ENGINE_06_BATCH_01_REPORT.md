# Migrivex V2 — Engine 06 | Error Intelligence V2 | Batch 01 Report

```
MIGRIVEX V2 | ENGINE 06 | BATCH 01

Previous Error Engine audit:
  Preserved unchanged: error_engine.py (V1) keeps its public contract:
  classify(sqlstate), diagnose(sqlstate, project, target, budget, migrations),
  the 20-code RULES table, the V1 selftest and the `migrivex diagnose` CLI
  command and `diagnose_error` MCP tool. V1 is REUSE (kept for backward
  compatibility); V2 is NEW and does not modify V1.

Existing capabilities:
  V1 recognizes 20 SQLSTATE codes and 3 class fallbacks, returns a category
  plus one investigation sentence, and optionally attaches the V2 context
  optimizer's result. It never verifies a root cause and never executes SQL.
  RULES is EXTENDED conceptually by V2's catalog but the V1 table is not
  touched.

Reused components:
  - PostgreSQL protocol field set and position semantics (authoritative docs).
  - Context Optimizer identity vocabulary (UNIT_KINDS) as the mental model
    for object kinds; no code imported from context_v3 at Batch 01.
  - The V1 "never verify root cause" guard: V2 carries it as
    root_cause_verified: false in every root-cause payload.

External references:
  - postgres/postgres errcodes.txt @ REL_17_STABLE (full catalog) and master
    (cross-check); PostgreSQL docs errcodes-appendix and
    protocol-error-fields.
  - psycopg docs (Error.sqlstate, Diagnostic field names).
  - jackc/pgx pgconn/errors.go (PgError struct fields).
  - sbdchd/squawk README (rule report shape).
  - ariga/atlas apply docs (failure context preservation).
  - flyway (conceptual only).

License review:
  PostgreSQL License (permissive); psycopg LGPL-3.0 (vocabulary only);
  pgx MIT (vocabulary only); squawk GPL-3.0 (shape only); atlas/flyway
  Apache-2.0 (concept only). No code copied; no incompatible license
  incorporated. No dependency installed or added.

Core 01: Error Parsing — IMPLEMENTED
Core 02: SQLSTATE Intelligence — IMPLEMENTED
Core 03: Root Cause Analysis — IMPLEMENTED

Core 04: Context Correlation — PENDING
Core 05: Resolution Intelligence — PENDING
Core 06: Evidence Validation — PENDING
Core 07: Diagnostic Assembly — PENDING
Core 08: Unified Integration — PENDING

Implementation status: Cores 01-03 complete, tested, benchmarked, validated.

Structured error parsing: mapping input, per-field provenance, invalid values
  marked INVALID, unknown keys reported (not dropped).
Text parsing: psql/psycopg style labels, multiline messages, DETAIL/HINT,
  localized prefixes; SQLSTATE only from a structured field or marker.
Identity preservation: quoted and qualified identifiers kept whole; no schema
  assumed; public not injected.
Position handling: validated as positive 1-based integers, characters not
  bytes; unresolved when the SQL is absent.
Sensitive data minimization: text is data, never executed; later cores must
  not reproduce values not needed to explain the condition; no universal
  secret detection claimed.

SQLSTATE catalog version: 17 (postgresql/errcodes.txt@REL_17_STABLE)
Registered SQLSTATE codes: 109
Registered SQLSTATE classes: 42
Specialized supported conditions: 26

Registered root cause rules: 30
Hypothesis classification: supported_by_static_evidence /
  consistent_with_reported_error / inferred / unknown /
  contradicted_by_available_evidence; no percentages.
Evidence tracking: every hypothesis lists evidence, contra_evidence,
  limitations and needs.
Contradiction handling: a supplied fact contradicts only the rule it directly
  evidences; a declaration does not inflate unrelated hypotheses.

Resource accounting: parse limits (bytes/characters/lines/fields), root-cause
  limits (rules/hypotheses/evidence); truncation reported, coverage marked
  incomplete.
Determinism: stable ids (rule#occurrence), sorted catalog, no clock in output,
  no randomness, no external calls. Verified by tests.
Backward compatibility: V1 contract, `diagnose_error` MCP, `migrivex diagnose`
  and all ten/eleven MCP tools unchanged.

Benchmark:
  scripts/benchmark_error_intelligence_v2.py — 12 scenarios, expectations
  declared up front, all met; ~1.4-2.1 ms per structured/text scenario,
  ~12.6 ms for a 5000-line input (bounded, reported truncated); traced peak
  ~21 KB typical, ~364 KB for the large input.

New tests: 60 (tests/test_error_v2.py)
Total tests: 1,918
Selftests: 103
MCP regression: 54/54 checks, 11 tools, unchanged
Total automated checks: 2,075 (1,918 + 103 + 54)
Ruff: clean (src tests scripts)
Bandit: 0 High, 0 Medium; 8 reviewed Low unchanged; no new finding in
  error_v2; scripts/check_bandit.py passes
Dependency integrity: pip check clean; no new production dependency
Wheel validation: migrivex-0.1.1-py3-none-any.whl; twine PASSED; 10 error_v2
  modules present; no cache/log/pyc/credential files
Source distribution: migrivex-0.1.1.tar.gz; twine PASSED
Isolated installation: fresh venv without tiktoken; Error V2 exercised
  offline (parse, classify, hypothesize; root_cause_verified false)

Known limitations: only Cores 01-03; inputs untrusted; SQLSTATE is a reported
  condition not a cause; hypotheses are possibilities; catalog is PostgreSQL
  17 (newer/extension codes reported honestly); no live-database verification;
  synthetic evaluation only.

Modified files:
  src/sql_toolkit/error_v2/__init__.py (new)
  src/sql_toolkit/error_v2/limits.py (new)
  src/sql_toolkit/error_v2/error_model.py (new)
  src/sql_toolkit/error_v2/error_parser.py (new)
  src/sql_toolkit/error_v2/sqlstate_model.py (new)
  src/sql_toolkit/error_v2/sqlstate_catalog.py (new)
  src/sql_toolkit/error_v2/sqlstate_classifier.py (new)
  src/sql_toolkit/error_v2/root_cause_model.py (new)
  src/sql_toolkit/error_v2/root_cause_catalog.py (new)
  src/sql_toolkit/error_v2/root_cause_engine.py (new)
  tests/test_error_v2.py (new)
  scripts/benchmark_error_intelligence_v2.py (new)
  docs/error-v2/ARCHITECTURE.md, REFERENCE_RESEARCH.md, VERSION_COMPARISON.md,
    ERROR_PARSING_CORE.md, SQLSTATE_INTELLIGENCE_CORE.md, SQLSTATE_CATALOG.md,
    ROOT_CAUSE_CORE.md, BENCHMARK_METHODOLOGY.md, LIMITATIONS.md, ROADMAP.md,
    V2_ENGINE_06_BATCH_01_REPORT.md (new)
  CHANGELOG.md (updated)

Remaining blockers: none for Batch 01.

Next batch:
Core 04 — Context Correlation
Core 05 — Resolution Intelligence
Core 06 — Evidence Validation

SQL executed: NO
Database modified: NO
Live database verified: NO
External AI APIs used: NO
New production dependencies: NO
Git commit: NO
Git push: NO
Release published: NO
```
