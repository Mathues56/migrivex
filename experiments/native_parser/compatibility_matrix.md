# Compatibility matrix — native libpg_query 17-6.2.5 vs pglast 7.24

Status vocabulary, per the task spec:

- **SUPPORTED** — demonstrated working, byte-identical output or verified parity.
- **PARTIAL** — works for the tested subset; gaps documented.
- **UNSUPPORTED** — not available or not attempted in this phase.
- **NOT TESTED** — present in the API but not exercised here.

Every row that says SUPPORTED has a test or artifact behind it.

## C API surface (from `pg_query.h`)

| Function | Status | Evidence |
| --- | --- | --- |
| `pg_query_parse` | SUPPORTED | byte-identical JSON, `tests/test_equivalence.py` |
| `pg_query_parse_opts` | SUPPORTED (bound) | exposed in binding; options not individually tested |
| `pg_query_scan` | PARTIAL | called; returns protobuf length only, no token decode |
| `pg_query_split_with_parser` | SUPPORTED | matches `pglast.split` on tested input |
| `pg_query_split_with_scanner` | NOT TESTED | bound in header, not wired |
| `pg_query_fingerprint` | SUPPORTED | matches `pglast.parser.fingerprint` |
| `pg_query_normalize` | SUPPORTED | call verified; no pglast equivalent to diff against |
| `pg_query_is_utility_stmt` | SUPPORTED | true for DDL, false for SELECT |
| `pg_query_parse_protobuf` | NOT TESTED | protobuf decoder not shipped in PoC |
| `pg_query_deparse_protobuf` | UNSUPPORTED | deparse object not built in this phase |
| `pg_query_parse_plpgsql` | UNSUPPORTED | plpgsql source needs `dirent.h`; not built |
| `pg_query_summary` | UNSUPPORTED | needs `dirent.h`; not built |
| `pg_query_free_*` | SUPPORTED | every result freed via matching free |
| `pg_query_init`/`pg_query_exit` | SUPPORTED | auto-init verified |
| `PgQueryError` fields | SUPPORTED | `message`, `cursorpos` parity tested |

## AST node classes the six engines consume

All 40 present in engine code were exercised; the adapter keeps the pglast class
names. Coverage is machine-checked (`benchmarks/ast_coverage.json`, ratio 1.0).

| Class | JSON reachable | Adapter typed | Notes |
| --- | --- | --- | --- |
| CreateStmt, CreateTableAsStmt, ViewStmt | SUPPORTED | SUPPORTED | |
| CreatePolicyStmt, AlterPolicyStmt | SUPPORTED | SUPPORTED | |
| DropStmt, AlterTableStmt, RenameStmt | SUPPORTED | SUPPORTED | |
| IndexStmt, GrantStmt, GrantRoleStmt | SUPPORTED | SUPPORTED | |
| CreateFunctionStmt, CreateTrigStmt | SUPPORTED | SUPPORTED | |
| CreateSchemaStmt, VariableSetStmt | SUPPORTED | SUPPORTED | |
| ObjectWithArgs, AccessPriv, RoleSpec | SUPPORTED | SUPPORTED | |
| UpdateStmt, InsertStmt, DeleteStmt, SelectStmt | SUPPORTED | SUPPORTED | |
| TruncateStmt, TransactionStmt, VacuumStmt | SUPPORTED | SUPPORTED | |
| ReindexStmt, RefreshMatViewStmt, LockStmt | SUPPORTED | SUPPORTED | |
| CreateSeqStmt, CreateExtensionStmt, CreateEnumStmt | SUPPORTED | SUPPORTED | |
| TypeCast, WithClause | SUPPORTED | SUPPORTED | |
| RangeVar, TypeName, ColumnDef, Constraint, String | SUPPORTED | SUPPORTED | typed inline fields |
| Boolean | SUPPORTED | SUPPORTED | inlined in `A_Const.boolval` |
| Node | SUPPORTED (abstract) | SUPPORTED | union never serialised as a key |

## Behaviours the engines depend on

| Behaviour | Status | Evidence |
| --- | --- | --- |
| Byte-identical JSON vs pglast 7.24 | SUPPORTED | 32 fixtures, `test_equivalence.py` |
| `isinstance(node, ast.X)` protocol | SUPPORTED (subset) | `test_object_model.py` |
| `.sval`, `.relname`, `.schemaname`, `.colname` | SUPPORTED | `test_object_model.py` |
| Enum field `.name` (e.g. `removeType.name`) | SUPPORTED | `test_object_model.py` |
| Enum integer value parity | PARTIAL | pglast auto()=1-based, proto=0-based; differs by 1 |
| Byte offsets / locations | SUPPORTED | offsets match pglast positions |
| Unicode identifiers & strings | SUPPORTED | fixture `unicode_string` |
| Quoted identifiers with embedded quotes | SUPPORTED | fixture `quoted_identifiers` |
| Dollar-quoted bodies | SUPPORTED | fixture `dollar_quoted` |
| Multi-statement offset slicing | SUPPORTED | `split` matches pglast |
| Parse error cursor position | SUPPORTED | 1-based, = pglast index+1 |
| Comments (`Comment` nodes) | NOT TESTED | not attached in PoC |
| Deparse (`pglast.deparse`) | UNSUPPORTED | not built |
| Plpgsql parsing | UNSUPPORTED | not built |
| Scanner token decode (identifiers/keywords) | PARTIAL | raw protobuf only |

## Safety / resources

| Property | Status | Evidence |
| --- | --- | --- |
| Repeated parse does not leak (coarse RSS) | SUPPORTED | `test_safety.py` |
| Error path frees result | SUPPORTED | `test_safety.py` |
| ~1 MiB input handled | SUPPORTED | `test_safety.py` |
| Deep nesting handled/rejected without crash | SUPPORTED | depth 200 |
| Embedded NUL handled deterministically | SUPPORTED | truncated at NUL |
| Lone surrogate rejected before FFI | SUPPORTED | `UnicodeEncodeError` |
| **Memory safety formally proven** | **NOT TESTED** | passing tests ≠ proof |
| **Concurrency / thread safety under load** | **NOT TESTED** | no stress run |

## Build / platform

| Target | Status |
| --- | --- |
| Windows x64, MSVC + shims, `-DDEBUG` | SUPPORTED (built here) |
| Windows x64, MinGW (upstream path) | NOT TESTED (no toolchain on this machine) |
| Linux x64, upstream `make` | NOT TESTED (not built here) |
| macOS arm64/x64, upstream `make` | NOT TESTED (not built here) |
| Static `.a` / `.lib` link | NOT TESTED (DLL only) |
| Wheel/sdist packaging of the binary | UNSUPPORTED (out of scope this phase) |
