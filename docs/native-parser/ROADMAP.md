# Native Parser — Roadmap

Status after Phase 03. `pglast` is still the production parser; the engines are
unmodified.

## Where we are

- Phase 01 (feasibility): CONDITIONAL GO. libpg_query 17-6.2.5 builds and yields
  byte-identical JSON.
- Phase 02 (foundation): modular typed package; 487/487 corpus byte-identical, 0
  unresolved.
- Phase 03 (safety & reliability, this phase): fixed a use-after-free, added
  crash isolation (supervised worker), a strict JSON protocol, real per-OS
  resource controls (now actually wired on POSIX), bounded concurrency, fuzzing,
  and a 94× scanner enum-lookup speedup (~7.8× end-to-end decode). A directed
  audit added three more fixes: wired the previously-dead POSIX resource config,
  typed the invalid-Unicode error, and corrected a flaky scanner benchmark.
  **CONDITIONAL GO** for integration.

## What remains before the engines could migrate

Migration is **not started and not authorised**. Prerequisites:

1. **Sanitizer-backed memory-safety evidence (Phase 04 prerequisite).** Build
   libpg_query under ASan/UBSan (and Valgrind on Linux) and run the corpus. Not
   possible on this Windows host (no x64 ASan runtime; no Valgrind/GCC/Clang).
2. **Linux and macOS validation on real hosts.** POSIX paths are written but were
   never executed here.
3. **Concurrency under a sanitizer.** Thread-safety is observed, not proven.
4. **Production build pipeline.** Vetted per-platform binaries and wheel
   packaging; the MSVC shim build is a test artifact.
5. **Enum integer policy.** Confirm no future engine reads enum integers (today
   only `.name` is read).
6. **Full-corpus validation at scale.** Expand beyond the 511-case corpus to the
   evaluation datasets and real migrations.
7. **Engine-by-engine migration behind a flag**, with the full suite run against
   the native backend *without* changing engine code first.
8. **License review by counsel**; keep v0.3.0 blocked until then.
9. **Remove pglast from `pyproject.toml`** only after engines are migrated and the
   suite is green on the native backend.

## Deferred to Phase 04+

- Worker **pool** (model D) if throughput needs exceed one worker.
- Compiled scan decoder if `scan` volume grows (pure Python ~0.9 ms/3 statements).

## Explicitly deferred

- Deparse, comments, PL/pgSQL.
- A visitor/transformer API.
- Any CLI or MCP surface change.

## Decision gates

- A release gate should import `parser_contract.unmet_requirements()` and refuse
  production use while any required claim is `False`. Today that includes
  `memory_safe_proven` and `concurrent_safe_proven`.
- `capabilities.PRODUCTION_SAFE.production_safe` stays `False` until every
  feature is `SUPPORTED`.
