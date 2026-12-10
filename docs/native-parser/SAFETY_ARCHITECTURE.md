# Native Parser — Safety Architecture (Phase 03)

> **Status:** safety infrastructure for an experimental parser. `pglast` is still
> the production parser; the engines are unmodified. This document describes what
> is enforced, what is only observed, and what remains open.

## The problem Phase 03 addresses

libpg_query is C. A memory error in it (or in a mis-declared ABI struct) can
segfault the host process. Phase 02's binding had exactly such a defect: it
returned `error.contents`, a lazy ctypes view, **after** freeing the result — a
use-after-free that reproduced as a segfault under allocator churn (Phase 03 fix,
`tests/test_native_parser_memory.py`).

Two layers of defence are now in place:

1. **Correct binding** — errors are snapshotted into a Python object before the
   struct is freed; scan/output sizes are bounded before copying.
2. **Process isolation** — the *isolated* executor runs parsing in a supervised
   worker subprocess. A native crash kills the worker, not the caller; the
   supervisor restarts it and reports an error rather than a fake result.

## Execution architectures considered

| Model | Latency | Recovery after native crash | Complexity | Chosen |
| --- | --- | --- | --- | --- |
| A. In-process direct | fastest (0.03 ms) | none — crash kills caller | lowest | for batch/tests |
| B. New subprocess per request | ~0.5–1.2 s cold | full | low | rejected (latency) |
| C. Persistent supervised worker | ~2 ms warm | full (restart) | medium | **default for long-lived hosts** |
| D. Bounded worker pool | ~2 ms, parallel | full | high | future (see ROADMAP) |

Benchmarked (see `BENCHMARK_RESULTS.json`): in-process ~0.03 ms; isolated warm
~2 ms (≈60× overhead, the cost of a pipe round-trip). Cold worker start was
measured at both ~7 ms (warm OS cache) and ~0.5 s (first spawn); the spread is
recorded honestly.

**Decision:** expose both via `execution_model.py`:

- `InProcessExecutor` — fastest, no isolation. Use where the process is
  disposable (CI, one-shot CLI).
- `IsolatedExecutor` — supervised worker. Use for a long-lived host (MCP server)
  where an unexpected native crash must not take down the session.

This is a *choice at the call site*, not a hidden default; nothing falls back to
pglast.

## Module responsibilities

| Module | Responsibility |
| --- | --- |
| `worker_protocol.py` | Framing, versioning, allow-list, strict typing. |
| `native_worker.py` | Subprocess main loop; stdout is protocol-only. |
| `worker_supervisor.py` | Spawn/kill, timeouts, restart budget, no orphans. |
| `resource_controller.py` | Per-OS memory/CPU/process controls, honestly labelled. |
| `concurrency.py` | Bounded entry and backpressure. |
| `execution_model.py` | In-process vs isolated, with stats. |

POSIX resource limits (`address_space_bytes`, `cpu_seconds`) are carried to the
child by environment and applied at worker startup in
`native_worker._apply_child_limits` — a directed-audit fix, because they were
previously accepted but never applied (a silent no-op).

Deliberately **not** created: `scanner_decoder.py` (the scanner fix lived in the
existing `scanner.py` — REUSE over NEW) and `recovery_policy.py` (recovery is a
policy already expressed by `SupervisorConfig.max_restarts`; a separate module
would add indirection without a distinct responsibility).

## What is guaranteed vs observed

| Property | Status | Evidence |
| --- | --- | --- |
| Use-after-free in error path fixed | **guaranteed** | regression test under allocator churn |
| Scan output bounded before copy | **guaranteed** | `scan_raw(max_bytes=...)` |
| Native crash contained (isolated) | **guaranteed** | kill/restart tests |
| No orphan workers | **guaranteed** | pid-alive check after shutdown/kill |
| Restart budget honoured | **guaranteed** | `max_restarts=0` raises |
| Concurrent in-process calls correct | **observed** (this build) | 8-thread stress, 0 mismatches |
| Memory safety overall | **not proven** | see MEMORY_SAFETY.md |

## Threat model summary

See `THREAT_MODEL.md`. In short: SQL is untrusted data; the protocol rejects
arbitrary commands; the child gets a minimal environment; no downloads; no shell.
