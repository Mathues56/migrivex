# Native Parser — Failure Recovery (Phase 03)

How the isolated executor behaves when the worker misbehaves. Every behaviour
below has a test in `tests/test_native_parser_recovery.py`.

## Lifecycle states

```
        start()
  ───────────────▶ RUNNING ────request───▶ OK
                      │  ▲
          crash/EOF/  │  │ restart (≤ max_restarts)
          timeout     ▼  │
                    DOWN ───── budget exhausted ──▶ WorkerError (to caller)
```

## Behaviours

| Situation | Detection | Response | Test |
| --- | --- | --- | --- |
| Worker killed (SIGTERM/segfault) | `poll()` non-None / EOF | restart, retry once; else `WorkerError` | `test_recovers_after_kill` |
| Worker never answers ping | startup timeout | `WorkerUnavailable`; process killed | `test_startup_timeout_enforced` |
| Request exceeds timeout | read deadline | kill worker, `WorkerError` | `test_timeout_kills_hung_worker` |
| Malformed reply | `decode_reply` raises | `WorkerError` (worker killed) | `test_supervisor_translates_malformed_reply_to_worker_error` |
| Reply id mismatch | id compare | `ProtocolError` | `test_wrong_id_rejected` |
| Library missing | child exits on startup | `WorkerUnavailable` | `test_worker_start_failure_is_unavailable` |
| Restart budget exhausted | counter ≥ max | `WorkerError`, **no fake result** | `test_restart_limit_is_honoured` |
| Orphan after restart | old pid check | none (old process is dead) | `test_no_orphan_after_kill_and_restart` |

## The restart budget (a Phase 03 bug fix)

Phase 02's supervisor restarted a dead worker *unconditionally* in the "not
alive" branch, ignoring `max_restarts`. That meant a permanently-crashing worker
would be respawned forever on every request — a silent infinite loop with no
honest failure.

Phase 03 makes restart count against the budget, including the down-branch:

```python
if not self._worker.alive:
    if self._restarts >= self._config.max_restarts:
        raise WorkerError("worker is down and restart budget is exhausted")
    self._restarts += 1
    self._restart()
```

With `max_restarts=0`, a crash now propagates `WorkerError` immediately. This is
the contract: **a failure is reported, never masked**.

## No fake results, no fallback

- A dead worker never yields a result. There is no pglast fallback.
- An error reply is raised as an exception, never returned as data.
- If the supervisor cannot restart within budget, the caller sees the error.

## Malformed-reply translation (Phase 03 audit defect #8)

`WorkerHandle.request` used to call `decode_reply` unguarded, so a malformed,
empty, or id-mismatched reply raised a raw `ProtocolError` that **escaped the
supervisor** — a caller catching `WorkerError` (the documented contract) missed
it. It now catches `ProtocolError`, kills the suspect worker, and raises
`WorkerError`. Covered by
`test_native_parser_recovery.py::test_supervisor_translates_malformed_reply_to_worker_error`
(no live worker needed; a fake process returns an invalid line).

## Orphans

- Windows: the worker is in a Job Object with `KILL_ON_JOB_CLOSE`; closing the
  job (on shutdown or kill) reaps the child.
- All platforms: shutdown sends `shutdown`, waits, then `kill()`; the pid is
  verified dead in `test_shutdown_stops_process`.
- A crash-restart leaves the old pid dead (verified).

## Timeouts are real

`_read_reply` reads on a background thread with a queue deadline, because a plain
blocking `readline()` on a hung worker would ignore the timeout. On expiry the
worker is killed, so a stuck child cannot block the caller indefinitely.
