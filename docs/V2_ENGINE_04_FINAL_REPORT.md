# Migrivex V2 — Engine 04 Final Report

MIGRIVEX V2 | ENGINE 04 | FINAL REPORT

- Core 01 — Migration State: implemented (historical declared state, isolated candidate, generations preserved)
- Core 02 — Operation Intelligence: implemented (44 operation kinds, transaction context, version gating)
- Core 03 — Impact Analysis: implemented (reuses Dependency Graph V2, direct/transitive paths)
- Core 04 — Compatibility: implemented (six dimensions, conservative type comparison)
- Core 05 — Integrity: implemented (declared constraints, FK target resolution, no data validation)
- Core 06 — Lock & Execution Risk: implemented (documented lock modes, 8x8 matrix, rewrite/scan)
- Core 07 — Security Impact: implemented (Motor 03 snapshots, five comparison categories)
- Core 08 — Risk & Diagnostic: implemented (consolidation, coverage contract, JSON contract, shared budget)
- Orchestrator: implemented — `MigrationPreflightEngine.analyze(history, candidate, *, context=None, limits=None)` runs the eight cores in order over one historical snapshot and one isolated candidate, with one historical graph and one shared admission ledger
- Registered rules: 37 `PREFLIGHT-*` rules in 10 families (EXACT count verified: 37)
- Coverage contract: 10 domains (`ast`, `structural_state`, `operations`, `dependencies`, `compatibility`, `integrity`, `locks`, `security`, `diagnostics`, `serialization`); six states; `NOT_RUN` is never clean
- JSON validation: `diagnostic_contract.validate_response` — envelope, enums, identifiers, evidence shape, counts, coverage consistency, status/coverage agreement, mandatory false flags, unfounded-CRITICAL rejection
- Resource accounting: one admission ledger shared by all eight cores; each core's limits clamped to remaining; usage charged post-hoc; repeated work (Integrity reconstruction, two Motor 03 snapshots, third operation parse) charged explicitly
- CLI: `migrivex preflight-v2 --project . --candidate migration.sql`; V1 `migrivex preflight` preserved; exit codes documented (0/1/2/3)
- MCP: exactly one new tool `inspect_preflight_v2`; the 9 existing tools preserved; 10 tools total (verified)
- Benchmark: `scripts/benchmark_preflight_v2.py` — 10 scenarios, all deterministic
- New tests: 128 (4 files: diagnostics, orchestration, limits, CLI/MCP)
- Total tests: 1,378 `unittest` tests passed
- Selftest modules: 9 (103 individual selftest cases)
- Individual selftests: 103/103 passed
- MCP regression: 47/47 checks passed over stdio, 10 tools registered
- Ruff: clean (`src`, `tests`, `scripts`)
- Bandit: 0 High, 0 Medium; only reviewed Low findings remain (`scripts/check_bandit.py` passes)
- Dependency integrity: `pip check` — no broken requirements
- Wheel: `migrivex-0.1.1-py3-none-any.whl` built; 46 `preflight_v2` modules present; no caches/pyc
- Sdist: `migrivex-0.1.1.tar.gz` built; includes `docs/preflight-v2` (15 files)
- Isolated installation: wheel installed into an independent venv; CLI and MCP verified from the installed package
- Known limitations: declared text only; no live database contact; incomplete coverage means the observed classification is not an upper bound; lock/rewrite/scan static only
- Modified files: listed below
- Remaining P0/P1: none proven
- Deferred P2: see below
- Motor 04 completion decision: COMPLETE

## Verification (commands run, exit codes verified)

| Command | Result |
| --- | --- |
| `python -m compileall -q src tests scripts` | 0 |
| `python -m ruff check src tests scripts` | 0 |
| `python -m unittest discover -s tests` | 0 (1,378 tests) |
| `python -m sql_toolkit selftest` | 0 (9 modules, 103/103) |
| `python scripts/test_mcp.py` | 0 (10 tools, 47/47) |
| `python -m bandit -r src/sql_toolkit -ll` | 0 High / 0 Medium |
| `python scripts/check_bandit.py` | 0 |
| `python -m pip check` | 0 |
| `git diff --check` | 0 |
| `python -m twine check dist/*` | 0 (wheel + sdist PASSED) |

## Measured benchmark (this machine)

| Scenario | Total | History files | Findings | Response bytes | Truncations | Deterministic |
| --- | --- | --- | --- | --- | --- | --- |
| small_project | 64 ms | 2 | 21 | 30,107 | 0 | yes |
| medium_project | 541 ms | 39 | 20 | 28,930 | 2 | yes |
| many_migrations | 2,538 ms | 200 | 9 | 14,715 | 0 | yes |
| many_dependencies | 619 ms | 2 | 11 | 17,057 | 0 | yes |
| many_constraints | 681 ms | 1 | 14 | 20,762 | 0 | yes |
| many_policies | 372 ms | 2 | 12 | 21,150 | 0 | yes |
| many_candidate_operations | 372 ms | 1 | 305 | 199,252 | 0 | yes |
| incomplete_history | 3 ms | 2 | 0 | 3,702 | 0 | yes |
| budget_pressure | 2,197 ms | 200 | 6 | 11,599 | 5 | yes |
| large_response | 2,981 ms | 1 | 2,005 | 49,909 | 0 | yes |

Peak Python allocation ranged from 0.02 MB to 3.74 MB (tracemalloc peak, not
process RSS). Every response passed the contract validator. No comparison
with another tool is claimed.

## Interpreted audit

Classified as P0/P1/P2; only proven P0/P1 were fixed.

- **P0 — none found.** Two regressions were found and fixed during the cycle
  before final validation: (a) evidence and finding identities compared an
  optional `generation` of `None` against an `int`, raising `TypeError` on
  inputs with mixed generations (found by the `many_policies` benchmark
  scenario); (b) single-migration projects were refused instead of analyzed,
  which made the MCP tool unusable on the shipped example project. Both are
  covered by tests or the benchmark now.
- **P1 — fixed during the cycle:**
  - Core-truncation reasons now propagate into the shared ledger, so a core
    that stopped on its own budget is reported as truncated rather than as a
    clean run.
  - `coverage_complete`/`status` are recomputed from the final serialized
    coverage entries, so the envelope never disagrees with the per-domain
    statements.
  - The serializer reports its own outcome (`serialization` domain), so a
    CLI run cannot print a successful response while the serialization
    domain was never executed.
  - Bandit's reviewed-line baseline was updated for the one line the new
    `COMMANDS` entry shifted (`cli.py` B603).
- **P2 — deferred, not fixed:**
  - Evidence for object-level upstream findings is anchored on the candidate
    statement rather than on the object's original declaration site. The
    anchor is stated in the evidence; carrying the declaration site would
    require Core 03/04 to emit one.
  - `PREFLIGHT-DEPENDENCY-002` is emitted for an unresolved target even when
    the dependency domain is complete; the two are different statements
    (unknown impact vs. unknown structure) but read similarly.
  - `PREFLIGHT-COMPATIBILITY-004` fires once per candidate statement that
    Core 04 could not version-gate; a per-target collapse is possible later.
  - Benchmark scenarios use synthetic generated SQL, not real-world
    migrations.
  - `diagnostic_contract` does not validate every cross-field relationship
    (for example that `coverage.findings` sums to the mapped dimensions); it
    validates the documented invariants.
- **Known limitations** (by design, documented in `LIMITATIONS.md`): static
  text only; no live verification; incomplete coverage is not an upper
  bound; lock/rewrite/scan are static; a clean result is not a safety
  guarantee.

An independent audit was **not** performed. The P0/P1/P2 classification above
is a self-review of the work in this cycle.

## Modified and added files

Added (source):

- `src/sql_toolkit/preflight_v2/risk_classifier.py`
- `src/sql_toolkit/preflight_v2/diagnostic_collector.py`
- `src/sql_toolkit/preflight_v2/diagnostic_contract.py`
- `src/sql_toolkit/preflight_v2/diagnostic_serialization.py`
- `src/sql_toolkit/preflight_v2/preflight_engine.py`
- `src/sql_toolkit/preflight_v2/cli.py`
- `src/sql_toolkit/preflight_v2/mcp_adapter.py`
- `src/sql_toolkit/preflight_v2_cli.py`

Modified (source):

- `src/sql_toolkit/preflight_v2/__init__.py` — exports Cores 01–08
- `src/sql_toolkit/cli.py` — `preflight-v2` command registered
- `src/sql_toolkit/mcp_server.py` — `inspect_preflight_v2` tool

Added (tests, scripts, docs):

- `tests/test_preflight_v2_diagnostics.py`
- `tests/test_preflight_v2_orchestration.py`
- `tests/test_preflight_v2_limits.py`
- `tests/test_preflight_v2_cli_mcp.py`
- `scripts/benchmark_preflight_v2.py`
- `docs/preflight-v2/RISK_DIAGNOSTIC_CORE.md`
- `docs/preflight-v2/JSON_CONTRACT.md`
- `docs/preflight-v2/CLI_AND_MCP.md`
- `docs/preflight-v2/LIMITATIONS.md`
- `docs/preflight-v2/INVENTORY.json`
- `docs/V2_ENGINE_04_FINAL_REPORT.md` (this file)

Modified (tests, scripts, docs):

- `scripts/test_mcp.py` — expects 10 tools, adds 10 preflight-v2 checks
- `scripts/check_bandit.py` — reviewed baseline line shift
- `docs/preflight-v2/ARCHITECTURE.md` — Core 8 status, layout, shared
  budget, graph and CLI/MCP sections
- `README.md`, `README.pt-BR.md` — features, command, tool list, validation
- `CHANGELOG.md` — Core 08 entry
- `ROADMAP.md` — Engine 04 / Core 01–08 marked done

---

SQL executed: NO
Database modified: NO
Live database verified: NO
Independent audit performed: NO
New production dependencies: NO
Git commit: NO
Git push: NO
Release published: NO
