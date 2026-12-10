# Native Parser — Platform Validation (Phase 03.1)

Where the native parser was actually executed, versus where it is only *wired*
to run. A platform counts as **validated** only when the jobs below ran to
success; writing a workflow is not validation.

## Validation matrix

| Platform | Arch | Python | What ran | Status |
| --- | --- | --- | --- | --- |
| Windows 10 (local) | AMD64 | 3.13.3 | full unit suite (2438), native suite (125), uninstrumented MSVC DLL | **validated** (no ASan — unavailable) |
| Linux Ubuntu 24.04 (local Docker, WSL2 kernel) | x86-64 | 3.12 | instrumented ASan + UBSan builds; native suite under ASan/UBSan (125 tests); differential corpus; TSan harness (positive control + 8×50, 12×200); RLIMIT_AS E2E containment | **validated locally** (see reports) |
| Linux Ubuntu 24.04 (GitHub Actions) | x86-64 | 3.11, 3.13 | same, in CI | workflow defined; **not yet run in CI** (needs the workflow committed/pushed — see PHASE_03_2_REPORT) |
| macOS 14 (GitHub Actions) | arm64 | 3.11, 3.13 | ASan + UBSan builds; native suite | workflow defined; **NOT validated** (never executed; no local macOS host) |

The local Linux evidence was produced with Docker (`ubuntu:24.04`, clang 18.1.3)
on the Windows host via WSL2. It is **real Linux execution**, not simulation —
`uname` reports `Linux … x86_64` — but it is not a separate physical machine, and
it is not the GitHub-hosted runner. Both are recorded separately.

## Reproducing locally (Linux/macOS)

```
CC=clang bash scripts/native-parser/build_instrumented.sh asan  experiments/native_parser/build/instrumented
CC=clang bash scripts/native-parser/build_instrumented.sh ubsan experiments/native_parser/build/instrumented
CC=clang bash scripts/native-parser/build_instrumented.sh tsan  experiments/native_parser/build/instrumented

CC=clang bash scripts/native-parser/run_sanitizer_tests.sh \
  experiments/native_parser/build/instrumented/libpg_query.asan.linux-x86_64.so asan
CC=clang bash scripts/native-parser/run_sanitizer_tests.sh \
  experiments/native_parser/build/instrumented/libpg_query.ubsan.linux-x86_64.so ubsan
CC=clang bash scripts/native-parser/run_tsan_harness.sh \
  experiments/native_parser/build/instrumented/libpg_query.tsan.linux-x86_64.so 8 50
```

## Which platform a build/artifact came from

`build_instrumented.sh` names artifacts `<variant>.<os>-<arch>.<ext>` and records
the compiler, flags, `uname`, and SHA-256 in a per-variant log under
`experiments/native_parser/build/instrumented/`. `verify_library.py` prints the
loaded platform, machine, pointer size, grammar version and sanitizer symbols, so
a log cannot be mistaken for a different platform's result.

## Honest gaps

- **The workflow has not run in CI yet.** `native-parser-safety.yml` is untracked
  locally; it is not on the remote (`gh workflow list` shows only
  `action-validation` and `tests`). Running it requires committing and pushing the
  workflow, which Phase 03.2 is not authorised to do. Until a real run exists, the
  GitHub Actions row is *defined, not validated*.
- **No macOS execution was possible locally** (Windows host), and no macOS CI run
  exists yet. macOS is *defined, not validated*.
- **Windows has no ASan coverage.** The local MSVC toolchain has no usable x64
  ASan runtime, so Windows is validated uninstrumented only. No ASan claim is
  made for Windows.
- The local Linux runs used Python 3.12; CI also covers 3.11. The Python-side
  code is version-agnostic in the tested range, but the matrix is the authority.
