# Native Parser — Phase 03 Report

**MIGRIVEX | NATIVE PARSER | PHASE 03 — SAFETY & RELIABILITY**

## Implementation status

Complete. Safety infrastructure built on the Phase 02 foundation: crash
isolation, a strict worker protocol, platform resource controls, bounded
concurrency, a memory-safety defect found and fixed, a scanner optimization, and
fuzzing/recovery tests. Engines, CLI, MCP, `pyproject.toml`, and version are
unchanged.

## Phase 02 audit — defects discovered and fixed

| # | Defect | Severity | Fix | Test |
| --- | --- | --- | --- | --- |
| 1 | **Use-after-free**: `parse_raw`/`scan_raw` returned `error.contents` (lazy view) after `pg_query_free_*_result` freed it. Reproduced as a **segfault (exit 139)** under allocator churn. | high | Snapshot `PgQueryError` into `NativeErrorInfo` before free | `test_native_parser_memory.py::test_error_snapshot_survives_allocator_churn` |
| 2 | **Unbounded scan copy**: `scan_raw` copied `pbuf.len` (untrusted `size_t`) with no cap | medium | `max_bytes` bound → `NativeOutputLimitError` | scan bounds covered; `max_scan_bytes` in limits |
| 3 | **Restart budget ignored**: supervisor restarted a dead worker unconditionally, ignoring `max_restarts` — infinite respawn of a crashing worker | medium | restart counts against budget in the down-branch; raises `WorkerError` | `test_native_parser_recovery.py::test_restart_limit_is_honoured` |
| 4 | **Scanner hotspot**: `_enum_name_by_number` rebuilt a dict every token (~49 µs/call) | low (perf) | per-enum cached map (~0.5 µs/call) | `test_native_parser_scanner.py` |

All four are fixed with regression tests. None of the existing tests were
weakened.

## Execution architecture

**Decision:** expose both models; default to isolated for long-lived hosts.

- `InProcessExecutor`: ~0.034 ms/parse. No isolation.
- `IsolatedExecutor`: supervised worker subprocess, ~2.0 ms/parse warm. Crash-contained.

Benchmarked (median, this machine):

| Path | p50 | Notes |
| --- | --- | --- |
| In-process parse | 0.034 ms | no isolation |
| Isolated parse (warm) | 2.003 ms | ~59× overhead (pipe RTT) |
| Isolated cold start | 0.7 s (first spawn) / ~7 ms (warm OS cache) | recorded both |

Justification: subprocess-per-request (model B) was rejected on latency (a cold
spawn per parse). A pool (model D) is deferred to Phase 04+. The data supports a
persistent worker (model C), used behind `IsolatedExecutor`.

## Process isolation

- Spawn: `sys.executable -u -m sql_toolkit.native_parser.native_worker`, `shell=False`, restricted env allow-list, worker's own package root added to `PYTHONPATH` so it imports regardless of the parent's environment.
- Windows: Job Object with memory cap + `KILL_ON_JOB_CLOSE` (verified applied).
- Linux/macOS: `apply_posix_limits` lowers `RLIMIT_AS`/`RLIMIT_CPU` in the child (not exercised on this Windows host).

## Worker protocol

JSON one-object-per-line. Version `1`, UUID identity, operation allow-list
(`parse_json`, `parse_ast`, `scan`, `split`, `fingerprint`, `is_utility`, `ping`,
`shutdown`), 8 MiB message cap, strict UTF-8/type/framing validation, structured
errors separated from results. No pickle/eval. SQL is data, never an instruction.

## Crash recovery

Kill → detect (poll/EOF) → restart within `max_restarts` → retry once → else
`WorkerError`. No fake results, no pglast fallback, no orphans (job kill-on-close
+ explicit kill + pid-alive tests). Timeout kills a hung worker.

## Memory ownership

Every `pg_query_*` result freed in `finally`; error fields copied out first; scan
bounded before copy. No libpg_query pointer escapes into Python.

## Native memory verification

- Tools available here: **MSVC `cl.exe` only**. **No x64 AddressSanitizer
  runtime, no Valgrind, no GCC/Clang.**
- Therefore **no instrumented build was run**. Recorded as a limitation, not
  glossed.
- Verification done: the UAF regression test (allocator churn), repeated-op RSS
  checks (parse/invalid/scan/fingerprint/ast-build-failure), Python memory via
  tracemalloc measured separately from process RSS.

## Sanitizer results

None. No sanitizer is runnable on this machine. See `MEMORY_SAFETY.md`.

## Resource controls

| Limit | Windows | Linux | macOS |
| --- | --- | --- | --- |
| Memory (hard) | Job Object `PROCESS_MEMORY` (verified) | `RLIMIT_AS` | soft |
| CPU | soft (job rate) | hard `RLIMIT_CPU` | soft |
| Processes | not enabled (races with assignment) | soft `RLIMIT_NPROC` | unsupported |
| Kill on parent exit | hard (`KILL_ON_JOB_CLOSE`) | no auto | no auto |

**Hard limits enforced:** `max_input_bytes` (pre-call), `max_output_bytes`,
`max_scan_bytes` (pre-copy), `max_nodes`, `max_depth` (build-time), worker memory
(Job Object, Windows).
**Soft limits:** CPU rate, POSIX process count.
**Unsupported here:** per-call absolute native memory bound (in-process), macOS
enforcement (untested).

## Platform validation

- **Windows:** validated (this host).
- **Linux:** **not validated** — no Linux host. POSIX code paths written and
  unit-guarded but not executed.
- **macOS:** **not validated** — no macOS host.

## Concurrency

Tested: 8 threads concurrent parse (0 mismatches), 6 threads mixed parse/scan/
fingerprint with interleaved invalid (0 mismatches), worker serialisation (80
replies, 0 errors). Evidence only; `concurrent_safe_proven` stays `False`.

## Fuzzing

Deterministic corpus (seed 20231205): truncations, byte mutations, deep nesting,
100 KB literals, 5000-char identifiers, dollar-quoting, 500 statements, NUL.
**No process crash; no unexpected exception type.** All outcomes were parse or
typed rejection.

## Failure injection

Killed worker, hung worker (timeout), malformed reply, wrong id, missing library,
missing symbol (library with bogus path), restart-limit exhaustion — all surfaced
structured errors; none produced a fake result.

## Scanner

- Original: enum lookup rebuilt per token (~57 µs each).
- Optimized: cached per enum (~0.6 µs each, **~94×** on the lookup; end-to-end
  decode ~7.8× faster on the benchmark statement).
- Correctness: `test_matches_pglast` still passes; differential corpus 487/487
  unchanged.
- The initial scanner benchmark understated the gain (~1.07×) because it cleared
  the cache once per decode instead of once per token; it was corrected in the
  directed audit (defect 7 below).

## Differential corpus (unchanged)

511 cases; **487/487 valid byte-identical and structurally matched; 24/24 invalid
rejected with cursor parity; 0 unresolved.**

## Tests

- New Phase 03 files: 8 (`test_native_parser_{protocol,worker,memory,recovery,resources,concurrency,robustness,scanner}.py`).
- New Phase 03 tests: **60**.
- **Total unit tests: 2432** (2372 + 60).
- **Skipped: 1** with the library (POSIX-only on Windows); **61** without the
  library (every library-dependent test skips, never silently passes).

## Gate

| Check | Result |
| --- | --- |
| compileall | clean |
| Ruff (audit venv) | clean |
| New native tests | 119 (1 skip) |
| Full suite | 2432 (1 skip w/ lib; 61 w/o) |
| Differential corpus | 487/487, 0 unresolved |
| Selftests | 103 |
| MCP | 12 tools, 63 checks |
| Bandit | gate exit 0 (3 reviewed native_parser findings) |
| pip check | clean |
| Docs validator | 146 files, 0 problems |
| License validator | 0 problems |
| git diff --check | clean |

## License provenance

Unchanged from Phase 02 (`LICENSE_PROVENANCE.md`). No GPL code copied or linked.
pglast remains the production dependency; the licensing question is **not**
declared resolved; v0.3.0 publication stays blocked.

## Known limitations

- Memory safety **not proven**; no sanitizer run (unavailable here).
- Concurrency **not proven**, only observed.
- Linux and macOS **not validated** on real hosts.
- Isolated path adds ~59× latency vs in-process.
- `scan` decode is still pure Python (~0.9 ms/3 statements).

## Modified files

- New modules: `worker_protocol.py`, `native_worker.py`, `worker_supervisor.py`, `resource_controller.py`, `concurrency.py`, `execution_model.py`.
- Edited: `native_loader.py` (UAF fix, scan bound, `NativeErrorInfo`), `parser.py` (error snapshot, scan cap), `limits.py` (`max_scan_bytes`), `scanner.py` (enum cache), `parser_contract.py` (new claims), `__init__.py` (docstring).
- New tests: 8 files. New docs: 9 (`SAFETY_ARCHITECTURE`, `THREAT_MODEL`, `MEMORY_SAFETY`, `CONCURRENCY`, `WORKER_PROTOCOL`, `SCANNER_OPTIMIZATION`, `FAILURE_RECOVERY`, `PHASE_03_REPORT`, updated `RESOURCE_LIMITS`/`ROADMAP`).
- Edited: `scripts/bench_native_parser.py`, `scripts/check_bandit.py` (3 reviewed entries).
- **Engines, CLI, MCP, migrations, pyproject, version: unchanged.**

## Remaining blockers (for engine integration)

1. Memory-safety evidence under ASan/UBSan/Valgrind on a capable host.
2. Linux/macOS validation on real hosts.
3. Concurrency validated under a sanitizer.
4. Real resource ceiling validated under stress (job cap applied, but not proven
   to contain a runaway parse that stays under the cap).
5. Faster scan decoder (compiled) if scan volume grows.

## Directed audit — additional defects found and fixed

A second directed audit after the first pass re-examined ownership, exception
paths, limits, and concurrency against the running code, then a third pass
focused on resource-ceiling containment. Five further defects/gaps were
confirmed with new evidence and fixed with regression tests.

| # | Defect | Severity | Evidence | Fix | Test |
| --- | --- | --- | --- | --- | --- |
| 5 | **Dead POSIX resource config**: `SupervisorConfig.address_space_bytes` / `cpu_seconds` were accepted but never applied anywhere — a configured limit was silently ignored on Linux/macOS. | medium (silent no-op) | `grep` showed the fields were only read in the Windows branch; `apply_posix_limits` was called by no production path. | Supervisor passes limits to the child by env; `native_worker._apply_child_limits` lowers `RLIMIT_AS`/`RLIMIT_CPU` before parsing. (A first `preexec_fn` attempt was replaced — it is unsafe in a threaded parent and Ruff PLW1509 flagged it.) | `test_native_parser_resources.py::PosixLimitWiringTests` |
| 6 | **Untyped Unicode error**: a lone surrogate in the SQL made `str.encode("utf-8")` raise raw `UnicodeEncodeError`, outside the `NativeParserError` hierarchy, from all six public methods. | low (contract breach) | Probe: every method raised `UnicodeEncodeError`, not `NativeParserError`. | `parser._encode_sql` translates it to `NativeInputError` (a `NativeParserError`). | `test_native_parser_limits.py::InvalidUnicodeTests` |
| 7 | **Flaky scanner perf test**: the "uncached" baseline cleared the enum cache once per *decode* (two lookups), not once per *token* (the real Phase 02 cost), so cached and uncached differed by ~15% and the assertion flipped under full-suite load. | low (test defect) | Full-suite run failed once (`0.607ms not < 0.521ms`); isolated runs passed. | Test and benchmark now emulate Phase 02 by rebuilding per lookup; the property measured (lookup cost) is ~94× better and immune to scheduling noise. | corrected `test_enum_lookup_cache_is_materially_faster` |
| 8 | **Escaping ProtocolError**: `WorkerHandle.request` called `decode_reply` unguarded, so a malformed/empty/id-mismatched reply raised a raw `ProtocolError` that escaped the supervisor — a caller catching the documented `WorkerError` missed it. | medium (contract breach) | A flaky OOM run produced an empty line; `json.loads(b"")` → `JSONDecodeError` → `ProtocolError` propagated out of `request()`. | Catch `ProtocolError`, kill the suspect worker, raise `WorkerError`. | `test_native_parser_recovery.py::test_supervisor_translates_malformed_reply_to_worker_error` |
| 9 | **Containment unproven**: the docs claimed the Job Object memory cap was a hard limit but only tested that it was *applied*, not that it *contains* a runaway parse. | gap (evidence) | A ~1 MB wide-column parse under a 30 MiB cap was never tested end-to-end. | Verified: over-cap parse fails in the allocator (typed `NativeParseError`) or times out (`WorkerError`); never a completed result. Documented the commit-time semantics. | `test_native_parser_resources.py::test_over_cap_parse_is_contained_not_completed` |

None of the nine defects altered parse output; the differential corpus stayed
487/487 with 0 unresolved after every fix. Verified re-examinations that found
**no** defect: ctypes struct layout vs `pg_query.h` (field-for-field match);
NUL-byte handling (identical silent truncation to pglast — parity, not a bug);
AST depth counting (parens collapse in the AST so do not add depth; deep
subqueries are counted correctly); extreme nesting (20 000+ parens returns
"memory exhausted" as a typed `NativeParseError`, no C crash).

## Final gate after this audit

| Check | Result |
| --- | --- |
| Ruff (audit venv) | clean |
| Native tests | 124 (1 skip) |
| Full suite | **2437** (1 skip with library) |
| Differential corpus | 487/487, 0 unresolved |
| Bandit | gate exit 0 (reviewed findings only) |
| Docs validator | 147 files, 0 problems |
| License validator | 0 problems |
| compileall | clean |
| pip check | clean |
| git diff --check | clean |

## Decisions

- Production parser changed: **No.**
- Engines modified: **No.**
- SQL executed: **No.**
- Database modified: **No.**
- Git commit: **No.**
- Git push: **No.**
- Release published: **No.**

**Decision: CONDITIONAL GO** for Phase 04 (Engine Integration).

The foundation is materially safer than Phase 02: a real UAF is fixed, crashes
are isolated, the protocol is strict, and resources are bounded with honest
per-OS labels. But engine integration should not begin until memory safety has
sanitizer-backed evidence and Linux/macOS are validated on real hosts — these are
the relevant risks named in the phase brief, and they are **not yet** sufficiently
treated.

**Next phase:** Native Parser Engine Integration. Not started; awaiting
authorisation.
