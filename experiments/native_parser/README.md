# Native Parser — Phase 01 Feasibility

> **Status: feasibility study. Nothing here is in the production wheel, and no
> engine has been migrated. `pglast` is still the production parser.**
>
> Verdict: **CONDITIONAL GO** — see [Verdict](#verdict) at the end.

This directory holds an independent proof of concept: a native binding to
**libpg_query 17-6.2.5** (the exact version pglast 7.24 bundles) built from
permissively-licensed sources, without copying any GPL pglast code.

## What this answers

Migrivex depends on `pglast==7.24`, which is **GPL-3.0-or-later**. Because
Migrivex imports pglast in-process, the FSF/ASF reading says the combined work
must be GPL, which conflicts with Migrivex's Apache-2.0 license. The only
permissive part of that dependency chain is **libpg_query itself (BSD-3-Clause)**
and the PostgreSQL grammar it embeds (PostgreSQL License). This study asks:

> Can Migrivex bind *directly* to the BSD-licensed libpg_query C library — the
> same version pglast uses — and get byte-identical parses, so the GPL pglast
> layer can eventually be dropped without changing engine behaviour?

## Evidence collected

| Question | Result | Where |
| --- | --- | --- |
| Exact bundled libpg_query version | **17-6.2.5**, PG **17.7** | `provenance.md` |
| Does the C library build on this machine (Windows/MSVC)? | **Yes**, 74 objects, 0 errors, one 3.7 MB DLL | `build/build_msvc.bat`, `build/build.log` |
| Is the parse output identical to pglast 7.24? | **Byte-identical JSON** for every fixture | `tests/test_equivalence.py` |
| Fingerprint / split / utility / error parity | All match | `tests/test_equivalence.py` |
| All 40 engine-consumed AST classes reachable | **40/40** | `benchmarks/ast_coverage.json` |
| Does JSON satisfy the engines' object protocol (`isinstance`, `.sval`)? | **Yes**, via a schema-driven adapter | `bindings/ast_adapter.py`, `tests/test_object_model.py` |
| Performance vs pglast | native raw path **1.09×** pglast's JSON path (same order) | `benchmarks/benchmark.json` |
| Memory safety proven? | **No.** Only coarse non-leak checks. | `tests/test_safety.py` |

## What was built

```
experiments/native_parser/
├── README.md            ← this file
├── provenance.md        ← exact sources, hashes, licenses
├── native/
│   └── libpg_query/     ← pristine upstream 17-6.2.5 tree (BSD-3), unmodified
├── build/
│   ├── build_msvc.bat   ← reproducible Windows/MSVC build → pg_query.dll
│   ├── pg_query.def     ← exported C ABI symbols
│   ├── shim/            ← 4 header shims for MSVC (documented, original)
│   └── out/pg_query.dll ← the built artifact (3.7 MB, not committed)
├── bindings/
│   ├── pg_native.py     ← independent ctypes binding (from pg_query.h)
│   └── ast_adapter.py   ← JSON → typed nodes, schema-driven (from .proto)
├── fixtures/sql_fixtures.py
├── tests/               ← equivalence, object-model, AST coverage, safety
└── benchmarks/          ← bench.py, benchmark.json, ast_coverage.json
```

## How to reproduce

```bash
# 1. Build (Windows, MSVC Build Tools required)
experiments/native_parser/build/build_msvc.bat
# 2. Run the tests (reference comparison uses the installed pglast)
python -I -m unittest discover -s experiments/native_parser/tests -v
# 3. Benchmark
python -I experiments/native_parser/benchmarks/bench.py
```

On Linux/macOS, build with upstream libpg_query's own `make`, which targets
POSIX and needs no shims:

```bash
cd experiments/native_parser/native/libpg_query && make
```

## The build story on Windows (important limitation)

Upstream libpg_query does **not** officially build with MSVC. Its Makefile uses
`-fPIC`, `uname`, and MinGW-specific port headers. The parse path uses POSIX
`pipe`/`dup2`/`fcntl` for stderr capture — but those are behind `#ifndef DEBUG`,
so a `-DDEBUG` build (as here) excludes them. Four original header shims supply
the missing MSVC header names (`unistd.h`, `dirent.h`, `sys/time.h`, `fcntl.h`);
they contain declarations only and no libpg_query or pglast code. This is a
**feasibility hack**, not a shipped build. A production migration would use
MinGW on Windows or vendor a vetted build, not this shim path. See
`build/shim/README.md`.

## Gaps a production migration would still have to close

1. **Object model, not JSON.** Engines read `isinstance(node, ast.String)` and
   `node.sval`. A naive JSON swap would break all of them. The adapter proves
   the protocol is reproducible, but it is a *demonstration* over 40 node types
   and 71 proto enums — **not** the full pglast API surface (locations, comment
   attachments, deparse, plpgsql). A production adapter is real work.
2. **Enum numbering differs.** pglast's `IntEnum` uses `auto()` (starts at 1);
   the proto enums start at 0. The engines compare on `.name`, so this is safe
   *today*, but any future code that reads the integer would break.
3. **Memory safety unproven.** ctypes struct layouts were checked by size and by
   behaviour, not by a formal model. Passing functional tests does **not** prove
   memory safety.
4. **Thread safety untested under load.** libpg_query uses thread-local init; the
   MCP server may parse concurrently. No concurrency stress test was run.
5. **Build portability.** MSVC needs shims; MinGW/Linux/macOS were not built here.
6. **Wheel/sdist integration.** Shipping a compiled DLL/SO and locating it at
   runtime across platforms is unbuilt.

## Verdict

**CONDITIONAL GO.**

Replacing pglast with a direct libpg_query binding is technically viable: the
C library builds, produces byte-identical parses on the exact grammar pglast
uses, covers all 40 engine-consumed node classes, supports the engines' object
protocol through a schema-driven adapter, and performs in the same order of
magnitude. None of the permissive-license questions require copying GPL code.

It is **not** a drop-in swap. Conditions before any engine migration:

- build a *full* typed adapter (all node types, enums, locations, comments),
  validated against pglast on a large corpus, not 40 classes;
- add a concurrency stress test for the MCP server's parse path;
- establish a real build pipeline (MinGW or vetted prebuilt binaries per OS)
  instead of the MSVC shim path;
- run the full 2,313-test suite against the adapter **without** changing the
  engines, then migrate engine-by-engine behind a flag;
- treat memory safety as an open risk to be closed by review, not by tests.

Until those are done, this is a feasibility result, not a replacement.
