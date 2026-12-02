# Migrivex V2 — Final Report: Engines 01–03

Date: 2026-11-28
Scope: PostgreSQL AST V2 (01), Dependency Graph V2 (02), Security Intelligence V2 (03)
Version: 0.1.1 (unchanged; 0.2.0 was **not** applied)
Release published: NO · Git commit: NO · Git push: NO

---

## 1. Executive summary

Engines 01, 02 and 03 are complete and closed for this cycle. The residual
audit findings R01–R04 are resolved with targeted changes and new regression
tests. One additional real defect was found and fixed during the mandated
three-engine exercise: Security Intelligence V2 rejected any migration that
began with a UTF-8 BOM (its own demo fixture), because `pglast` treats a
leading `U+FEFF` as a syntax error. The project loader now decodes with
`utf-8-sig`, matching the AST/dependency engines.

All gates were run in the current environment; the numbers in section 10 are
the actual command outputs, not historical claims.

No distribution was published, no commit or push was made, and the version
was not bumped.

---

## 2. State of the three engines

| Engine | State | Basis |
| --- | --- | --- |
| 01 PostgreSQL AST V2 | Complete | selftest + unittest suites green |
| 02 Dependency Graph V2 | Complete (R02/R03 fixed) | edge accounting + read budget corrected |
| 03 Security Intelligence V2 | Complete (BOM defect fixed) | MCP `inspect_security_v2` returns bounded, partial-aware payloads |

Engines 04–06 were not started.

---

## 3. Problems found

| ID | Severity | Finding |
| --- | --- | --- |
| R01 | P1 | `project.py` read config/migrations via `Path.open` + separate `stat`; an entry could be a symlink/reparse point at read time, and regular-file validation relied on a TOCTOU-prone `is_file()`/`stat()` pair. |
| R02 | P1 | `build_structured_graph` read `min(MAX_FILE_SIZE, remaining)+1`, but did not separate the per-file limit from the global allowance, did not report the extra probe byte, and counted size-growth as a generic `read_error`. |
| R03 | P1 | `bounded_walk` and `impact_analysis` counted **nodes** touched as `examined_edges`. Parallel edges to the same node were undercounted; the impact direct scan, path reconstruction and adjacent-category scan spent extra edge work off-budget, and could report `complete` for a capped scan. |
| R04 | P2 | `_collect_cte_names` was defined twice (lines 2195 and 2273), the first fully shadowed by the second. Neither had any consumer. |
| BOM | P1 | `security_v2/project_loader.py` decoded with `utf-8`, preserving a leading `U+FEFF`; every BOM-prefixed migration (including `examples/demo-shop`) failed to parse, so Security V2 returned `parse_error`/`no_statements` and reported **zero** findings for a valid project. |
| Bandit gate | P1 | `scripts/check_bandit.py` could not parse Bandit output (progress banner precedes the JSON) and expected 4 findings while the tree now yields 5 (a reviewed `B105` false positive). The CI gate failed with "could not be verified". |
| Docs | P2 | README claimed 6 MCP tools (actual: 9), 445 checks, and omitted Security V2; README.pt-BR claimed 156 checks and 6 tools. |
| Manifest | P2 | `MANIFEST.in` pruned `docs/`, so technical documentation was absent from the sdist. |

---

## 4. Problems corrected

- **R01** — `project.py` gained `read_limited(path, limit)`, which opens with
  `os.O_RDONLY | O_BINARY | O_NOFOLLOW`, validates `S_ISREG` on the live
  descriptor via `os.fstat`, and reads `limit + 1` bytes (the extra byte is a
  probe). Migration enumeration now checks `lstat` first and rejects symlinks
  and non-regular entries before any `stat`. `inspect_project` re-validates
  each entry with `lstat` before reading. No claim of race-free filesystem
  behavior is made.
- **R02** — `build_structured_graph` now computes `allowed = min(MAX_FILE_SIZE,
  remaining)`, treats an oversized on-disk file as a failed file with an
  explicit `file_too_large` reason (not a silent skip), and detects growth
  during read through the probe byte without materializing an unbounded file.
  The extra probe byte is documented in code.
- **R03** — `_walk_filtered` and `bounded_walk` count each inspected edge
  (parallel edges counted individually). `impact_analysis` keeps one shared
  edge budget across the main walk, the direct scan, path reconstruction and
  the adjacent-category scan; exhausting it records `edge_limit` and prevents
  `complete`. The direct scan is now canonically ordered (deterministic when
  capped). `examined_edges` reports the total work across all phases.
  `_adjacent_categories` accepts an optional `max_edges` budget (backward
  compatible when omitted) and returns an extra `scanned` count.
- **R04** — removed the shadowed first `_collect_cte_names` definition. The
  surviving definition preserves behavior; the real scope logic is
  `_scope_relation_refs`, covered by new tests.
- **BOM** — `project_loader.load_migrations` decodes with `utf-8-sig`.
- **Bandit gate** — `check_bandit.py` parses the JSON object that follows the
  progress banner, and `REVIEWED` now includes the reviewed `B105` finding
  (`PredicateResult.PASS = "pass"`, an expression keyword, not a secret).
- **Docs / manifest** — see section 5.

---

## 5. Files modified and justification

| File | Change | Why |
| --- | --- | --- |
| `src/sql_toolkit/project.py` | `read_limited`, `lstat`-based validation, `MAX_CONFIG_SIZE` | R01 |
| `src/sql_toolkit/dependency_graph_v2.py` | edge accounting, shared impact budget, read budget, duplicate removal | R02, R03, R04 |
| `src/sql_toolkit/security_v2/project_loader.py` | `utf-8-sig` decode | BOM defect |
| `scripts/check_bandit.py` | robust JSON extraction + reviewed B105 | gate could not run |
| `scripts/benchmark_graph_v2.py` | report real `examined_edges` | R03 consistency |
| `MANIFEST.in` | include `docs/`, prune more local dirs, exclude `.env*`/logs | R06 |
| `README.md`, `README.pt-BR.md` | V2 sections, 9 tools, `inspect_security_v2`, limits | R05 |
| `docs/security-v2/INVENTORY.json` | hashes/totals recomputed for the changed module | keep inventory truthful |
| `CHANGELOG.md` | records the R01–R04 + BOM remediation | traceability |
| `tests/test_final_hardening_r01_r04.py` | new (18 tests) | R01–R04 regression |
| `tests/test_security_v2_file_safety.py` | +1 test | BOM regression |

Untouched by this pass but present in the working tree from prior work:
`dependency_graph.py`, `incremental_cache.py`, `mcp_server.py`,
`scripts/test_mcp.py`, the `security_v2/` package and its test suites,
`dependency_graph_v2.py`. These were audited, not rewritten.

---

## 6. Tests added

`tests/test_final_hardening_r01_r04.py` (18 tests):

- R01: regular read, symlink skip, oversized skip, `read_limited` bound,
  oversized-config handling.
- R02: global byte budget truncation, oversized file skipped before reading.
- R03: parallel edges counted individually; exact `examined_edges`; edge limit
  at budget; impact shares budget and reports truncation; cycles do not
  double-visit; no `complete` when truncated; deterministic capped direct scan.
- R04: single definition remains; CTE reference is not a persistent table;
  inner CTE does not hide the outer relation; `_scope_relation_refs` flags
  CTEs.

`tests/test_security_v2_file_safety.py`: `test_loader_strips_leading_bom`.

---

## 7. Real regression results

| Command | Result |
| --- | --- |
| `python -m compileall -q src tests scripts` | exit 0 |
| `python -m ruff check src scripts tests --force-exclude` | All checks passed |
| `python -m ruff check src/sql_toolkit/security_v2` | All checks passed |
| `python -m unittest discover -s tests` | **920 tests, OK** |
| `python -m sql_toolkit selftest` | **103/103, status ok** |
| `python scripts/test_mcp.py` | **38/38, status ok, 9 tools** |
| `python scripts/check_bandit.py` | exit 0 (reviewed findings only) |
| `python -m pip check` | No broken requirements found |
| `git diff --check` | exit 0 (only LF→CRLF notices) |

Baseline before changes: 901 unit tests. After: 920 (901 + 18 R01–R04 + 1
BOM).

---

## 8. MCP

- 9 tools registered: `project_summary`, `inspect_context`, `diagnose_error`,
  `search_dependencies`, `inspect_security`, `preflight_migration`,
  `inspect_impact`, `inspect_cycles`, `inspect_security_v2`.
- 38/38 stdio checks pass, including `security_v2_no_sql`,
  `security_v2_no_live_claim`, `security_v2_response_bound`,
  `security_v2_invalid_limit` and `security_v2_no_path_parameter`.
- `inspect_security_v2(profile, limit)` returns `scope:
  "historical_migrations"`, explicit `reasons` on partial coverage, and
  always `sql_executed=false`, `live_database_verified=false`,
  `effective_permissions_verified=false`.

---

## 9. Bandit

`python -m bandit -r src/sql_toolkit -f json` → 5 findings, **all LOW**:

| Rule | Severity | Confidence | Location | Assessment |
| --- | --- | --- | --- | --- |
| B404 | LOW | HIGH | `cli.py` | reviewed; fixed executable, `shell=False` |
| B603 | LOW | HIGH | `cli.py` | reviewed; fixed executable, `shell=False` |
| B404 | LOW | HIGH | `docker_doctor.py` | reviewed; documented PATH risk |
| B603 | LOW | HIGH | `docker_doctor.py` | reviewed; documented PATH risk |
| B105 | LOW | MEDIUM | `security_v2/policy_composition.py:12` | false positive: `"pass"` is a predicate classification keyword |

No Medium or High findings. No `# nosec`. The reviewed list is pinned in
`scripts/check_bandit.py` and shown inline in CI.

---

## 10. Benchmark (synthetic, local)

`scripts/benchmark_graph_v2.py`, Python 3.13.3, Windows 10, median of 3.

Traversal (17 scenarios). Shared-budget invariant holds: for every capped
scenario `examined_edges ≤ max_edges`.

| Scenario | edges avail | visited | examined | status | reasons | ms |
| --- | --- | --- | --- | --- | --- | --- |
| chain_100_tail_full | 100 | 100 | 411 | partial | path_limit | 3.1 |
| chain_100_depth_limited | 100 | 5 | 28 | partial | depth_limit | 0.26 |
| chain_1000_tail_full | 1000 | 1000 | 2211 | partial | path_limit | 17.2 |
| chain_10000_tail_full | 10000 | 10000 | 20211 | partial | path_limit | 187.9 |
| branching_10000 | 11000 | 9991 | 23000 | partial | path_limit | 216.1 |
| cyclic_10000 | 10200 | 0 | 0 | complete | — | 0.01 |
| parallel_1000 | 1000 (1 pair) | 1 | 2002 | complete | — | 0.81 |
| truncated_10000 | 10000 | 49 | 50 | partial | direct_limit, edge_limit | 0.56 |

Determinism: identical inputs produce identical `direct_dependents` and reason
sets across repeated runs (asserted by
`test_impact_direct_scan_is_deterministic_when_capped`).

Full SQL pipeline (write → read → parse → extract → graph):

| Tables | Nodes | Edges | Build ms | tracemalloc peak |
| --- | --- | --- | --- | --- |
| 100 | 300 | 497 | 203.5 | 5.5 MB |
| 1000 | 3000 | 4997 | 4437.3 | 12.9 MB |

`tracemalloc` is Python-tracked memory only; native `pglast` allocations are
not included and are not claimed.

---

## 11. Distribution validation

Built into a temporary directory (`python -m build --no-isolation`):

- `migrivex-0.1.1-py3-none-any.whl` — twine **PASSED**
- `migrivex-0.1.1.tar.gz` — twine **PASSED**
- Wheel: 37 `security_v2` modules present; `dependency_graph_v2` present;
  no `.env`; no `__pycache__`.
- sdist: now contains `docs/architecture/dependency-graph-v2.md`,
  `docs/security-v2/ARCHITECTURE.md`, `docs/security-v2/LIMITATIONS.md`,
  `docs/security-v2/INVENTORY.json`; no `.env`.
- Isolated venv install of the wheel: `migrivex selftest` → 103/103.
- Installed-package exercise of the three engines: AST import OK; graph over
  `examples/demo-shop` → 14 nodes / 21 edges, not truncated; impact complete;
  `inspect_security_v2` returns a bounded, partial-aware payload.

Artifacts were **not** published.

---

## 12. Known limitations (unchanged, documented)

- Static analysis only; no SQL execution, no database connection.
- Authorization is *declared*, not *effective*; RLS enforcement, role
  inheritance, `BYPASSRLS`, JWT claims and managed Supabase configuration are
  not verified.
- Complex policy predicates are not evaluated; classification is bounded and
  conservative.
- Historical replay stops at the first unsupported state transition (for
  example an index declaration), so later declarations in that file are not
  replayed. This is deliberate and surfaced as `unsupported` /
  `ingestion_incomplete`.
- Filesystem race conditions are reduced, not eliminated.
- `tracemalloc` is not total process/native memory.

See `docs/security-v2/LIMITATIONS.md`.

---

## 13. Residual risks

- The Security V2 unsupported-statement halt means a project whose migration
  interleaves index/constraint DDL before RLS changes receives no RLS finding
  for those tables. This is a known semantic limitation, not a crash; it is
  reported, never silent.
- Bandit `B404`/`B603` in `docker_doctor.py` retain a documented `PATH` risk.
- No LICENSE file: the maintainer must choose a license (documented in
  CONTRIBUTING.md and the PT README). Not invented here.

---

## 14. Pending (not blockers for 01–03)

- P2: broaden Security V2 supported statement coverage so a single index does
  not halt replay.
- P2: token/latency benchmark methodology (roadmap).
- P2: add a LICENSE once the maintainer decides.

---

## 15. Git state

- Branch `main`; no commit, no push, no tag, no publish performed.
- Pre-existing uncommitted work (engines 01–03, all `security_v2/`, tests,
  docs) preserved unchanged except where this pass required edits.
- Working tree contains only the changes listed in section 5 plus the
  pre-existing untracked V2 files.

---

## 16. Technical decision

Engines 01, 02 and 03 are **closed** for this cycle. The audit findings R01–R04
are fixed with regression tests, the BOM defect is fixed, and every gate
(compile, Ruff, unittest 920, selftest 103, MCP 38/9 tools, Bandit LOW-only,
pip check, twine, isolated install) was verified in the current environment.

Version remains 0.1.1. 0.2.0 was not applied. Engines 04–06 remain unimplemented.

---

## 17. Next engine (from ROADMAP.md)

`ROADMAP.md` does **not** enumerate numbered engines 04–06; it lists "Next"
and "Later" items, not motor names. This report therefore does **not** invent
a Motor 04 name. The roadmap's next candidates, in order, are:

- **Codex integration validation** (MCP client parity with Claude Code).
- **Reproducible benchmark harness** (tokens and latency) with published
  methodology and raw data.
- **Expanded construct coverage** (domains, composite/range types, rules,
  publications, foreign tables, partitions) and a **column-level type and
  nullability model**, followed by **migration ordering analysis**.

Criteria to approve any of these: selftests and unittest green, Ruff clean,
Bandit LOW-only with reviewed findings, MCP checks passing, bounded responses,
and explicit partial-coverage reasons. None is implemented here.
