# Binding strategy decision record

The task requires comparing binding strategies *with evidence* before choosing.
This records the options, what was evaluated, and why the PoC used ctypes.

## Options considered

| Strategy | How it works | Build needs | Overhead | Risk |
| --- | --- | --- | --- | --- |
| **ctypes** (chosen for PoC) | Pure-Python `ctypes.CDLL`, struct mirrors in Python | None at runtime | one FFI call per parse; small | struct layout must be hand-kept in sync with `pg_query.h` |
| cffi (ABI mode) | `ffi.dlopen`, declares signatures in Python | None at runtime | similar to ctypes | needs cffi at runtime (already transitively present) |
| cffi (API mode) | C wrapper compiled at install | C compiler on user machine, or prebuilt | lowest call overhead | install-time compile |
| CPython C extension | Hand-written C module | C compiler + per-version wheels | lowest | most maintenance; ABI-per-Python-version |
| Cython (independent) | `.pyx` written from scratch over `pg_query.h` | C compiler + build step | low | must not resemble pglast's `.pyx` (avoid the GPL-derivation appearance) |
| Permissive reimplementation (sqlglot/sqlparse) | Reimplement PG parsing | none | n/a | **not PostgreSQL's grammar** — different AST, breaks byte-identical guarantee |

## Evidence gathered

- **ctypes works now** with zero build-time dependency on the user side: the
  PoC builds the DLL once, then `ctypes.CDLL` loads it (`bindings/pg_native.py`).
- **Overhead is negligible**: the raw ctypes call+free path is **1.09×** pglast's
  own JSON path (`benchmarks/benchmark.json`). So ctypes does not put the native
  path out of contention.
- **Struct-layout risk is manageable** and was checked: `PgQueryError`=40 bytes,
  `PgQueryParseResult`=24 bytes, asserted in `tests/test_equivalence.py`. A
  static assert against `pg_query.h`'s field order in a build step would remove
  the remaining hand-sync risk.

## Why ctypes for the PoC, not for production

ctypes was right for a *feasibility* proof: it needs no compiler beyond the one
time build, and it demonstrates the ABI conversion cleanly. For a production
parser, **cffi API mode** (or a C extension) is the better end state — it removes
per-call overhead and lets the struct layout be generated from `pg_query.h`
rather than mirrored by hand. Both remain Apache-2.0-compatible; neither needs
GPL code. That choice belongs to the migration phase, not this feasibility study.

## Rejected outright

- **Cython written to look like pglast's** — explicitly forbidden: the task says
  do not translate pglast's implementation to another language as relicensing.
  Any Cython binding must be written from `pg_query.h`, as `pg_native.py` was.
- **sqlglot / sqlparse** — MIT/BSD, but they are *different grammars*. They do
  not emit PostgreSQL 17's AST, so they cannot be byte-identical to pglast and
  would change every engine's behaviour. Not a drop-in replacement.
