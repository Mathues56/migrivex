# External Validation Packet — V3.2.3

Evidence record for the Native Parser / ParserBackend work up to V3.2.3.
Each item is tagged with how it was established:

**EXECUTED** · **VALIDATED LOCALLY** · **VALIDATED STATICALLY** · **PENDING** · **BLOCKED** · **NOT VERIFIED**

The production backend remains `pglast`. The Native Parser is experimental and
not wired into production.

---

## 1. ParserBackend (V3.2 A–C) — VALIDATED LOCALLY

- `src/sql_toolkit/parser_backend/` provides `get_backend()`, `ast`,
  `ParseError`; selection is once-per-process via `MIGRIVEX_PARSER_BACKEND`
  (default `pglast`; `libpg_query` → explicit `BackendNotAvailable`).
- AST namespace identity preserved: `get_backend().ast.String is
  pglast.ast.String`; `ParseError is pglast.parser.ParseError`.
- 20 production modules migrated to the boundary; `developer/environment.py`
  keeps an intentional direct import (health check).
- Test: `tests/test_parser_backend.py` (15 tests) — EXECUTED.

## 2. V3.2.2 results — EXECUTED

| Item | Result |
| --- | --- |
| Scan differential (28 cases) | 28/28 parity (name/start/end; char offsets; inclusive end) |
| AST type coverage (52 types) | 52/52 via `ast_schema`; 12 previously-missing constructed from real SQL |
| Availability probe | Corrected: probe defined only in subprocess; passes with DLL absent **and** present |
| Full suite, no DLL | 2465 tests, 70 skips, 0 failures — EXECUTED |
| Full suite, valid DLL | 2465 tests, 2 skips, 0 failures — EXECUTED |

## 3. Scan parity corpus — EXECUTED

28 directed cases: ASCII, multi-statement, UTF-8 (accents/CJK/emoji), multibyte
before/after, tabs, LF, CRLF, line/block/nested comments, quoted identifiers,
strings, dollar-quoted, tagged, operators, punctuation, blank lines, **empty,
whitespace-only, comment-only, incomplete, multibyte-both-sides**. Both scanners
report **character** offsets with **inclusive** `end`.

## 4. AST coverage — EXECUTED

All 52 engine-used types resolve through `native_parser.ast_schema.get_class`
(name, `Node` inheritance, stable identity). The 12 types absent from the
experimental `ast_adapter` (`A_Const`, `AlterFunctionStmt`,
`AlterObjectSchemaStmt`, `AlterOwnerStmt`, `AlterRoleStmt`, `AlterSeqStmt`,
`ColumnRef`, `CommonTableExpr`, `CreateRoleStmt`, `DoStmt`, `DropRoleStmt`,
`FuncCall`) are produced by real SQL and expose the attributes engines read.

## 5. Windows native build — VALIDATED LOCALLY

- vswhere 3.1.7 present; C++ x64 install discovered (VS 18 BuildTools).
- `build_msvc.bat` (temp copy) → `BUILD OK`, exit 0.
- `pg_query.dll` produced (3,660,800 bytes).
- `verify_library.py --expect plain` → `OK: library identity verified`, exit 0.
- Native suite against the built DLL → 136 tests, 2 skips, 0 failures.

## 6. Remaining skips with a valid DLL — EXPECTED (2)

| Module | Class | Test | Reason | Verdict |
| --- | --- | --- | --- | --- |
| `test_native_parser_resources` | `PosixLimitTests` | `test_apply_posix_limits` | `POSIX only` (`SYSTEM != "Windows"`) | Expected — runs on Linux |
| `test_native_parser_resources` | `RlimitAsContainmentTests` | `test_rlimit_as_contains_heavy_parse_end_to_end` | `Linux RLIMIT_AS only` | Expected — runs on Linux |

Both are legitimate platform gates; neither hides a Windows defect. No
coverage is silently lost on the platforms where they apply.

## 7. Sanitizers — NOT VERIFIED / PENDING

| Tool | State |
| --- | --- |
| ASAN | NOT EXECUTED (no POSIX toolchain locally) |
| UBSAN | NOT EXECUTED |
| TSAN | NOT EXECUTED |
| Concurrency (functional) | EXECUTED (with DLL) |
| Recovery (functional) | EXECUTED (with DLL) |
| Crash isolation (functional) | EXECUTED (worker tests) |
| ABI validation | EXECUTED (verify_library) |
| Memory safety | **Limited evidence only — not proven** |

Local POSIX environment: no usable one (WSL only `docker-desktop`, stopped;
Docker daemon not running; no clang/gcc/make/valgrind). Sanitizers must run in
CI (`ubuntu-24.04`, `macos-14`) or a POSIX host.

## 8. Remote CI — PENDING

`REMOTE_CI_READY_PENDING_EXECUTION`

The workflow `.github/workflows/native-parser-safety.yml` defines:
`linux-sanitizers` (ASAN/UBSAN, py 3.11/3.13), `linux-tsan` (3.13),
`macos-sanitizers` (ASAN/UBSAN), `windows-regression` (MSVC build + DLL check +
tests). Triggers: push/pull_request on relevant paths, plus workflow_dispatch.
New tests are matched by the `test_native_parser_*.py` glob. None has run
remotely — execution requires publishing a commit (not authorized).

## 9. Licensing — BLOCKED

`LEGAL_REVIEW_BLOCKED` — see `docs/release/V0323_LEGAL_REVIEW_PACKET.md`.

## 10. Criteria to open Phase D

Phase D (activating libpg_query behind a flag) requires **all** of:

1. ASAN and UBSAN green on the Linux corpus (EXECUTED evidence).
2. TSAN harness green.
3. Windows GitHub CI green (remote execution).
4. macOS sanitizer job green.
5. Legal review completed (GPL question answered).
6. Differential parity maintained on the expanded corpus.
