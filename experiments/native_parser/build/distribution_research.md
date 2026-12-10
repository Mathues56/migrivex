# Build & distribution research (Phase 01)

What it would take to build and ship a libpg_query binary per platform, and what
was actually verified here. Nothing in this file was executed beyond Windows
MSVC; the rest is researched, not implemented.

## Verified on this machine

| Item | Result |
| --- | --- |
| Toolchain | MSVC Build Tools 14.51 (VS 18), `cl.exe` x64 |
| Compile | 74 translation units, **0 errors** (`build/build.log`) |
| Link | shared DLL `pg_query.dll`, 3.7 MB |
| Runtime | loaded via `ctypes.CDLL`, parse/fingerprint/split/utility work |
| Prereqs avoided | pregenerated parser — **no bison/flex** needed |

## Windows details

Upstream Makefile assumes GCC/MinGW (`-fPIC`, `uname`, MinGW `port/win32`
headers). Native MSVC needs:

1. `-DDEBUG` so the POSIX stderr-capture block (`pipe`/`dup2`/`fcntl` on
   `unistd.h`) is excluded. Consequence: libpg_query's internal stderr is not
   captured; parse errors still surface through `PgQueryError`.
2. Four header shims (`build/shim/`): `unistd.h`, `dirent.h`, `sys/time.h`,
   `fcntl.h`. They provide declarations the headers reference but the parse path
   does not call.
3. A `.def` file listing exported symbols (MSVC does not auto-export C symbols).

This path is adequate for a PoC. For production, prefer **MinGW-w64** (which
matches upstream's supported Windows path and keeps the stderr capture), or a
vetted prebuilt binary.

## Other platforms (not built here)

| Platform | Approach | Risk |
| --- | --- | --- |
| Linux x64 | `make` in `native/libpg_query` (upstream) | low; upstream CI covers it |
| macOS arm64/x64 | `make`; upstream emits `.dylib` with proper `install_name` | low-medium; codesigning/notarization for distribution |
| Windows MinGW | `make` with MinGW toolchain | medium; needs `HAVE_PTHREAD` / winpthreads |

## Packaging options for a future phase

1. **Bundle the compiled binary in the wheel** (platform-specific wheels, like
   `pglast` itself does). Needs a build matrix and per-OS wheel tags.
2. **Build from source at install time** via `setuptools`/`cffi`. Needs a C
   compiler on the user's machine — unacceptable for a "works out of the box"
   tool.
3. **Ship libpg_query sources and build with `cmake`** if upstream adds CMake
   support (it currently uses a hand-written Makefile).

Option 1 (prebuilt per-platform wheels) is what pglast does and is the realistic
path; it is the most work and is out of scope for Phase 01.

## Transitive dependency footprint

- **None beyond the C standard library.** libpg_query vendors protobuf-c and
  xxHash; it does not need an external protobuf, zlib, readline, or ICU
  (upstream configures `--without-readline --without-zlib --without-icu`).
- This is *smaller* than pglast's Python dependency chain, which pulls
  pydantic, etc. through the MCP SDK — separate concern, but worth noting the
  parser itself is nearly dependency-free.

## Size

- One DLL: ~3.7 MB (unoptimized `-DDEBUG`). An `-O2/-O3` release build with
  dead code stripped would be smaller; not measured here.
