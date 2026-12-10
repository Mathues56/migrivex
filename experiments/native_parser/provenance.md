# Provenance — Native Parser Feasibility (Phase 01)

This file records **exactly** where every byte used in this experiment came from,
so that the proof of concept can be reproduced and audited. No file recorded here
is GPL-licensed pglast code.

## Baseline being matched

| Fact | Value | How verified |
| --- | --- | --- |
| Migrivex version | `0.2.0` | `pyproject.toml` |
| Parser dependency | `pglast==7.24` | `pyproject.toml` |
| pglast license | `GPL-3.0-or-later` | wheel `dist-info/METADATA` `License-Expression` |
| PostgreSQL grammar | 17.7 (`PG_VERSION_NUM 170007`) | `pglast.parser.get_postgresql_version()` → `(17, 7)` |
| Bundled libpg_query release | **`17-6.2.5`** (`VERSION = 6.2.5`) | pglast 7.24 sdist `libpg_query/Makefile`; `CHANGES.rst` |

## Sources used (all permissively licensed)

### 1. pglast 7.24 source distribution (retrieved, never modified, never linked)

- URL (immutable PyPI artifact):
  `https://files.pythonhosted.org/packages/25/01/78d46a9238627d64573773177bb241903bcd26a6158bfa5838fcaefff928/pglast-7.24.tar.gz`
- SHA-256 (computed locally): recorded in `build/source_hash.txt`.
- **What we extracted from it:** *only* the vendored `libpg_query/` subdirectory.
  The `libpg_query/` tree inside the pglast sdist is **upstream pganalyze
  libpg_query**, redistributed under libpg_query's own **BSD-3-Clause** license
  (its `LICENSE` file travels with it and is copied verbatim into
  `native/libpg_query/LICENSE`).
- **What we did NOT extract or use:** every `.py`, `.pyx`, `.pxd`, `.h` wrapper of
  pglast itself (i.e. the GPL pglast Python/Cython layer). The experiment never
  imports, copies, translates, or links any pglast source. pglast is used only as
  the **reference implementation** to compare output against at test time
  (`pglast.parser.parse_sql_json`), which is ordinary use of an installed tool,
  not derivation.

### 2. libpg_query components and their licenses

Inventory taken from `native/libpg_query/`:

| Component | Path | License |
| --- | --- | --- |
| libpg_query (pg_query.h, src/*.c, srcdata) | `native/libpg_query/` | BSD-3-Clause (pganalyze / Lukas Fittl) |
| PostgreSQL grammar + backend sources | `native/libpg_query/src/postgres/` | PostgreSQL License |
| protobuf-c (vendored) | `native/libpg_query/vendor/protobuf-c/` | BSD-2-Clause (Dave Benson et al.) |
| xxHash (vendored) | `native/libpg_query/vendor/xxhash/` | BSD-2-Clause (Yann Collet) |

The generated protobuf encoder/decoder (`protobuf/pg_query.pb-c.c`) is produced
by `protoc-c` from `protobuf/pg_query.proto`; it inherits the BSD-2-Clause of
protobuf-c and the BSD-3-Clause of libpg_query.

> Correction note: protobuf-c was previously classified BSD-3-Clause here; it is
> BSD-2-Clause per the vendored headers (`vendor/protobuf-c/protobuf-c.c`/`.h`,
> which also self-identify as "BSD-2-Clause"). Provenance, hashes and commit
> identification are unchanged by this documentation fix.

## Revisions

- **libpg_query:** release tag `17-6.2.5` on `pganalyze/libpg_query`.
- **PostgreSQL:** 17.7 sources, embedded by libpg_query at that tag.
- The pglast sdist bundles these sources verbatim; the version marker in
  `Makefile` (`VERSION = 6.2.5`, `PG_VERSION = 17.7`) is the authoritative pin.

## What this proves

Because `pg_query_parse()` from this tree emits JSON that is **byte-identical**
to `pglast.parser.parse_sql_json()`, the two produce the *same parse* from the
*same grammar*. The compatibility question therefore reduces to: can an
Apache-2.0-compatible binding layer around this BSD-licensed C library replace
pglast's GPL binding layer? See `README.md` for the verdict.
