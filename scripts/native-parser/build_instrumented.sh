#!/usr/bin/env bash
# Build libpg_query 17-6.2.5 from the pre-extracted, pinned source tree, optionally
# instrumented with a sanitizer. POSIX (Linux/macOS). No downloads, no network.
#
# Usage:
#   scripts/native-parser/build_instrumented.sh <plain|asan|ubsan|asan+ubsan|tsan> [outdir]
#
# The source tree is experiments/native_parser/native/libpg_query (already
# extracted from pglast 7.24's bundled libpg_query 17-6.2.5; see provenance.md).
# We never re-run `make extract_source` (that downloads PostgreSQL tarballs); the
# extracted src/postgres tree is committed.
#
# Environment:
#   CC       compiler to use (default: clang, fallback cc)
#   JOBS     parallel jobs (default: nproc)
#
# Output: <outdir>/libpg_query.<variant>.<platform>.so  and a build log.
# Exit code 0 only if the shared library was produced AND the instrumented
# symbols/flags are verifiably present.
set -euo pipefail

VARIANT="${1:?usage: build_instrumented.sh <plain|asan|ubsan|asan+ubsan|tsan> [outdir]}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
SRC="$ROOT/experiments/native_parser/native/libpg_query"
OUTDIR="${2:-$ROOT/experiments/native_parser/build/instrumented}"
JOBS="${JOBS:-$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 4)}"

CC_BIN="${CC:-}"
if [ -z "$CC_BIN" ]; then
  if command -v clang >/dev/null 2>&1; then CC_BIN=clang; else CC_BIN=cc; fi
fi

UNAME_S="$(uname -s)"
UNAME_M="$(uname -m)"
if [ "$UNAME_S" = "Darwin" ]; then
  SOEXT=dylib
else
  SOEXT=so
fi
PLATFORM="$(echo "$UNAME_S-$UNAME_M" | tr 'A-Z' 'a-z')"

# Create the output dir, then pin it to an absolute path. The build runs inside a
# throwaway copy after `cd "$WORK"`, so a relative OUTDIR would stop resolving for
# LOG/TARGET past that point (tee/mv would fail). `pwd -P` also canonicalises
# symlinks and keeps paths with spaces intact (all uses below are quoted).
mkdir -p "$OUTDIR"
OUTDIR="$(cd "$OUTDIR" && pwd -P)"
LOG="$OUTDIR/build.$VARIANT.log"
TARGET="$OUTDIR/libpg_query.$VARIANT.$PLATFORM.$SOEXT"

# --- sanitizer flags -------------------------------------------------------
# ASan and TSan are mutually exclusive; UBSan composes with ASan.
SAN_FLAGS=""
LINK_FLAGS=""
case "$VARIANT" in
  plain)       SAN_FLAGS="" ;;
  asan)        SAN_FLAGS="-fsanitize=address -fno-omit-frame-pointer -g -O1" ;;
  ubsan)       SAN_FLAGS="-fsanitize=undefined -fno-sanitize-recover=all -fno-omit-frame-pointer -g -O1" ;;
  asan+ubsan)  SAN_FLAGS="-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer -g -O1" ;;
  tsan)        SAN_FLAGS="-fsanitize=thread -fno-omit-frame-pointer -g -O1" ;;
  *) echo "unknown variant: $VARIANT" >&2; exit 2 ;;
esac

echo "== build libpg_query 17-6.2.5 ==" | tee "$LOG"
echo "variant=$VARIANT cc=$CC_BIN platform=$PLATFORM jobs=$JOBS" | tee -a "$LOG"
echo "san_flags=$SAN_FLAGS" | tee -a "$LOG"
"$CC_BIN" --version 2>&1 | head -1 | tee -a "$LOG"

# Build in a throwaway copy so object files from other variants never mix.
WORK="$(mktemp -d "${TMPDIR:-/tmp}/npbuild.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
cp -r "$SRC/." "$WORK/"
cd "$WORK"
# Always start clean (object files may be shipped in the source copy).
find . -name '*.o' -delete 2>/dev/null || true

# The upstream Makefile adds CFLAGS on top of ours; we pass ours through CC/CFLAGS.
# We bypass `make build_shared`'s SONAME plumbing and link the .so directly to keep
# the filename stable across variants/platforms.
set -o pipefail
make build CC="$CC_BIN" CFLAGS="$SAN_FLAGS -g -I. -I./vendor -I./src/include -I./src/postgres/include -Wall -Wno-unused-function -Wno-unused-value -Wno-unused-variable -fno-strict-aliasing -fwrapv -fPIC -O1" 2>&1 | tee -a "$LOG"
RC=${PIPESTATUS[0]}
if [ "$RC" -ne 0 ]; then
  echo "BUILD FAILED (make exit $RC)" | tee -a "$LOG"; exit 1
fi

# Link every object into a shared library with the sanitizer runtime.
OBJS="$(find . -name '*.o' | tr '\n' ' ')"
if [ "$UNAME_S" = "Darwin" ]; then
  "$CC_BIN" $SAN_FLAGS -shared -dynamiclib -o "$TARGET.tmp" $OBJS -Wl,-undefined,dynamic_lookup 2>&1 | tee -a "$LOG"
else
  "$CC_BIN" $SAN_FLAGS -shared -o "$TARGET.tmp" $OBJS -lm -pthread 2>&1 | tee -a "$LOG"
fi
RC=${PIPESTATUS[0]}
if [ "$RC" -ne 0 ]; then
  echo "LINK FAILED (exit $RC)" | tee -a "$LOG"; exit 1
fi
mv "$TARGET.tmp" "$TARGET"

if [ ! -f "$TARGET" ]; then
  echo "TARGET MISSING: $TARGET" | tee -a "$LOG"; exit 1
fi

# --- verify the instrumentation is actually present ------------------------
echo "== verify instrumentation ==" | tee -a "$LOG"
verify_ok=1
if command -v python3 >/dev/null 2>&1; then
  # verify_library.py checks both the grammar version and the sanitizer symbols
  # (nm) / runtime deps (ldd/otool), cross-platform.
  if python3 "$HERE/verify_library.py" "$TARGET" --expect "$VARIANT" >> "$LOG" 2>&1; then
    echo "verify_library.py: OK" | tee -a "$LOG"
  else
    echo "verify_library.py: FAILED (see log)" | tee -a "$LOG"
    verify_ok=0
  fi
else
  echo "python3 unavailable; cannot verify instrumentation" | tee -a "$LOG"
  verify_ok=0
fi

SIZE="$(wc -c < "$TARGET" | tr -d ' ')"
echo "target=$TARGET size=$SIZE verify_ok=$verify_ok" | tee -a "$LOG"
# Record the artifact hash for evidence.
if command -v sha256sum >/dev/null 2>&1; then sha256sum "$TARGET"; else shasum -a 256 "$TARGET"; fi

exit $([ "$verify_ok" -eq 1 ] && echo 0 || echo 3)
