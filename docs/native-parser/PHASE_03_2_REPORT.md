# Native Parser — Phase 03.2 Report

**MIGRIVEX | NATIVE PARSER | PHASE 03.2 — FINAL EVIDENCE, SECURITY REVIEW & CI CLOSURE**

Independent audit of Phase 03.1. Every claim below was re-derived from artifacts,
logs and commands in this phase, not copied from the previous report. Evidence is
labelled by where it ran: **local-Windows**, **local-Linux (Docker)**, **CI**,
or **defined-only**.

No engines, CLI, MCP, public APIs, contracts, migrations, `pyproject.toml`, or
version were changed. `pglast` remains the production parser. No commit, push,
tag, or release. `experiments/` is preserved (untracked).

---

## A. Executive summary

| Blocker | Result | Evidence |
| --- | --- | --- |
| A. TSan exercises real libpg_query | **PASS** | binary NEEDED/ldd → TSan lib; `U pg_query_parse`/`scan`/`free_*`; TSan positive control exits 66; harness 8×50 & 12×200 = 0 races |
| B. UBSan exact counts | **PASS** | 124 collected, 115 passed, 9 skipped, 0 failed, 0 findings, exit 0; library verified `instrumented: true`, v170007 |
| C. Bandit B603 exceptions | **PASS** | one Popen call, fixed argv, shell=False, restricted env; registry has exactly one B603 + one B404 for the module, scoped by file+line+severity |
| D. RLIMIT_AS end-to-end | **PASS** | real worker under 120 MiB cap: heavy parse contained (`WorkerError`, no fake result), worker restarted, next request OK, no orphan |
| E. GitHub CI / macOS | **BLOCKED** | workflow is untracked/not on remote; running it needs commit+push (not authorised); macOS never executed |
| G. Provenance | **PASS** | tag 17-6.2.5 → commit c2c27b1e…; pg_query.h, .proto, LICENSE **byte-identical (SHA-256)** to that commit |
| Regression | **PASS** | Windows 2438 tests (2 skips, 0 fail); ASan 125 (10 skips, 0 fail); differential 487/487, 0 unresolved |

**Decision: CONDITIONAL_GO.** All four locally-executable blockers (A–D), the
security review (C) and provenance (G) are closed with reproducible evidence.
The only outstanding item is external: the CI/macOS jobs have not run because the
workflow cannot be pushed in this phase. Per the brief, a correct YAML is not a
CI validation, so this is CONDITIONAL_GO, not GO_FOR_PHASE_04.

---

## B. TSan (blocker A)

**Question:** does the harness actually exercise the TSan-instrumented
`libpg_query`, or just run pthreads?

Verified against the built artifacts (Linux x86-64, clang 18):

| Check | Command | Result |
| --- | --- | --- |
| Linkage | `readelf -d threads.tsan` | `NEEDED … libpg_query.tsan.linux-x86_64.so`; `RUNPATH` to its dir |
| Runtime resolution | `ldd threads.tsan` | `…/libpg_query.tsan.linux-x86_64.so (0x…)` |
| Calls real API | `nm -D threads.tsan` | `U pg_query_parse`, `U pg_query_scan`, `U pg_query_free_parse_result`, `U pg_query_free_scan_result` |
| API defined in lib | `nm -D libpg_query.tsan…so` | `T pg_query_parse`, `T pg_query_scan` |
| Library instrumented | `nm -D libpg_query.tsan…so \| grep -c __tsan_` | **23** |
| TSan is active | positive control (`shared++` race) | `WARNING: ThreadSanitizer: data race`, exit **66** |

Harness (`experiments/native_parser/harness/threads.c`): each thread loops over 5
statements (4 valid DDL/DML/CTE/Unicode + 1 invalid), calling `pg_query_parse`
then `pg_query_free_parse_result`, `pg_query_scan` then
`pg_query_free_scan_result`. Each thread writes only its own `thread_arg`
(no shared mutable buffer). Failures are counted and returned as exit 1.

Runs (reproduced from current source this phase):

| Threads | Iterations | failures | TSan races | exit |
| --- | --- | --- | --- | --- |
| 8 | 50 | 0 | 0 | 0 |
| 12 | 200 | 0 | 0 | 0 |

The positive control proves TSan detects races in this environment; therefore the
harness's clean exit means "no race in libpg_query's parse/scan under concurrency
here", not "TSan was inert". **Caveat (unchanged):** this exercises the C library,
not the Python/ctypes layer.

**Local-Docker limitation:** TSan needs `--security-opt seccomp=unconfined`
(it calls `personality(ADDR_NO_RANDOMIZE)`, blocked by default Docker seccomp).
Not a library property; GitHub runners run TSan natively.

---

## C. UBSan (blocker B)

Re-run this phase against the UBSan library; counts extracted from the unittest
summaries, not estimated.

| Field | Value |
| --- | --- |
| Platform | Ubuntu 24.04 (WSL2 kernel), x86-64 — **local-Linux** |
| Compiler | Ubuntu clang 18.1.3 |
| Sanitizer | UBSan (`-fsanitize=undefined -fno-sanitize-recover=all`) |
| Library | `libpg_query.ubsan.linux-x86_64.so`; `verify_library.py --expect ubsan` → `instrumented: true`, `pg_version_num: 170007` |
| Instrumented modules | 14 / 14 PASS |
| Native Parser tests collected | **124** |
| Passed | **115** |
| Skipped | **9** (6 RSS-unavailable, 2 Windows-only, 1 Windows-Job-only) |
| Failed | **0** |
| Differential valid | 487 / 487 (all 4 diff tests ok) |
| Differential invalid | 24 / 24 |
| Sanitizer findings | **0** |
| Exit code | **0** |

The 9 skips are environment skips (RSS is Windows-only here; three tests are
Windows-specific), not sanitizer failures. Library-dependent tests all ran against
the UBSan build. ASan and UBSan results are reported separately (ASan: 125
collected, 10 skipped — one extra skip because the new `RLIMIT_AS` E2E test is
incompatible with sanitizer shadow space and skips under ASan/UBSan by design).

---

## D. Bandit (blocker C)

`src/sql_toolkit/native_parser/worker_supervisor.py` launches the parser worker
with **one** `subprocess.Popen` call (line 128; Bandit flags the `shell=False`
keyword at line 133). Findings for the module:

| Finding | Line | Status | Justification |
| --- | --- | --- | --- |
| B404 | 22 | reviewed false positive | `import subprocess`, needed to launch the worker |
| B603 | 133 | reviewed false positive | argv is `[sys.executable, "-u", "-m", "sql_toolkit.native_parser.native_worker"]` — a **list**, no shell interpolation; `shell=False` explicit |
| B105 | 165 (scanner.py) | reviewed false positive | `"NO_KEYWORD"` is a proto enum value, not a credential |

Audit of the 7 safety invariants (all confirmed in code):

1. Argument list, no shell interpolation — `_worker_command()` returns a list
   built from `sys.executable` + fixed module name.
2. `shell=False` — explicit at line 133.
3. No arbitrary external command — the module name is a hard-coded literal; no
   config or request data reaches argv.
4. No executable substitution — `sys.executable` is the running interpreter.
5. Restricted env — `_worker_env` allow-lists only `_PASS_ENV` names.
6. Timeouts and controlled shutdown — startup/request/shutdown timeouts; `_kill`
   on timeout.
7. No orphans — explicit `kill()` + `wait()`; Job Object `KILL_ON_JOB_CLOSE` on
   Windows; pid-alive tests.

The registry (`scripts/check_bandit.py`) has exactly three entries for this
module (B404:22, B603:133, B105:165), each scoped by file+line+severity. The
prompt's reference to a "B603 line 125" was the pre-03.1 line number; it was
updated to 133 when `_PASS_ENV` grew in Phase 03.1, and there is still exactly one
B603 occurrence. Gate: `check_bandit.py` exits 0 ("Only the reviewed findings
documented in SECURITY.md remain"); no generic bypass added.

---

## E. RLIMIT_AS (blocker D)

New reproducible test: `tests/test_native_parser_resources.py::RlimitAsContainmentTests`
(Linux-only; skips on Windows and under a sanitizer). Run with the
**non-sanitized** library (`libpg_query.plain.linux-x86_64.so`) — a small
`RLIMIT_AS` is incompatible with sanitizer shadow space, so ASan/UBSan are not the
right vehicle for this specific test (documented).

Scenario: a supervised worker is started with `address_space_bytes = 120 MiB`; a
~1 MB wide SELECT (~400k columns) is the heavy input, chosen to exceed the cap by
a wide margin while staying well under `max_input_bytes`.

| Step | Observed |
| --- | --- |
| Limit applied in child | `native_worker._apply_child_limits()` calls `setrlimit(RLIMIT_AS)`; result `applied: True` |
| Startup under cap | worker starts, small `SELECT 1;` parses normally |
| Heavy operation | `palloc` fails → libpg_query `proc_exit` prints `Terminating process due to FATAL error`, worker exits status 1 mid-reply |
| Supervisor sees failure | rejects truncated reply → `WorkerError` ("reply is not valid framed JSON"); **no completed result** |
| Parent operational | yes; supervisor process stays alive |
| Recovery | next `SELECT 2;` restarts a new worker (pid changed) and succeeds |
| Orphan | original pid dead after shutdown (none) |
| Protocol integrity | truncated reply never accepted as data |

**Classification:** Linux `RLIMIT_AS` promoted from SOFT to **HARD_LIMIT_ENFORCED**
for the property "contains a heavy parse without producing a falsely-complete
result, and the supervisor recovers". Precisely scoped: this is virtual
address-space containment with worker termination, **not** a physical-RAM limit
and **not** a graceful `NativeParseError`. `RLIMIT_CPU`, `RLIMIT_NPROC`, and macOS
remain SOFT/UNKNOWN.

---

## F. CI and macOS (blocker E)

Audited `.github/workflows/native-parser-safety.yml`:

| Property | Status |
| --- | --- |
| Jobs | `linux-sanitizers`, `linux-tsan`, `macos-sanitizers`, `windows-regression` |
| Matrix | Ubuntu 24.04 (py 3.11/3.13 × asan/ubsan), macos-14 (py 3.11/3.13 × asan/ubsan), linux-tsan (3.13), windows-latest (3.11/3.13, uninstrumented) |
| `permissions` | `contents: read` only |
| `pull_request_target` | absent |
| Secrets | none |
| Builds library in-runner | yes, via the same `build_instrumented.sh` |
| Artifact isolation | per OS/arch/python/sanitizer name |
| Published binaries | none (logs only; instrumented libs are not distributions) |

**Execution state (the decisive audit):** `gh workflow list` shows only
`action-validation` and `tests` on the remote. `native-parser-safety.yml` is
**untracked locally** and therefore not on `origin/main`. It cannot run until it
is committed and pushed. Phase 03.2 is expressly forbidden from committing or
pushing, so:

- **No GitHub Actions run exists for Phase 03.1 or 03.2.**
- **No macOS job has ever executed.** macOS is *defined, not validated.*

Required user action to close blocker E (only after authorisation):

```
git add .github/workflows/native-parser-safety.yml \
        scripts/native-parser experiments/native_parser/harness
git commit -m "ci(native-parser): phase 03.1/03.2 sanitizer + POSIX matrix"
git push origin main
gh workflow run native-parser-safety.yml
gh run watch
```

The workflow also triggers on the relevant `paths` for a PR, so a PR from a fork
would exercise it without secrets once it is on `main`.

---

## G. Provenance

| Fact | Verified value |
| --- | --- |
| Source repo | `github.com/pganalyze/libpg_query` |
| Tag | `17-6.2.5` |
| Tag → commit | **c2c27b1e5b13584b594e5dee082f9d007b5e721b** (`gh api git/refs/tags/17-6.2.5`) |
| `pg_query.h` | local SHA-256 **matches** the blob at that commit |
| `protobuf/pg_query.proto` | local SHA-256 **matches** the blob at that commit |
| `LICENSE` | local SHA-256 **matches** the blob at that commit |
| PostgreSQL | 17.7 (`PG_VERSION`, `PG_VERSION_NUM 170007`) |
| Protocol Buffers | `PROTOC_VERSION = 25.1` |
| Licenses | BSD-3-Clause (libpg_query), BSD-2-Clause (protobuf-c, xxhash), PostgreSQL License (grammar) — no GPL |

> Correction note: protobuf-c is BSD-2-Clause, not BSD-3-Clause, per the vendored
> `vendor/protobuf-c/*.h|.c` headers. This is a documentation fix only; the
> provenance facts, hashes and results in this report are unchanged.

The three key files were compared byte-for-byte against the upstream commit via
the GitHub API (read-only). Tag, version, and license text were **not** taken as
proof; the content hashes are the proof. The tree was extracted from the pglast
7.24 sdist, whose `libpg_query/` subdirectory is upstream verbatim (consistent
with the matching hashes above).

---

## H. Regression

Baseline (Phase 03.1) is reference, not auto-approved; new results measured this
phase.

| Suite | Baseline (03.1) | Phase 03.2 | Notes |
| --- | --- | --- | --- |
| Windows full unit suite | 2437 (1 skip) | **2438 (2 skips, 0 fail)** | +1 test (new RLIMIT E2E, skips on Windows), +1 skip (POSIX-only + Linux-only) |
| Native under ASan (Linux) | 124 (0 findings) | **125 collected, 10 skips, 0 fail, 0 findings** | +1 new test, skips under sanitizer by design |
| Native under UBSan (Linux) | — | **124 collected, 115 pass, 9 skip, 0 fail** | exact counts (this report) |
| Differential corpus | 487/487, 24/24, 0 unresolved | **487/487, 24/24, 0 unresolved** | unchanged |
| Selftests | 103/103 | 103/103 | unchanged |
| MCP | 63 / 12 tools | 63 / 12 tools | unchanged |
| Ruff | clean | clean | |
| Bandit | exit 0 | exit 0 | B603 line updated 125→133 earlier; still one occurrence |
| compileall | clean | clean | |
| pip check | clean | clean | |
| Docs validator | 152 files / 0 | see gate output | |
| License validator | 0 | 0 | |
| git diff --check | clean | clean | |

The one new test this phase is a genuine behaviour test (RLIMIT containment), not
a count-inflating trivial test. No existing test was weakened or removed.

---

## I. Git state

| Item | Value |
| --- | --- |
| Branch | `main` |
| HEAD before/after | `c5df172` (unchanged) |
| Tracked modified | `THIRD_PARTY_NOTICES.md`, `docs/release/V030_READINESS.md`, `scripts/check_bandit.py` (all pre-existing from earlier phases) |
| New this phase | `tests/test_native_parser_resources.py` edit (added `RlimitAsContainmentTests`); docs updated: RESOURCE_LIMITS, SANITIZER_VALIDATION, CONCURRENCY_SANITIZER, POSIX_VALIDATION, PLATFORM_VALIDATION, PHASE_03_2_REPORT (new) |
| Untracked preserved | `experiments/`, `docs/native-parser/`, `scripts/native-parser/`, `.github/workflows/native-parser-safety.yml`, all `tests/test_native_parser_*` |
| Instrumented artifacts | under `experiments/native_parser/build/instrumented/` — gitignored, not published |
| Commit / push / tag / release | **none** |

---

## J. Next step

Phase 04 (Engine Integration) is **not** technically unblocked yet: the only
remaining precondition is blocker E — a real green CI run on Linux and macOS. The
local evidence (ASan/UBSan/TSan/RLIMIT) is strong and reproducible, but the brief
requires CI execution, which needs a commit+push the user must authorise.

**Awaiting the user's review of this report and authorisation to push the
workflow** before any engine integration. Phase 04 is not started.
