"""Bounded concurrency for native parsing.

Two distinct concurrency concerns, handled separately:

1. **In-process calls.** libpg_query initialises per-thread memory contexts
   (``__thread`` state), and Phase 03 stress tests found concurrent
   parse/scan/fingerprint across threads produced identical results with no
   errors on this build. That is *evidence*, not a guarantee; a future build
   could differ. :class:`ConcurrencyLimiter` lets a caller cap how many native
   calls run at once, degrading to serial execution if desired.

2. **Worker requests.** Because a single supervisor owns one worker with one
   pipe pair, requests to it are naturally serialised. :class:`BoundedExecutor`
   wraps that with an explicit queue depth so callers get *backpressure* (a
   fast failure) instead of unbounded pile-up.

Nothing here claims thread safety of libpg_query; it only bounds and observes.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor


class BackpressureError(RuntimeError):
    """The request queue is full; the caller should retry or slow down."""


class ConcurrencyLimiter:
    """A counting semaphore with observable counters."""

    def __init__(self, max_concurrent: int = 1):
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be >= 1")
        self._semaphore = threading.BoundedSemaphore(max_concurrent)
        self._max = max_concurrent
        self._lock = threading.Lock()
        self._active = 0
        self._peak = 0

    def __enter__(self):
        self._semaphore.acquire()
        with self._lock:
            self._active += 1
            self._peak = max(self._peak, self._active)
        return self

    def __exit__(self, *exc):
        with self._lock:
            self._active -= 1
        self._semaphore.release()
        return False

    @property
    def active(self) -> int:
        with self._lock:
            return self._active

    @property
    def peak(self) -> int:
        with self._lock:
            return self._peak

    @property
    def max_concurrent(self) -> int:
        return self._max


class BoundedExecutor:
    """Thread pool with a bounded pending queue and explicit rejection.

    ``submit`` raises :class:`BackpressureError` when ``max_pending`` tasks are
    already waiting, rather than letting the queue grow without limit.
    """

    def __init__(self, workers: int = 1, max_pending: int = 16):
        if workers < 1:
            raise ValueError("workers must be >= 1")
        if max_pending < 1:
            raise ValueError("max_pending must be >= 1")
        self._executor = ThreadPoolExecutor(
            max_workers=workers, thread_name_prefix="native"
        )
        self._pending = threading.BoundedSemaphore(max_pending)
        self._shutdown = False

    def submit(self, fn, *args, **kwargs):
        if self._shutdown:
            raise BackpressureError("executor is shut down")
        # BoundedSemaphore gives us cheap "is there room" with no races.
        acquired = self._pending.acquire(blocking=False)
        if not acquired:
            raise BackpressureError("pending queue is full")
        try:
            future = self._executor.submit(fn, *args, **kwargs)
        except RuntimeError as error:
            self._pending.release()
            raise BackpressureError(str(error)) from error
        future.add_done_callback(lambda _f: self._pending.release())
        return future

    def shutdown(self, wait: bool = True) -> None:
        self._shutdown = True
        self._executor.shutdown(wait=wait)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.shutdown()
        return False


__all__ = ["BackpressureError", "BoundedExecutor", "ConcurrencyLimiter"]
