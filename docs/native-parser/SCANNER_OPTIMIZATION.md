# Native Parser — Scanner Optimization (Phase 03)

## The 43 ms figure, investigated

Phase 02 reported scan latency of ~43 ms. Phase 03 profiled the stages separately
to find where the time went. The corpus and method differ from the Phase 02
benchmark loop, so the absolute numbers are not directly comparable — but the
*composition* is what matters.

Stage breakdown (per corpus of 3 statements, 200 iterations):

| Stage | Median |
| --- | --- |
| raw native scan (C call + copy) | 0.13 ms |
| protobuf decode (tokens + enums) | ~5.3 ms |
| byte→char offset map | 0.06 ms |
| **full `scan()`** | ~5.4 ms |

So the native call is trivial; **protobuf decoding dominates**. Inside the
decode, the hotspot was `_enum_name_by_number`, which rebuilt a
`{proto_number: name}` dict **for every token** (~60 µs/call).

## The fix

`_enum_name_by_number` now caches the number→name map per enum in
`_enum_caches` (built once). Measured effect: full `scan()` dropped from ~5.4 ms
to ~0.9–1.6 ms depending on corpus. The per-lookup cost fell from ~57 µs (rebuild
per token) to ~0.6 µs — a ~94× lookup speedup.

The corrected Phase 03 benchmark (`scripts/bench_native_parser.py`) emulates
Phase 02 by rebuilding the map on *every token lookup*, which is what the old
code did. That gives a ~7.8× end-to-end decode speedup and a ~94× per-lookup
speedup. (An earlier test cleared the cache once per *decode* — only two lookups
between clears — which understated the gain as ~1.07× and was flaky under load;
it has been corrected to measure the per-lookup property the cache actually
changed.)

## Correctness preserved

- `test_native_parser_scanner.test_matches_pglast` still checks token
  `start/end/name/kind` equals `pglast.parser.scan` on the corpus.
- The Phase 02 differential corpus (511 cases) still reports 487/487 byte-identical
  and 0 unresolved — the scanner change did not touch parse output.

## What was NOT done (and why)

- **No second lexer.** We did not add a regex or hand-rolled SQL lexer. The
  tokens are libpg_query's; we only decode them faster.
- **No lazy/generated tokens.** Token objects are plain dataclasses; making them
  lazy would complicate the offset semantics the engines rely on for marginal
  gain. Correctness of `start/end` was treated as non-negotiable.
- **No protobuf dependency.** Adding the `protobuf` package would be a new
  production dependency (disallowed without authorization) and would not
  necessarily be faster than this targeted cache fix.

## Remaining cost

Decode is still pure Python (~1.6 ms for a 30-token statement). If `scan` is
called at high volume, the next lever is a compiled decoder or a C-side token
dump — a Phase 04+ decision, not this phase. The current speed is adequate for
`source_location`, which tokenises each migration once.
