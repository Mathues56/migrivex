#!/usr/bin/env bash
# Build and run the native concurrency harness under ThreadSanitizer (POSIX).
#
# TSan cannot be driven reliably from an uninstrumented CPython interpreter, so
# this compiles a small C harness (experiments/native_parser/harness/threads.c)
# together with a TSan-instrumented libpg_query. It exercises concurrent
# pg_query_parse / pg_query_scan calls from multiple pthreads.
#
# What this proves: concurrent calls to the libpg_query C API from multiple
# threads produce no TSan data-race report on this build/platform.
# What this does NOT prove: the Python layer above the ctypes binding (which the
# ASan/UBSan job and the Python concurrency tests cover separately).
#
# Usage:
#   scripts/native-parser/run_tsan_harness.sh <tsan-lib> [threads] [iterations]
#
# Exit code 0 only if the harness ran and TSan reported no race.
set -euo pipefail

LIB="${1:?usage: run_tsan_harness.sh <tsan-lib> [threads] [iterations]}"
THREADS="${2:-8}"
ITER="${3:-50}"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
HARNESS="$ROOT/experiments/native_parser/harness/threads.c"
INCLUDE="$ROOT/experiments/native_parser/native/libpg_query"
OUTDIR="$(dirname "$LIB")"
BIN="$OUTDIR/threads.tsan"

CC_BIN="${CC:-clang}"
if [ ! -f "$LIB" ]; then echo "library not found: $LIB" >&2; exit 2; fi
if [ ! -f "$HARNESS" ]; then echo "harness not found: $HARNESS" >&2; exit 2; fi

echo "== build TSan harness =="
# Link the harness against the TSan-instrumented library, and instrument the
# harness itself with TSan so its own pthread usage is checked.
"$CC_BIN" -fsanitize=thread -g -O1 \
  -I"$INCLUDE" \
  "$HARNESS" \
  "$LIB" \
  -Wl,-rpath,"$(dirname "$LIB")" \
  -pthread -o "$BIN"

echo "== run harness (threads=$THREADS iterations=$ITER) =="
# halt_on_error=1 makes TSan exit non-zero on the first detected race.
TSAN_OPTIONS="${TSAN_OPTIONS:-halt_on_error=1:second_deadlock_stack=1}" \
  "$BIN" "$LIB" "$THREADS" "$ITER"
rc=$?
if [ "$rc" -eq 66 ]; then
  echo "TSan reported a data race (exit 66)" >&2
fi
echo "harness exit=$rc"
exit "$rc"
