#!/usr/bin/env bash
# Run the native-parser test suite against an instrumented libpg_query, with the
# sanitizer runtime correctly loaded into the Python process (POSIX only).
#
# Background: an ASan/UBSan/TSan shared object built from libpg_query references
# the sanitizer runtime but does not always list it in DT_NEEDED, so plain dlopen
# fails with "undefined symbol: __asan_*". The runtime must be loaded first —
# LD_PRELOAD on Linux, DYLD_INSERT_LIBRARIES on macOS. This script locates the
# runtime for the compiler that built the library and exports the right variables.
#
# Usage:
#   scripts/native-parser/run_sanitizer_tests.sh <lib-path> <variant> [extra unittest args]
#
# Exit code is that of the unittest run. Sanitizer errors are NOT suppressed;
# LeakSanitizer is disabled because the CPython interpreter itself leaks at exit
# (not libpg_query) — see docs/native-parser/SANITIZER_VALIDATION.md.
set -euo pipefail

LIB="${1:?usage: run_sanitizer_tests.sh <lib-path> <variant> [args...]}"
VARIANT="${2:?variant required (asan|ubsan|asan+ubsan|tsan|plain)}"
shift 2 || true

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
CC_BIN="${CC:-clang}"
UNAME_S="$(uname -s)"

if [ ! -f "$LIB" ]; then
  echo "library not found: $LIB" >&2
  exit 2
fi

# Locate the sanitizer runtime the compiler would link.
case "$VARIANT" in
  asan|asan+ubsan)
    RUNTIME_NAME="libclang_rt.asan" ;;
  ubsan)
    RUNTIME_NAME="libclang_rt.ubsan_standalone" ;;
  tsan)
    RUNTIME_NAME="libclang_rt.tsan" ;;
  plain)
    RUNTIME_NAME="" ;;
  *)
    echo "unknown variant $VARIANT" >&2; exit 2 ;;
esac

if [ -n "$RUNTIME_NAME" ]; then
  if ! command -v "$CC_BIN" >/dev/null 2>&1; then
    echo "compiler $CC_BIN not found; cannot locate sanitizer runtime" >&2
    exit 2
  fi
  RUNTIME="$($CC_BIN "-print-file-name=${RUNTIME_NAME}-x86_64.so" 2>/dev/null || true)"
  if [ -z "$RUNTIME" ] || [ "$RUNTIME" = "${RUNTIME_NAME}-x86_64.so" ]; then
    # Try platform-agnostic forms.
    RUNTIME="$($CC_BIN "-print-file-name=${RUNTIME_NAME}.so" 2>/dev/null || true)"
  fi
  if [ -z "$RUNTIME" ] || [ ! -f "$RUNTIME" ]; then
    # macOS ships the runtime inside the OS/Xcode; search the compiler dir.
    CAND="$($CC_BIN -print-resource-dir 2>/dev/null)/lib/darwin/${RUNTIME_NAME}_osx_dynamic.dylib"
    if [ -f "$CAND" ]; then RUNTIME="$CAND"; fi
  fi
  if [ -z "${RUNTIME:-}" ] || [ ! -f "$RUNTIME" ]; then
    echo "could not locate $RUNTIME_NAME runtime for $CC_BIN" >&2
    exit 2
  fi
  echo "sanitizer runtime: $RUNTIME"
  if [ "$UNAME_S" = "Darwin" ]; then
    export DYLD_INSERT_LIBRARIES="$RUNTIME"
  else
    export LD_PRELOAD="$RUNTIME"
  fi

  # detect_leaks=0: CPython leaks interpreter objects at exit; enabling it would
  # report interpreter allocations, not libpg_query. Memory errors (use-after-free,
  # buffer overflow, UB) remain fatal.
  # allocator_may_return_null=1: on a pathological huge allocation ASan returns
  # NULL instead of aborting, so libpg_query's own palloc/ereport path runs and
  # reports "memory exhausted" — identical to the non-ASan behaviour. This is not
  # a suppression; UAF/overflow/UB are still reported.
  # quarantine_size_mb=64: bound ASan's quarantine so the deep-nesting fuzz case
  # does not exhaust address space; detection of real errors is unaffected.
  export ASAN_OPTIONS="${ASAN_OPTIONS:-detect_leaks=0:halt_on_error=1:abort_on_error=0:allocator_may_return_null=1:quarantine_size_mb=16:max_redzone=64}"
  export UBSAN_OPTIONS="${UBSAN_OPTIONS:-halt_on_error=1:print_stacktrace=1}"
  export TSAN_OPTIONS="${TSAN_OPTIONS:-halt_on_error=1:second_deadlock_stack=1}"
fi

export MIGRIVEX_PG_QUERY_LIBRARY="$LIB"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"

# Run each native test module in its own process. This keeps ASan's shadow-memory
# and quarantine state fresh per module: one module's large, freed allocations
# cannot exhaust address space and abort a later module with "Failed to mmap".
# (That failure is an ASan-bookkeeping artifact, not a library fault; the module
# passes in isolation.) A failing module still fails the job.
MODULES="${NP_TEST_MODULES:-}"
if [ -z "$MODULES" ]; then
  MODULES="$(cd "$ROOT" && ls tests/test_native_parser_*.py | sed 's#/#.#g; s#\.py$##')"
fi

echo "== running native parser tests (variant=$VARIANT, per-module) =="
cd "$ROOT"
overall=0
summary=""
for mod in $MODULES; do
  if python3 -m unittest "$mod" -v "$@"; then
    summary="$summary\n  PASS $mod"
  else
    rc=$?
    summary="$summary\n  FAIL($rc) $mod"
    overall=1
  fi
done
echo -e "== module summary ==$summary"
exit $overall

