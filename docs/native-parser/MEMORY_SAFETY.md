# Native Parser — Memory Safety (Phase 03)

> **Bottom line: memory safety is NOT proven.** What is proven is narrower and
> specific: one documented use-after-free was found and fixed, and repeated
> operations show no gross leak. Absence of detected faults is not proof of
> safety.

## The defect that Phase 02 shipped (found and fixed in Phase 03)

`NativeLibrary.parse_raw` (and the other `*_raw` methods) returned
`error.contents` — a lazy ctypes view into the result struct — and then freed
that struct in the `finally` block. Reading `error.message` afterwards read
**freed memory**.

Reproduction (Phase 03): collect 200 errors, force allocator churn with 50 000
`bytearray(256)` allocations, then read the error fields → **segfault (exit
139)**.

Fix: `_snapshot_error()` copies every `PgQueryError` field into a plain
`NativeErrorInfo` Python object *before* the struct is freed. The regression test
`tests/test_native_parser_memory.py::test_error_snapshot_survives_allocator_churn`
reproduces the same churn and now passes.

A second, defensive fix: `scan_raw` takes `max_bytes` and refuses to copy an
untrusted `size_t` length beyond it (`NativeOutputLimitError`), so a corrupt or
huge reported length cannot trigger an oversized copy.

## A third fix: untyped Unicode error (Phase 03 audit)

`str.encode("utf-8")` raises `UnicodeEncodeError` on a lone surrogate (for
example `"SELECT '\ud800';"`). Before this fix that error escaped the
`NativeParserError` hierarchy entirely — a caller catching the documented base
type would miss it. `parser._encode_sql` now translates it into
`NativeInputError` (a `NativeParserError` subclass) for all six public methods.
Covered by `test_native_parser_limits.py::InvalidUnicodeTests`.

## What the tests establish

| Test | Establishes |
| --- | --- |
| `test_error_snapshot_survives_allocator_churn` | the fix; no UAF on the error path |
| `test_repeated_parse_no_rss_growth` (5000) | no gross per-call leak on the happy path |
| `test_repeated_invalid_no_rss_growth` (5000) | no gross leak on the error path |
| `test_repeated_scan_no_rss_growth` (3000) | scan path bounded |
| `test_repeated_fingerprint_no_rss_growth` | fingerprint path bounded |
| `test_ast_build_exception_frees` (2000) | an exception during AST build does not leak the parse result |

RSS growth thresholds are deliberately generous (32 MiB over thousands of calls)
to catch *real* leaks, not allocator noise. These are **coarse** checks.

## Why this is not a proof

- ctypes structure layout is asserted by size and by behaviour, not by a compiler
  generating the layout from the header. A wrong-but-same-size layout would not
  be caught by these tests.
- `tracemalloc` measures *Python* allocations only; it says nothing about the C
  library's heap. Python memory and process RSS are reported separately for that
  reason.
- The library's internal memory contexts are not audited here.

## Tooling availability (measured, not assumed)

| Tool | Available here? |
| --- | --- |
| AddressSanitizer (MSVC `/fsanitize=address`) | **No x64 ASan runtime** in this Build Tools install |
| Valgrind | **Absent** |
| GCC/Clang | **Absent** |
| MSVC `cl.exe` | Present, but no ASan runtime |

Because no sanitizer is usable on this machine, **no instrumented build was
run**. This is a real limitation, recorded rather than papered over. A future
phase on a machine with ASan or Valgrind should rebuild the library under it.

## What would move this from "not proven" to "evidence-backed"

1. Build libpg_query under AddressSanitizer + UndefinedBehaviorSanitizer and run
   the robustness/fuzz corpus and the differential corpus.
2. Run the same under Valgrind on Linux.
3. Statically assert the ctypes struct layout against `pg_query.h` field order in
   the build step.
4. Fuzz the native boundary directly (not only through JSON) with a sanitizer
   attached.

Until then, `parser_contract.memory_safe_proven` stays `False`, and the engine
integration gate must not treat this layer as memory-safe.
