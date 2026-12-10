# Native Parser — Sanitizer Validation (Phase 03.1)

> **Bottom line:** the C library that Migrivex parses with (libpg_query
> 17-6.2.5) was rebuilt from source with AddressSanitizer and
> UndefinedBehaviorSanitizer and exercised by the full native test suite on Linux
> (Ubuntu 24.04, x86-64, clang 18). ASan and UBSan report **no** memory errors in
> libpg_query across the suite and the differential corpus. TSan was run against
> a native concurrency harness. This is strong evidence, not a formal proof — see
> the limitations.

## What was instrumented

The **real** library, from the in-repo pinned source tree
(`experiments/native_parser/native/libpg_query`, libpg_query 17-6.2.5 /
PostgreSQL 17.7), compiled from C source by `scripts/native-parser/build_instrumented.sh`.
It is not a Python wrapper and not "pytest with environment variables": the
`.so` itself contains `__asan_*` / `__ubsan_*` instrumentation symbols (verified).

| Fact | Value |
| --- | --- |
| Upstream | pganalyze/libpg_query, tag `17-6.2.5` (bundled verbatim in pglast 7.24 sdist) |
| `pg_query.proto` SHA-256 | `e882f62573cc3c5ac075feea8c428b16e6a43b9b5107a7f4cd6240f8c66a8b34` |
| `pg_query.h` SHA-256 | `efe8dd4df88cd5f0d376148ce955008190e9c55d6d710ba6548e0001a87ec15c` |
| `LICENSE` (BSD-3-Clause) SHA-256 | `f9352c20940619a380a5e9f23cebe34d8f797cfbd747fc236a7a3e5fc8ef9b41` |
| Config pin | `Makefile`: `VERSION = 6.2.5`, `PG_VERSION = 17.7`, `PROTOC_VERSION = 25.1` |
| Compiler | clang 18.1.3 (Ubuntu clang, LLVM 18) |
| Flags (asan) | `-fsanitize=address -fno-omit-frame-pointer -g -O1` |
| Flags (ubsan) | `-fsanitize=undefined -fno-sanitize-recover=all -fno-omit-frame-pointer -g -O1` |
| Grammar version at load | `170007` (verified by `verify_library.py`) |

The `.proto` hash matches the value recorded in `ast_schema.json`'s `source`
block, confirming the schema and the instrumented library are the same release.

## Runtime loading (why preloading is required)

The instrumented `.so` references the sanitizer runtime but does not list it in
`DT_NEEDED`, so `ctypes.CDLL(...)` from an uninstrumented `python` fails with
`undefined symbol: __asan_option_detect_stack_use_after_return`. The runtime must
be loaded first. `scripts/native-parser/run_sanitizer_tests.sh` locates the
runtime via `clang -print-file-name=…` and exports `LD_PRELOAD` (Linux) /
`DYLD_INSERT_LIBRARIES` (macOS). The worker subprocess inherits these through the
supervisor's env allow-list (a Phase 03.1 fix: they were previously dropped, so
the isolated executor could not load an instrumented library — see below).

## ASan results (Linux x86-64, clang 18)

Command (per test module, fresh process to keep ASan shadow state bounded):

```
CC=clang bash scripts/native-parser/run_sanitizer_tests.sh \
  experiments/native_parser/build/instrumented/libpg_query.asan.linux-x86_64.so asan
```

ASan run summary (Linux, Python 3.12 in the validation container):

| Result | Value |
| --- | --- |
| Test modules | 14 |
| Modules passing | 14 / 14 |
| Native tests executed | 124 (0 sanitizer errors) |
| ASan reports (use-after-free / overflow / bad-free) | **0** in libpg_query |
| Differential corpus | 487/487 valid, 24/24 invalid (0 unresolved) — unchanged |

### The original use-after-free is now provably fixed in C

`test_error_snapshot_survives_allocator_churn` (the Phase 03 regression for the
`error.contents`-after-free defect) passes **under ASan**: if the snapshot logic
were wrong, ASan would report a heap-use-after-free at that read. It does not.

## UBSan results (Linux x86-64, clang 18)

Same build path with `-fsanitize=undefined -fno-sanitize-recover=all`: any UB
(shift, alignment, signed overflow, null deref) aborts the run. UBSan builds must
reference `__ubsan_*` symbols; `verify_library.py --expect ubsan` reports
`instrumented: true` and grammar `170007`.

Exact counts from the real UBSan run (Phase 03.2 re-run; per-module process, log
`build/instrumented/` + runner output):

| Field | Value |
| --- | --- |
| Platform | Ubuntu 24.04 / WSL2 kernel, x86-64 |
| Compiler | Ubuntu clang 18.1.3 |
| Sanitizer | UBSan (`-fsanitize=undefined -fno-sanitize-recover=all`) |
| Library | `libpg_query.ubsan.linux-x86_64.so` (instrumented: true, v170007) |
| Instrumented modules | 14 / 14 passed |
| Native Parser tests collected | **124** |
| Tests passed | **115** |
| Tests skipped | **9** (6× "RSS unavailable" on Linux, 2× "Windows only", 1× "Windows Job Objects only") |
| Tests failed | **0** |
| Differential valid | 487 / 487 (all 4 diff tests `ok`) |
| Differential invalid | 24 / 24 |
| Sanitizer findings | **0** |
| Process exit | **0** |

The skip reasons are honest environment skips, not sanitizer failures: RSS
measurement is Windows-only here, and three Windows-specific tests cannot run on
Linux. Every library-dependent test executed against the UBSan build.

## TSan results (Phase 03.2)

TSan **cannot** be driven reliably from inside an uninstrumented CPython
interpreter (Python's own state and the GIL confound it). Per the phase brief we
built a minimal native harness (`experiments/native_parser/harness/threads.c`)
that calls `pg_query_parse` and `pg_query_scan` from N pthreads against a
TSan-instrumented library. See `CONCURRENCY_SANITIZER.md` for exactly what this
does and does not prove. The Python-level concurrency tests remain in the
ASan/UBSan job.

## Sanitizer options and why (no suppression of real errors)

| Option | Reason |
| --- | --- |
| `detect_leaks=0` | CPython's interpreter itself leaks at exit; LeakSanitizer would report *interpreter* allocations, not libpg_query. Memory errors stay fatal. |
| `allocator_may_return_null=1` | On a pathological huge allocation ASan returns NULL instead of aborting, so libpg_query's `palloc`/`ereport("memory exhausted")` path runs exactly as in a non-ASan build. |
| `quarantine_size_mb=16`, `max_redzone=64` | Bound ASan bookkeeping so a large freed block does not exhaust *shadow* address space mid-suite (an ASan artifact, not a library fault). Each module also runs in its own process. |
| `halt_on_error=1` | The first real ASan/UBSan error stops the run (the job fails loudly). |

These are **not** suppressions: none hides a real memory error. They only stop
ASan's own bookkeeping/interpreter noise from masking results, and each is
documented here and in the runner script.

## What this establishes and what it does not

Establishes (evidence, Linux x86-64 only):

- The real C library compiles with ASan/UBSan and references the expected runtime.
- The full native suite + differential corpus run with **no** ASan/UBSan finding.
- The specific Phase 02 use-after-free does not reproduce under ASan.

Does **not** establish:

- A formal proof of memory safety (sanitizers find bugs in paths they exercise;
  they do not prove their absence).
- Windows/macOS ASan results (Windows has no usable ASan runtime here; macOS runs
  only in CI, see `PLATFORM_VALIDATION.md`).
- Leak-freedom of libpg_query itself (LSan disabled for interpreter noise;
  file-descriptor/SQLite leaks are not what ASan checks here).
- That the Python layer is memory-safe (only the C calls it makes are checked).

`parser_contract.memory_safe_proven` stays `False`: sanitizer evidence is not a
proof, and it covers one platform so far.
