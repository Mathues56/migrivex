# Legal Review Packet — V3.2.3

**Status: `LEGAL_REVIEW_BLOCKED`.**

This document is an **evidence packet for external legal review**, not a legal
opinion. It records factual licensing facts and open questions. It does **not**
declare that the GPL question is resolved, that Apache-2.0 is validated for
distribution, or that the project is ready for publication.

Nothing here modifies `THIRD_PARTY_NOTICES.md` or
`docs/release/V030_READINESS.md`; those remain the operative compliance records.

---

## A. Relevant dependencies

| Component | Role | Where |
| --- | --- | --- |
| **pglast** | Production parser (Python/Cython binding) | Installed dependency, compiled `pglast` 7.24 |
| **libpg_query** | C library the Native Parser experiment binds to | Vendored under `experiments/native_parser/native/libpg_query/` |
| **PostgreSQL source** | Grammar + backend sources embedded in libpg_query | `.../libpg_query/src/postgres/**` |
| **protobuf-c** | Vendored, used by libpg_query for its protobuf codec | `.../libpg_query/vendor/protobuf-c/` |
| **xxHash** | Vendored hashing used by libpg_query | `.../libpg_query/vendor/xxhash/` |
| **mcp**, **pydantic**, **anyio**, **starlette/uvicorn**, etc. | Runtime/transitive dependencies | See `THIRD_PARTY_NOTICES.md` |

## B. Evidence

### Versions and declared licenses

| Component | Version | License (observed) | Evidence |
| --- | --- | --- | --- |
| pglast | 7.24 | **GPL-3.0-or-later** | `importlib.metadata` `License-Expression`; `pglast-7.24.dist-info/METADATA` |
| libpg_query | 17-6.2.5 | **BSD-3-Clause** | `.../libpg_query/LICENSE` |
| PostgreSQL (embedded) | 17.7 (`PG_VERSION_NUM 170007`) | **PostgreSQL License** | `.../libpg_query/src/postgres/COPYRIGHT` + per-file "Portions Copyright … PostgreSQL Global Development Group" headers |
| protobuf-c (vendored) | header tag 2008-2014 | **BSD-2-Clause** | `vendor/protobuf-c/protobuf-c.c` (`\copyright … BSD-2-Clause`) |
| xxHash (vendored) | header tag 2012-2020 | **BSD-2-Clause** | `vendor/xxhash/xxhash.c` ("BSD 2-Clause License") |

### File hashes (integrity)

| File | SHA-256 |
| --- | --- |
| `.../libpg_query/LICENSE` | `f9352c20940619a380a5e9f23cebe34d8f797cfbd747fc236a7a3e5fc8ef9b41` |
| `.../libpg_query/src/postgres/COPYRIGHT` | `5ed3ce5c9373dff7f98b1fae7a6c7ccd98df7d734d46d24c1bcebf1240be8307` |
| pglast 7.24 sdist `pglast-7.24.tar.gz` | `45a74abc7151158df0841c49a719f36c0e78a2ec74997ea3a857a29e58b5616d` |

### Origin

- libpg_query tree is a **verbatim copy** of the `libpg_query/` directory inside
  the pglast 7.24 sdist, itself upstream `pganalyze/libpg_query` at commit
  `c2c27b1e5b13584b594e5dee082f9d007b5e721b` (tag `17-6.2.5`). Verified by
  byte-for-byte comparison (748 files) — see
  `experiments/native_parser/provenance_audit_report.md`.
- `src/postgres/COPYRIGHT` was restored verbatim from that commit (the pglast
  sdist strips it).

### Attributions and notice files included

- `experiments/native_parser/native/libpg_query/LICENSE` (BSD-3 text).
- `.../src/postgres/COPYRIGHT` (PostgreSQL License text).
- protobuf-c and xxHash full license blocks in their `.c`/`.h` headers.
- 439 PostgreSQL files carry "Portions Copyright … PostgreSQL Global Development
  Group" headers.

### Build vs runtime dependencies

- **Runtime (Python):** `mcp`, `pglast` (declared in `pyproject.toml`).
- **Build (Native Parser only):** MSVC on Windows / clang+make on POSIX; no
  external runtime library beyond the C standard library (libpg_query vendors
  protobuf-c and xxHash).
- The production wheel does **not** ship libpg_query binaries.

## C. Architectural relationship (factual)

- **pglast is the current production backend.** Migrivex imports it in-process.
- A `ParserBackend` boundary (`src/sql_toolkit/parser_backend/`) was created as
  an internal abstraction; its only implemented backend is `pglast`.
- The **Native Parser remains experimental**; it is **not** imported by any
  production engine and is **not** active as a backend.
- **libpg_query is not active in production.**
- **The current distribution still depends on pglast.**

## D. Questions for legal analysis (not answered here)

1. Is the current distribution (Apache-2.0 Migrivex + in-process GPL-3.0 pglast)
   compatible with distributing Migrivex under Apache-2.0?
2. What is the legal nature of the pglast GPL dependency when imported at
   runtime by an Apache-2.0 program?
3. What are the implications of distributing the two together (bundled env,
   container, wheel) versus requiring separate installation?
4. Where is the boundary between an "independent component" and a "dependency"
   for license-combination purposes?
5. What notice and attribution obligations apply to the current distribution?
6. If the project later migrates to libpg_query (BSD-3) and drops pglast, what
   obligations remain?
7. What obligations arise from redistributing the vendored PostgreSQL source,
   protobuf-c (BSD-2) and xxHash (BSD-2)?

## E. Limits

This packet does **not** assert that:

- the GPL problem is resolved;
- the Native Parser automatically removes third-party obligations;
- Apache-2.0 distribution is validated;
- the project is legally ready for publication.

**Legal review remains required.** `THIRD_PARTY_NOTICES.md` and
`docs/release/V030_READINESS.md` are unchanged and remain authoritative.
