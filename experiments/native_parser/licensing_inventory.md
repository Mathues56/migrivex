# Licensing inventory — libpg_query 17-6.2.5

This inventory supports the claim that a direct libpg_query binding can be
Apache-2.0-compatible **without** any GPL component. It lists every source
component in `native/libpg_query/` and its license, and states what the PoC took
from each.

## Components

| Component | Files | License | License text / notice location | Copied into PoC? |
| --- | --- | --- | --- | --- |
| libpg_query core | `pg_query.h`, `src/*.c`, `srcdata/*.json` | **BSD-3-Clause** (includes the non-endorsement clause) | `native/libpg_query/LICENSE` (full text; Lukas Fittl; Duboce Labs, Inc. / pganalyze) | yes, unmodified |
| PostgreSQL backend/grammar | `src/postgres/*` | **PostgreSQL License** | `native/libpg_query/src/postgres/COPYRIGHT` (full text) + per-file "Portions Copyright … PostgreSQL Global Development Group" headers | yes, unmodified |
| protobuf-c | `vendor/protobuf-c/*` | **BSD-2-Clause** (2 conditions, no endorsement clause; the file's own `\copyright` tag says "BSD-2-Clause") | full license block in the headers of `vendor/protobuf-c/protobuf-c.c` and `.h` (Dave Benson and the protobuf-c authors) | yes, unmodified |
| xxHash | `vendor/xxhash/*` | **BSD-2-Clause** | full license block in the headers of `vendor/xxhash/xxhash.c` and `.h` (Yann Collet) | yes, unmodified |
| protobuf schema + codegen | `protobuf/pg_query.proto`, `pg_query.pb-c.[ch]` | BSD (inherits protobuf-c / libpg_query) | same notices as above | read for schema only |
| **pglast** (GPL layer) | *not present* | GPL-3.0-or-later | *not bundled* | **No — never touched** |

### Source of the PostgreSQL `COPYRIGHT` file

The `src/postgres/COPYRIGHT` file was **not** present in the pglast sdist that
supplied the vendored tree (the sdist strips it). It was restored **verbatim**
from the upstream release commit that the tree is pinned to:

- Repository: `pganalyze/libpg_query`
- Tag: `17-6.2.5`
- Commit: `c2c27b1e5b13584b594e5dee082f9d007b5e721b`
- URL: `https://raw.githubusercontent.com/pganalyze/libpg_query/c2c27b1e5b13584b594e5dee082f9d007b5e721b/src/postgres/COPYRIGHT`
- Verified: 1,198 bytes; Git blob SHA-1 `3b79b1b4ca0dbe0600e23f3b23fe5bffdd8675ac`, identical to that commit's tree entry; SHA-256 `5ed3ce5c9373dff7f98b1fae7a6c7ccd98df7d734d46d24c1bcebf1240be8307`.

### Source in the repository vs. packaged/binary distribution

Presence of these files in the repository is **source-code redistribution** when
the repository is published. Whether they also ship inside a wheel/sdist or a
prebuilt binary is a **separate** question; no binary is produced by this
experiment's committed inputs, and the production package does not import this
code.

## What the PoC authored

Everything under `bindings/` and `build/shim/` is original:

- `bindings/pg_native.py` — written from `pg_query.h` declarations.
- `bindings/ast_adapter.py` — written from `protobuf/pg_query.proto`.
- `build/shim/*` — four header shims, declarations only.

These files contain **no** pglast code and none was translated from it.

## Why this clears the GPL problem

- libpg_query and its embedded PostgreSQL grammar are BSD-3 / PostgreSQL
  License — both permissive and Apache-2.0-compatible.
- pglast is a *separate* Cython wrapper adding GPL-3.0. By binding to
  libpg_query directly, Migrivex would not link or import any GPL code.
- The pglast sdist was used only as a **source of the vendored libpg_query
  tree** (which is upstream BSD code, with its own LICENSE), and as a
  **reference at test time** to compare output. Neither is derivation of GPL
  code.

## Obligations that would carry into production

If libpg_query is shipped inside a Migrivex wheel:

- include libpg_query's BSD-3 text and the PostgreSQL License text in
  `THIRD_PARTY_NOTICES.md` and in the wheel;
- include protobuf-c BSD-2-Clause and xxHash BSD-2 texts (both already required by
  the vendored tree);
- retain copyright notices in the bundled source (if source is redistributed)
  and reproduce them in binary redistribution.

None of these are incompatible with Apache-2.0.

## Not covered here

- Whether libpg_query's `postgres_deparse.h` / plpgsql files (also BSD) can be
  built without the MSVC shim gaps — out of scope for Phase 01.
- A formal license review by counsel — this is an inventory, not legal advice,
  and no compatibility is declared final.
- Merely publishing the repository (which includes this vendored source)
  redeploys the source under its original licenses; it is not itself a legal
  clearance. The license review stays **pending**.
