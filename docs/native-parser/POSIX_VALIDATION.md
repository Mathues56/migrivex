# Native Parser — POSIX Validation (Phase 03.1)

The Phase 03 worker/supervisor code was written and unit-tested on Windows, with
the POSIX paths guarded but never *executed*. Phase 03.1 runs them on real Linux
(Docker Ubuntu 24.04, WSL2 kernel, x86-64) and defines macOS CI jobs.

## What was executed on real Linux

The full native test suite ran under the supervised-worker tests
(`test_native_parser_worker`, `test_native_parser_recovery`,
`test_native_parser_concurrency`, `test_native_parser_resources`) against an
instrumented library. These exercise the actual POSIX code paths:

| Behaviour | Test | POSIX path exercised |
| --- | --- | --- |
| Subprocess creation | `test_start_and_operations` | `subprocess.Popen(shell=False)`, pipes |
| Graceful shutdown | `test_shutdown_stops_process` | `shutdown` op → `wait()` → no orphan |
| Forced kill | `test_timeout_kills_hung_worker` | `_kill()` → `SIGKILL` via `kill()` |
| Request timeout | `test_timeout_kills_hung_worker` | reader-thread deadline |
| Unexpected EOF | recovery suite | `readline()` empty → `WorkerError` |
| Killed worker | `test_recovers_after_kill` | `os.kill(pid, SIGTERM)` → restart |
| No orphans | `test_no_orphan_after_kill_and_restart` | `os.kill(pid, 0)` probe |
| Restart budget | `test_restart_limit_is_honoured` | bounded restart |
| Pipe protocol | worker/concurrency suites | framed JSON over stdin/stdout |
| POSIX rlimits | `PosixLimitTests`, `PosixLimitWiringTests`, `RlimitAsContainmentTests` | `setrlimit` in *child*; E2E containment |

All pass on Linux x86-64 under ASan and UBSan (see `SANITIZER_VALIDATION.md`).
The `PosixLimitTests` were reworked in Phase 03.1 to apply `RLIMIT_AS` in a
**disposable child**, because lowering it in-process is irreversible and fatal
under a sanitizer — itself a real defect the Linux run surfaced.

### `RLIMIT_AS` end-to-end containment (Phase 03.2)

`RlimitAsContainmentTests.test_rlimit_as_contains_heavy_parse_end_to_end` runs on
Linux with the **non-sanitized** library (a small `RLIMIT_AS` is incompatible
with sanitizer shadow space, and the test skips under a sanitizer, honestly). It
drives real supervised workers: a small parse succeeds under a 120 MiB
address-space cap, a ~1 MB wide SELECT exhausts the cap, libpg_query's `palloc`
fails and `proc_exit` terminates the worker, the supervisor surfaces a
`WorkerError` (never a completed result), the next request restarts a fresh worker
and succeeds, and no orphan remains. Passes on Linux; skips on Windows.

## Signals

`test_recovers_after_kill` and `test_no_orphan_after_kill_and_restart` send
`SIGTERM` with `os.kill` and assert the supervisor detects the death and
restarts, and that the old pid is gone. `_pid_alive` uses `os.kill(pid, 0)` on
POSIX. These ran on Linux.

## Paths with spaces / Unicode

The container checkout path is plain ASCII, so Unicode paths were **not**
executed as a live case. The code uses `pathlib.Path` and `sys.executable`
throughout (no shell string building), and `shell=False` everywhere. A Unicode
path is exercised by construction, not by a dedicated Linux test — recorded as a
gap, not a claim.

## Temp files and descriptors

The supervisor closes pipes on shutdown/kill (`_close_pipes`) and the worker's
stderr is `DEVNULL`. The Linux run surfaced a `ResourceWarning: unclosed file`
for the old worker's pipes during restart (cosmetic — the process is dead), noted
as a minor cleanup, not a correctness failure. No descriptor-exhaustion test was
run; `RLIMIT_NOFILE` behaviour is **not validated**.

## macOS

macOS POSIX paths are the same code (no `os.name == "nt"` branch except the Job
Object). The macOS CI jobs run the same suite; they were not executable on this
Windows host. macOS is **defined in CI, not validated locally**.

## Not covered

- File permission edge cases (read-only temp dir, no-exec mount) — not tested.
- `RLIMIT_NOFILE` / descriptor limits — not tested.
- Unicode/spaces workspace path — not tested live (code-safe by construction).
- macOS timeout semantics — CI only.
