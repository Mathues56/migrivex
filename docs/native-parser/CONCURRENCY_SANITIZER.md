# Native Parser — Concurrency under Sanitizer (Phase 03.1)

Phase 03 gathered concurrency *evidence* on Windows (8 threads × 20 parses, 0
mismatches). Phase 03.1 adds a **ThreadSanitizer** run of the actual C library on
Linux. This document states precisely what was run and what it can and cannot
prove.

## Why a separate C harness (not the Python tests)

TSan detects data races by instrumenting *all* code that participates in a race.
Driving a TSan-instrumented library from an **uninstrumented CPython** process is
unreliable: TSan aborts on `dlopen` of a TSan lib into a non-TSan process, and
Python's own threading/GIL would itself be reported. So:

- **ASan/UBSan jobs** run the real Python suite, including
  `tests/test_native_parser_concurrency.py` (in-process multi-thread parse/scan/
  fingerprint, and the supervised worker under concurrent callers). This checks
  the Python layer + the C calls with memory/UB instrumentation.
- **The TSan job** runs `experiments/native_parser/harness/threads.c`
  (`scripts/native-parser/run_tsan_harness.sh`), a minimal C program that calls
  `pg_query_parse` and `pg_query_scan` from N pthreads against a TSan-instrumented
  library. This checks the **C library** for data races under real concurrency.

## What the TSan harness does

Each thread loops over a mix of statements (valid DDL/DML/CTE/Unicode and one
invalid statement), calling `pg_query_parse` + `pg_query_free_parse_result` and
`pg_query_scan` + `pg_query_free_scan_result`. This exercises libpg_query's
thread-local parse state (`pg_query_init`, per-thread memory contexts). Any shared
mutable state not properly thread-local would show as a TSan race.

Run (Linux x86-64, clang 18, Docker Ubuntu 24.04 with `--security-opt
seccomp=unconfined` — see note):

| Threads | Iterations | Failures | TSan races | Exit |
| --- | --- | --- | --- | --- |
| 8 | 50 | 0 | **0** | 0 |
| 12 | 200 | 0 | **0** | 0 |

## Proof the harness uses the instrumented library (Phase 03.2, blocker A)

A "0 races" result is meaningless unless the harness provably calls the
TSan-instrumented `libpg_query` and TSan is actually watching. All four were
verified against the built artifacts:

| Claim | Evidence (reproducible) |
| --- | --- |
| Binary links the TSan library | `readelf -d threads.tsan` → `NEEDED … libpg_query.tsan.linux-x86_64.so`; `RUNPATH` to that dir |
| Loader resolves to it at runtime | `ldd threads.tsan` → `…/libpg_query.tsan.linux-x86_64.so (0x…)` |
| It calls real API functions | `nm -D threads.tsan` → `U pg_query_parse`, `U pg_query_scan`, `U pg_query_free_*`; the TSan lib defines `T pg_query_parse` at the same symbol |
| The library is TSan-instrumented | `nm -D libpg_query.tsan…so \| grep -c __tsan_` → **23** |
| TSan catches a real race | positive control (deliberate unsynchronised `shared++`) → `WARNING: ThreadSanitizer: data race`, exit **66** |

Because the positive control reports a race and exits 66, the harness's clean
`exit=0` means TSan observed the libpg_query threads and found no race — not that
TSan was inert. Harness SHA-256 and library SHA-256 are printed in the run log
(`experiments/native_parser/build/instrumented/`).

## Container requirement (documented limitation)

TSan calls `personality(ADDR_NO_RANDOMIZE)` at startup; Docker's default seccomp
profile blocks it (`CHECK failed: tsan_platform_linux.cpp:282`). Running the
container with `--security-opt seccomp=unconfined` allows it. On GitHub-hosted
runners (no container, ASLR differs) TSan runs natively; this is a local-Docker
constraint, not a library property. It does **not** weaken the race detection: the
harness truly ran under TSan and reported nothing.

## What this proves

- On Linux x86-64, concurrent `pg_query_parse`/`pg_query_scan` from up to 12
  threads produce **no TSan data-race report** on libpg_query 17-6.2.5.
- The Phase 03 thread-local design holds under a race detector, not just under
  output-comparison stress.

## What this does NOT prove

- The **Python layer** is race-free. The ctypes binding, the `ConcurrencyLimiter`,
  and the supervisor's locking are exercised by the Python concurrency tests under
  ASan (which do not detect races) and by output-comparison stress (which catches
  contamination but not every interleaving). TSan does not instrument CPython here.
- Portability: one library build, one platform, one allocator. A different build
  could differ.
- Absence of a race in code paths the harness did not execute (e.g. PL/pgSQL
  parsing, summary mode).

Therefore `parser_contract.concurrent_safe_proven` stays `False`. The safest
deployment for a long-lived host remains a **single supervised worker** (naturally
serialised) or `ConcurrencyLimiter(max_concurrent=1)` in-process.
