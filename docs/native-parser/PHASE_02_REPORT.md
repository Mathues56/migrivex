# Native Parser — Phase 02 Report

**MIGRIVEX | NATIVE PARSER | PHASE 02 — NATIVE PARSER FOUNDATION**

## Implementation status

Complete. `src/sql_toolkit/native_parser/` is a modular, typed, tested, lazy
binding to libpg_query 17-6.2.5. It is **not** wired into the six engines;
`pglast` remains the production parser.

## Native binding

- ctypes binding written from `pg_query.h`; structures in `native_binding.py`.
- Functions bound: `pg_query_parse`, `pg_query_scan`,
  `pg_query_split_with_parser`, `pg_query_fingerprint`,
  `pg_query_is_utility_stmt`, and the matching `free_*` functions.
- Explicit `argtypes`/`restype` for every call.

## ABI validation

- Pointer-size check at load (`NativeABIError` on mismatch).
- Structure sizes asserted in tests: `PgQueryError` = 40 bytes,
  `PgQueryParseResult` = 24 bytes (64-bit).
- Required-symbol check on load (`NativeABIError` if a symbol is missing).

## Library loading

- Explicit path, then `MIGRIVEX_PG_QUERY_LIBRARY`. **No** cwd/PATH scan, no
  download, no fallback to pglast.
- Lazy: constructing a parser does not load the library.
- Grammar-version check on first use (must report `170007`).

## Memory ownership

- Every result struct is freed in a `finally` block immediately after the bytes
  are copied into Python; no libpg_query pointer escapes. Documented in
  `native_memory.py`.

## AST classes required / implemented

- **Required:** 54 names referenced by the engines (53 concrete + `Node`).
- **Implemented:** all 54 are present in the schema and covered by tests.
- **Initial inventory discrepancy (53 vs 40):** Phase 01 validated 40 names. The
  Phase 02 audit found the true set is 54 identifiers = 53 concrete classes +
  abstract `Node`. The 14 missing from Phase 01 were `A_Const`,
  `AlterDefaultPrivilegesStmt`, `AlterFunctionStmt`, `AlterObjectSchemaStmt`,
  `AlterOwnerStmt`, `AlterRoleStmt`, `AlterSeqStmt`, `ColumnRef`,
  `CommonTableExpr`, `CreateRoleStmt`, `DoStmt`, `DropRoleStmt`, `FuncCall`,
  `FunctionParameter`. **This discrepancy is now explained and closed by
  coverage**, not assumed away.

## Fields supported

- All 2,000+ proto fields across 276 messages; typed by kind (scalar/enum/
  message), repeated, default, char-ness, keyword alias.

## Enums supported

- 72 enums; member **names** match pglast (sentinel `*_UNDEFINED` dropped).
- **Integer values do not match pglast for 9 enums** (documented; no engine reads
  them). Recorded in `parser_contract.py`.

## Differential corpus

- 511 cases (510 distinct), 20 categories (DDL, DML, CTEs, subqueries, functions,
  triggers, views, matviews, policies, RLS, grants/revokes, roles, constraints,
  indexes, partitions, transactions, extensions, invalid SQL, Unicode, real
  migrations).
- **Matched:** 487/487 valid cases JSON byte-identical **and** structurally
  matched. 24/24 invalid cases rejected by both with matching cursor position.
- **Expected differences:** 426 occurrences, all on fields no engine reads
  (`location`, `arg_location`, legacy Oid fields). Classified, not hidden.
- **Unresolved discrepancies:** 0.
- **Unsupported constructs:** comments, deparse, PL/pgSQL (reported
  `UNSUPPORTED`, not exercised by the corpus).

## Source location validation

- Byte↔character mapping, UTF-8 BOM, multibyte, CJK, CRLF/LF, quoted identifiers,
  cursor positions verified. `stmt_location` is a character offset matching
  pglast; `stmt_len` differs by ≤1 on some inputs and is unused by engines.

## Resource accounting

- Input bytes (pre-call), output bytes (post-call), node count, depth — enforced
  and tested.
- **Limitation documented:** none is an absolute memory/CPU bound during native
  execution; a real ceiling is Phase 03 work.

## Benchmark results (`docs/native-parser/BENCHMARK_RESULTS.json`)

| Stage | Median |
| --- | --- |
| native parse (C call+free) | 0.257 ms |
| JSON decode to dict | 0.579 ms |
| typed AST build | 2.696 ms |
| scan (decode tokens) | **43.2 ms** — pure-Python protobuf decode; a known cost |
| fingerprint | 0.358 ms |
| cold first call | 1.138 ms |
| Python memory per tree (~4 columns) | ~6 KB |

pglast reference (same machine): parse-to-object 1.743 ms, parse-JSON 0.254 ms.
Native parse and pglast JSON are comparable; no superiority is claimed for the
typed path (pglast builds objects in C, we build in Python).

## License provenance

`LICENSE_PROVENANCE.md`. The package is derived from `pg_query.h` and
`pg_query.proto` (BSD-3 / PostgreSQL License). pglast is a test-only oracle.
The `.proto` is not vendored. The licensing question is **not** declared
resolved.

## New tests

8 new files, **59 tests**: binding/loader, AST contract, source locations, limits,
contract/capabilities, differential (4). Plus `tests/native_parser_corpus.py`
(511 cases) and `tests/native_parser_differential.py` (comparator).

## Gate

| Check | Result |
| --- | --- |
| compileall | clean |
| Ruff (audit venv, `src scripts tests`) | clean |
| New native tests | 59 / 59 |
| Full unit suite | **2372** (2313 baseline + 59) |
| Selftests | 103 / 103 |
| MCP tools | 12, 63 checks |
| Bandit | gate exit 0 (1 new reviewed B105) |
| pip check | clean |
| Docs validator | 138 files, 0 problems |
| License validator | 0 problems |
| git diff --check | clean |

## Known limitations

- Memory safety **not** proven; concurrency **not** tested.
- `scan` is correct but slow (pure-Python decode).
- Enum integer values differ from pglast for 9 enums (unused).
- Only the Windows/MSVC test build was exercised; other platforms unbuilt.
- 511 cases is a strong sample, not a proof.

## Modified files

- New package: `src/sql_toolkit/native_parser/` (13 modules + tools + schema).
- New tests: `tests/test_native_parser_*.py` (6), `tests/native_parser_corpus.py`,
  `tests/native_parser_differential.py`.
- New docs: `docs/native-parser/*.md` (8) + two generated JSON result files.
- New script: `scripts/bench_native_parser.py`.
- Edited: `scripts/check_bandit.py` (one reviewed B105 entry).
- **Engines, CLI, MCP, `pyproject.toml`, version: unchanged.**

## Remaining blockers

1. Phase 03: safety/reliability (memory safety, real resource ceiling,
   concurrency).
2. Faster `scan` decoder.
3. Production build pipeline per platform.
4. Enum integer policy decision.
5. Corpus expansion to evaluation datasets.
6. License review by counsel.

## Final decisions

- Production parser changed: **No.**
- Engines modified: **No.**
- SQL executed: **No.**
- Database modified: **No.**
- Git commit: **No.**
- Git push: **No.**
- Release published: **No.**

**Final decision: GO** for Phase 03 (Safety & Reliability) — the Phase 02
foundation meets its own acceptance criteria (487/487 byte-identical and
structurally matched, 0 unresolved, gates green). It is **not** a GO for engine
migration, which remains blocked on the Phase 03 safety work.

**Next phase:** Native Parser Safety & Reliability.

*Phase 03 is not started; awaiting authorisation.*
