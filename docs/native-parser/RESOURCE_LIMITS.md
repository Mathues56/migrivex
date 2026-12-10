# Native Parser — Resource Limits

Honest account of what the limits constrain, using five status words:

- **Hard** — enforced by the OS; exceeding it fails or kills.
- **Soft** — advisory / best-effort.
- **Observed** — measured, not enforced.
- **Unsupported** — not available on this platform.
- **Unknown** — cannot be measured reliably here.

## Per-call limits (in-process and worker)

| Limit | Enforced | Guarantees |
| --- | --- | --- |
| `max_input_bytes` | **before** the C call | An oversized input never reaches libpg_query. |
| `max_output_bytes` | **after** the call, on the copied JSON text | We do not keep an enormous string in Python. |
| `max_scan_bytes` | **before** copying the scan protobuf | We refuse an oversized/absurd scan length. |
| `max_nodes` | **during** typed-tree build | The Python tree cannot grow past N nodes. |
| `max_depth` | **during** typed-tree build | The Python tree cannot nest past D. |

Defaults (`limits.py`):

| Limit | Default |
| --- | --- |
| `max_input_bytes` | 8 MiB |
| `max_output_bytes` | 64 MiB |
| `max_scan_bytes` | 64 MiB |
| `max_nodes` | 2,000,000 |
| `max_depth` | 500 |

## Process-level controls (Phase 03, per OS)

These bound a *worker process*, not an in-process call. Reported by
`resource_controller.describe_controls()`.

| Control | Windows | Linux | macOS |
| --- | --- | --- | --- |
| Memory cap | **Hard** — Job Object `PROCESS_MEMORY` (verified applied) | **Hard** — `RLIMIT_AS` | **Soft** — `RLIMIT_AS` |
| CPU cap | **Soft** — Job CPU rate | **Hard** — `RLIMIT_CPU` | **Soft** — `RLIMIT_CPU` |
| Process cap | **Soft/Best-effort** — `ActiveProcessLimit` (see note) | **Soft** — `RLIMIT_NPROC` | Unsupported |
| Kill on parent exit | **Hard** — `KILL_ON_JOB_CLOSE` | process tree not auto-killed | not auto-killed |

### Phase 03.1 classification (what is *validated*, per platform)

Every status below says whether the limit was actually **executed and observed**,
not merely that a mechanism exists. Vocabulary: HARD_LIMIT_ENFORCED, SOFT_LIMIT,
OBSERVED_USAGE, UNSUPPORTED, UNKNOWN.

| Limit | Windows (local) | Linux (local Docker) | macOS (CI only) |
| --- | --- | --- | --- |
| Worker memory (`RLIMIT_AS` / Job) | HARD_LIMIT_ENFORCED (Job Object; over-cap parse → typed error, tested) | HARD_LIMIT_ENFORCED (Phase 03.2 E2E: over-cap parse contained, worker killed, supervisor recovers — see below) | UNKNOWN (not run locally) |
| Worker CPU (`RLIMIT_CPU`) | SOFT_LIMIT (Job rate) | SOFT_LIMIT (setrlimit applied in child; wall-clock kill not tested) | UNKNOWN |
| Process count | SOFT_LIMIT (`ActiveProcessLimit` disabled by default) | UNKNOWN (RLIMIT_NPROC not exercised) | UNSUPPORTED |
| Kill-on-parent-exit | HARD_LIMIT_ENFORCED (Job kill-on-close) | UNKNOWN (POSIX has no automatic tree kill; supervisor kills explicitly) | UNKNOWN |
| Input/output/node/depth caps | HARD_LIMIT_ENFORCED (in-band, platform-independent) | HARD_LIMIT_ENFORCED (ASan/UBSan run) | HARD_LIMIT_ENFORCED (by construction) |

### Linux `RLIMIT_AS` end-to-end containment (Phase 03.2, blocker D)

Proven on Linux x86-64 with the non-sanitized library
(`libpg_query.plain.linux-x86_64.so`), a 120 MiB `RLIMIT_AS`, and a ~1 MB wide
SELECT (~400k columns) as the heavy input. Reproducible test:
`tests/test_native_parser_resources.py::RlimitAsContainmentTests`.

Observed sequence:

1. Worker starts with the limit applied in the child (`_apply_child_limits`
   calls `setrlimit(RLIMIT_AS)`); a small `SELECT 1;` parses normally.
2. The heavy parse exhausts the address-space cap. libpg_query's `palloc` fails,
   `proc_exit` prints `Terminating process due to FATAL error` and the worker
   exits (status 1) **mid-reply**.
3. The supervisor rejects the truncated reply as `WorkerError` ("reply is not
   valid framed JSON") — a typed failure, **never a completed result**.
4. The next valid request restarts a new worker and succeeds; the old pid is dead
   (no orphan).

**Not claimed:** `RLIMIT_AS` bounds *virtual address space*, not physical RAM;
the worker dies rather than returning a partial parse, and the failure surfaces
as `WorkerError` (worker termination), not a graceful `NativeParseError`. The
containment guarantee is "no falsely-complete result + no orphan + recovery", not
"the parse is isolated to a soft error".

**Not tested:** `RLIMIT_CPU` wall-clock kill; `RLIMIT_NPROC`; macOS behaviour.
These remain SOFT/UNKNOWN.

A limit not exercised on a platform is **UNKNOWN**, never claimed as enforced.

**Note on Windows `ActiveProcessLimit`:** a limit of 1 races with job assignment
(the child can be charged against the limit) and was observed to kill the worker
on this build. It is therefore **not** enabled by default; memory cap +
`KILL_ON_JOB_CLOSE` are the meaningful controls, and orphans remain impossible
because closing the job kills the child.

## What the memory cap actually does (verified, blocker #4)

A Windows Job `PROCESS_MEMORY` limit is enforced at commit time: when the worker
tries to commit past the cap, the allocation **fails** rather than the process
being force-killed. In practice a parse that would exceed the cap surfaces as a
typed `NativeParseError` ("out of memory") — libpg_query's `ereport` on failed
allocation — or, if the worker is wedged mid-allocation, a request timeout that
kills and restarts it (`WorkerError`). Either way the caller receives an error,
**never a falsely-complete result**.

Evidence: `test_native_parser_resources.py::test_over_cap_parse_is_contained_not_completed`
runs a ~1 MB wide column list under a 30 MiB cap and asserts the request raises
(`NativeParserError` or `WorkerError`) instead of returning JSON. This closes the
"job cap applied, but does it contain a runaway parse?" gap. It is still not a
*proof* for every pathological input (a C loop that only touches already-committed
pages is bounded by the request timeout, not the memory cap) — see
`MEMORY_SAFETY.md`.

## What is NOT guaranteed

- **No per-call limit is an absolute memory/CPU bound during native execution.**
  Output/node/depth limits run *after* `pg_query_parse` produced the JSON in C
  memory.
- The *in-process* executor has **no** memory cap; a runaway parse is bounded
  only by the C library and the OS. Use the isolated worker for a real cap.
- `KILL_ON_JOB_CLOSE` prevents orphans but does not cap CPU wall-time.

## Observed usage

- Python memory per typed tree (~4-column table): ~6 KB (tracemalloc).
- Process RSS is measured separately in `test_native_parser_memory.py` and
  checked for gross growth across thousands of calls.

## Where the limits are checked

| Code | Location |
| --- | --- |
| input size | `parser.py` at the top of every public method |
| output size | `parser.parse_sql_json` after `parse_raw` |
| scan size | `native_loader.scan_raw(max_bytes=...)` |
| nodes | `ast_builder._Builder._tick` |
| depth | `ast_builder._Builder._convert` |
| process memory | `worker_supervisor._apply_os_limits` (Job Object) |
| POSIX address/CPU | `worker_supervisor.start` passes env → `native_worker._apply_child_limits` calls `resource_controller.apply_posix_limits` |

## POSIX limit wiring (Phase 03 audit fix)

`SupervisorConfig.address_space_bytes` and `SupervisorConfig.cpu_seconds` were
originally accepted but **never applied** — a silent no-op on Linux/macOS. A
configured limit was therefore ignored. The supervisor now passes them to the
child by environment (`MIGRIVEX_WORKER_ADDRESS_SPACE_BYTES`,
`MIGRIVEX_WORKER_CPU_SECONDS`) and the worker lowers `RLIMIT_AS`/`RLIMIT_CPU`
at startup, before loading the library. (An earlier attempt used `preexec_fn`,
which is unsafe in a threaded parent and was replaced.) These are still
*unverified on a real POSIX host* — only the wiring is tested here.

## Truthfulness

`tests/test_native_parser_limits.py` asserts the "absolute memory/CPU bound"
caveat stays in the module docstring, and `tests/test_native_parser_resources.py`
asserts no control reports **Hard** without naming a real mechanism.
