# Native Parser — Phase 03.1 Report

**MIGRIVEX | NATIVE PARSER | PHASE 03.1 — CROSS-PLATFORM SANITIZER & POSIX VALIDATION**

## Implementation status

Complete for the locally-executable scope. The real libpg_query 17-6.2.5 C
library was rebuilt from the in-repo pinned source with AddressSanitizer,
UndefinedBehaviorSanitizer and ThreadSanitizer and exercised on **Linux**
(Ubuntu 24.04, x86-64, clang 18.1.3). A GitHub Actions matrix was added for
Linux, macOS and Windows. macOS could not be executed locally (Windows host) and
is therefore **defined in CI, not validated**; that is stated, not glossed.

No engines, CLI, MCP, pyproject dependencies, version, or migrations were
changed. `pglast` remains the production parser. No commit or push was made.

## Upstream and provenance

| Fact | Value |
| --- | --- |
| Upstream | pganalyze/libpg_query, release tag **17-6.2.5** (PostgreSQL 17.7) |
| Source tree | `experiments/native_parser/native/libpg_query` (extracted verbatim from pglast 7.24 sdist; BSD-3-Clause, not GPL) |
| `pg_query.proto` SHA-256 | `e882f62573cc3c5ac075feea8c428b16e6a43b9b5107a7f4cd6240f8c66a8b34` |
| `pg_query.h` SHA-256 | `efe8dd4df88cd5f0d376148ce955008190e9c55d6d710ba6548e0001a87ec15c` |
| `LICENSE` SHA-256 | `f9352c20940619a380a5e9f23cebe34d8f797cfbd747fc236a7a3e5fc8ef9b41` |
| Version pin | `Makefile`: `VERSION = 6.2.5`, `PG_VERSION = 17.7`, `PROTOC_VERSION = 25.1` |
| Grammar version at load | `170007` (verified by `verify_library.py`) |

The `.proto` hash matches the value already recorded in `ast_schema.json`, so the
instrumented build and the typed schema are the same release. No floating branch,
no downloaded binary; the source is in-repo and pinned.

## Instrumented C build

Built by `scripts/native-parser/build_instrumented.sh`, which compiles every
`.c` under the pinned tree (83 files: `src/*.c`, 57 `src/postgres/*.c`,
protobuf-c, xxhash) and links a shared object per variant:

| Variant | Flags | Artifact size (Linux) | Instrumentation symbols |
| --- | --- | --- | --- |
| asan | `-fsanitize=address -fno-omit-frame-pointer -g -O1` | 17.98 MB | 43 `__asan_*` |
| ubsan | `-fsanitize=undefined -fno-sanitize-recover=all …` | 12.10 MB | 10 `__ubsan_*` |
| tsan | `-fsanitize=thread -fno-omit-frame-pointer -g -O1` | 10.42 MB | 23 `__tsan_*` |
| plain | `-O1 -g` | ~9 MB | none |

`verify_library.py --expect <variant>` proves the instrumentation symbols are
present and the grammar version is `170007`; it also reads the loader's runtime
view (`ldd`/`otool`) when present.

## ASan and UBSan results (Linux x86-64)

Full native suite (14 modules, 124 tests) run per-module in a fresh process with
the runtime preloaded (`LD_PRELOAD`), including the 511-case differential corpus
(487 valid + 24 invalid) against the pglast 7.24 oracle.

| Variant | Modules passed | Sanitizer findings in libpg_query | Differential | Exit |
| --- | --- | --- | --- | --- |
| ASan | 14 / 14 | **0** (no use-after-free / overflow / bad-free) | 487/487 valid, 24/24 invalid, 0 unresolved | 0 |
| UBSan | 14 / 14 | **0** (no signed overflow / shift / alignment / null-deref) | same | 0 |

The Phase 02 use-after-free (`error.contents` read after free) is re-checked
under ASan by `test_error_snapshot_survives_allocator_churn`; a broken snapshot
would be a heap-use-after-free read. ASan reports none.

Sanitizer options used and why (no real error is suppressed): `detect_leaks=0`
(CPython leaks at exit — interpreter, not library), `allocator_may_return_null=1`
(so libpg_query's own "memory exhausted" path runs instead of ASan aborting on a
huge allocation), `quarantine_size_mb=16:max_redzone=64` (bound shadow
bookkeeping), `halt_on_error=1`. Documented in `SANITIZER_VALIDATION.md`.

## TSan results (Linux x86-64)

TSan cannot drive an uninstrumented CPython; a C harness
(`experiments/native_parser/harness/threads.c`) calls `pg_query_parse` +
`pg_query_scan` from pthreads against the TSan library.

| Threads | Iterations | Failures | TSan races | Exit |
| --- | --- | --- | --- | --- |
| 8 | 50 | 0 | **0** | 0 |
| 12 | 200 | 0 | **0** | 0 |

Local Docker required `--security-opt seccomp=unconfined` for TSan's
`personality()` call. See `CONCURRENCY_SANITIZER.md` for what this proves (the C
library is race-free under these calls) and does not (the Python layer).

## POSIX reliability

Executed on real Linux: subprocess creation, graceful shutdown, forced kill,
request timeout, unexpected EOF, killed-worker restart, no-orphan check, restart
budget, pipe protocol, and POSIX rlimits — all under ASan and UBSan. See
`POSIX_VALIDATION.md`. macOS POSIX paths are the same code, run only in CI.

## Resource limits

Per-platform status classified as HARD_LIMIT_ENFORCED / SOFT_LIMIT /
OBSERVED_USAGE / UNSUPPORTED / UNKNOWN in `RESOURCE_LIMITS.md`. Windows Job
memory cap is HARD and over-cap containment is tested; Linux `RLIMIT_AS` is
applied-in-child (SOFT until an end-to-end containment test exists); macOS is
UNKNOWN locally. No cross-platform equivalence is claimed.

## Defects discovered and fixed

| # | Defect | Severity | Evidence | Fix |
| --- | --- | --- | --- | --- |
| 1 | **Worker env allow-list dropped sanitizer vars**, so the isolated executor could not load an instrumented library (child failed `undefined symbol: __asan_*`). | medium | ASan worker tests errored; `_PASS_ENV` lacked `LD_PRELOAD`/`DYLD_INSERT_LIBRARIES`/`ASAN_OPTIONS`. | Added those (library paths/options only, no secrets) to `_PASS_ENV`. |
| 2 | **POSIX-limit tests set `RLIMIT_AS` in-process**, irreversible and fatal under ASan (`MemoryError`). | medium (test isolation) | ASan `resources` module failed with `MemoryError` in dataclasses. | Tests apply rlimits in a disposable child; the rlimit probe drops the sanitizer preload (a small RLIMIT_AS is incompatible with sanitizer shadow space). |
| 3 | **`test_statement_location_matches_pglast` hard-imported pglast** with no skip guard, erroring when the oracle is absent. | low | ASan run without pglast errored. | Guarded with skip-on-ImportError. |
| 4 | **`verify_library.py` couldn't dlopen an instrumented lib** without preloading the runtime; also used the wrong UBSan runtime name and the two-token `-print-file-name` form clang rejects. | low (tooling) | verifier failed on asan/ubsan/tsan libs. | Preload subprocess fallback; `libclang_rt.ubsan_standalone`; `=` form; TSan dlopen treated as expected. |
| 5 | **Deep-nesting fuzz aborted under ASan** with `Failed to mmap` (shadow-address exhaustion across a single long process). | low (test harness) | ASan run aborted at `test_deep_nesting_does_not_crash`. | Runner executes each module in a fresh process; bounded ASan options. Module passes. |

None changed parse output; the differential corpus stayed 487/487 with 0
unresolved after every fix.

## Tests and totals

- No existing test was weakened; three tests were made honest (skip guard,
  child-process rlimits, deterministic containment).
- New Phase 03.1 files: 4 shell/python scripts (build, verify, run-sanitizer,
  run-tsan), 1 C harness, 1 workflow, 5 docs.
- **Windows full unit suite (local): 2437 tests, 1 skip, 0 failures.**
- **Native suite under ASan (Linux): 124 tests, 14/14 modules, 0 findings.**
- **Native suite under UBSan (Linux): 124 tests, 14/14 modules, 0 findings.**
- Differential corpus: 487/487 valid + 24/24 invalid, 0 unresolved (Windows and
  Linux/ASan+UBSan).

## CI workflow

`.github/workflows/native-parser-safety.yml` — jobs:
`linux-sanitizers` (ASan, UBSan × Python 3.11/3.13), `linux-tsan`,
`macos-sanitizers` (ASan, UBSan × 3.11/3.13), `windows-regression` (uninstrumented,
no ASan claim). Security: `permissions: contents: read`, no
`pull_request_target`, no secrets, in-repo pinned source, per-OS/arch/python/
sanitizer artifact names, instrumented binaries never published as distributions.

## Known limitations

- **macOS not executed locally** (Windows host); validated only when the CI job
  runs. Recorded as defined-in-CI.
- **Windows ASan not run**: no usable x64 ASan runtime in the local MSVC
  toolchain. Only the uninstrumented suite ran on Windows.
- Local Linux runs used Python 3.12 (container); CI covers 3.11 and 3.13.
- Linux `RLIMIT_AS` containment is applied but not proven end-to-end by a test.
- TSan covers the C harness, not the Python layer; `concurrent_safe_proven` stays
  `False`.
- Sanitizer runs find bugs in exercised paths; they are evidence, not proof.

## Decisions

- Production parser changed: **No.**
- Engines modified: **No.**
- Version changed: **No** (0.2.0).
- Git commit: **No.**
- Git push: **No.**
- Release published: **No.**

**Decision: CONDITIONAL GO** for Phase 04 (Engine Integration). Linux is now
validated with real ASan/UBSan/TSan evidence and POSIX reliability; that removes
two of the Phase 03 blockers **for Linux**. Still outstanding: macOS must run in
CI (no local host), and memory-safety remains evidence-backed, not proven — so
the gate does not become an unconditional GO.

**Next phase:** Native Parser Engine Integration — not started; awaiting
authorisation.
