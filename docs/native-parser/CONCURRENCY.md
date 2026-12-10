# Native Parser — Concurrency (Phase 03)

> Evidence gathered on one build/platform, not a guarantee. See the caveats at the
> end.

## The question

It is tempting to assume "ctypes holds the GIL, so calls are serialised and
therefore safe". That is wrong: ctypes **releases the GIL** around a C call, so
concurrent Python threads can enter libpg_query simultaneously. Whether that is
safe depends on the library, not on Python.

## What libpg_query does

From `pg_query.c` (read, not assumed): the library keeps its parse state in
**thread-local** storage (`__thread sig_atomic_t pg_query_initialized`,
thread-local memory contexts created in `pg_query_init`). That is the design that
makes concurrent calls from different threads safe, provided each thread gets its
own top memory context — which `pg_query_init` establishes per thread.

## What was measured (this Windows/MSVC build)

| Test | Threads × iterations | Result |
| --- | --- | --- |
| Concurrent parse, 20 statements each | 8 threads × 20 | 0 mismatches, 0 errors |
| Mixed parse + scan + fingerprint, interleaved invalid SQL | 6 threads × 15 | 0 mismatches, 0 errors |
| Worker request serialisation | 4 threads × 20 via one supervisor | 80 replies, 0 errors |

Each thread's output was compared byte-for-byte to a single-threaded reference, so
this also rules out **cross-request contamination** (one request's result leaking
into another).

## Guarantees provided by the code

- `ConcurrencyLimiter` bounds how many native calls run at once, if a caller
  wants to be conservative (e.g. cap at 1 to serialise).
- `BoundedExecutor` rejects work under backpressure instead of growing a queue
  without limit.
- The supervisor serialises all requests to its single worker with a lock, so
  replies can never be mixed even if the caller is multithreaded.

## Caveats — what this does NOT establish

- **This is one build on one OS.** A different libpg_query build, a different
  allocator, or a platform with a different thread-local implementation could
  behave differently.
- Passing stress tests is **not** a proof. The contract keeps
  `concurrent_safe_proven = False`.
- The safest deployment for a long-lived host is a **single worker** (naturally
  serialised) or `ConcurrencyLimiter(max_concurrent=1)` for in-process use. The
  multi-thread result is a bonus, not a dependency.

## Recommendation

- MCP server: use `IsolatedExecutor` (one worker, serialised). Do not rely on
  multi-threaded in-process parsing.
- Batch/CI: `InProcessExecutor` is fine; if you parallelise, prefer separate
  processes (the worker) over threads until a sanitizer run on Linux backs the
  thread-safety claim.
