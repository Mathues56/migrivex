# Provenance audit — vendored `native/libpg_query/` (17-6.2.5)

**Status: `PROVENANCE_VERIFIED`** (with one documented, non-blocking caveat: the
`c2c27b1e…` commit is unsigned on GitHub — see §7).

**Audit date:** 2026-12-10
**Audit scope:** `experiments/native_parser/native/libpg_query/` (748 files,
16,535,465 bytes).
**Method:** byte-level SHA-256 comparison against the official PyPI sdist, and
Git blob SHA-1 comparison against the declared upstream commit tree. Nothing was
staged, committed, pushed, deleted, or modified in the repository.

---

## 1. Objective and scope

Resolve the missing original `pglast-7.24.tar.gz`, then prove — reproducibly —
which files under `native/libpg_query/` are

1. byte-identical to the distribution originally used,
2. byte-identical to the declared upstream commit,
3. modified locally, extra, missing, or generated,

and explain the 86-vs-83 C-file discrepancy. Only then state the audit status.

Everything below is derived from evidence reproduced *in this session*; no claim
rests on names, comments, or prior documentation alone.

---

## 2. Original distribution identified

| Item | Value | Source |
| --- | --- | --- |
| Distribution | `pglast-7.24.tar.gz` (sdist, 3,439,368 bytes) | PyPI JSON API `https://pypi.org/pypi/pglast/7.24/json` |
| Official URL | `https://files.pythonhosted.org/packages/25/01/78d46a9238627d64573773177bb241903bcd26a6158bfa5838fcaefff928/pglast-7.24.tar.gz` | same; matches URL already recorded in `provenance.md` |
| PyPI-published SHA-256 | `45a74abc7151158df0841c49a719f36c0e78a2ec74997ea3a857a29e58b5616d` | PyPI `digests.sha256` for the sdist |

The artifact was **not** present anywhere in the repository, temp, downloads, or
pip cache. It was downloaded once to an isolated directory
`%TEMP%\pglast724_audit\` (outside the project tree),
never linked, and not copied into the repo.

---

## 3. Hash expected vs calculated

| Artifact | Expected (recorded in `build/source_hash.txt`) | Calculated (this session) | Match |
| --- | --- | --- | --- |
| `pglast-7.24.tar.gz` | `45a74abc7151158df0841c49a719f36c0e78a2ec74997ea3a857a29e58b5616d` | `45a74abc7151158df0841c49a719f36c0e78a2ec74997ea3a857a29e58b5616d` | **YES** |
| `native/libpg_query/LICENSE` | `f9352c20940619a380a5e9f23cebe34d8f797cfbd747fc236a7a3e5fc8ef9b41` | `f9352c20940619a380a5e9f23cebe34d8f797cfbd747fc236a7a3e5fc8ef9b41` | **YES** |
| `protobuf/pg_query.proto` (claimed in `LICENSE_PROVENANCE.md`) | `e882f62573cc3c5ac075feea8c428b16e6a43b9b5107a7f4cd6240f8c66a8b34` | `e882f62573cc3c5ac075feea8c428b16e6a43b9b5107a7f4cd6240f8c66a8b34` | **YES** |

The sdist file count under its own `libpg_query/` matches the local tree
exactly: **748** files in both.

---

## 4. Upstream origin and commit verified

| Fact | Value | How verified |
| --- | --- | --- |
| Upstream project | `pganalyze/libpg_query` | `provenance.md`; GitHub API |
| Declared commit | `c2c27b1e5b13584b594e5dee082f9d007b5e721b` | commit exists via GitHub API |
| Commit message | `Release 17-6.2.5` | GitHub API `commits/{sha}` |
| Commit author date | 2026-09-30T18:26:08Z | GitHub API |
| Commit tree SHA | `664e7954186df555f2bdc852331949a9777edf6a` | GitHub API |
| GitHub signature verified | **False** | GitHub API `verification.verified` |
| `Makefile` pins | `VERSION = 6.2.5`, `PG_VERSION = 17.7`, `PG_VERSION_NUM = 170007`, `PROTOC_VERSION = 25.1` | local `Makefile` |

The tag name in the release commit is consistent with the pinned version. The
commit is **not cryptographically signed** on GitHub, so "commit identity" is
established by the API-returned tree content (which is what is compared below),
not by a GPG signature. This is the only reason the status includes a caveat.

---

## 5. File-by-file comparison result

### 5a. Against the pglast 7.24 sdist (SHA-256, content)

| Classification | Count |
| --- | ---: |
| IDENTICAL | **748** |
| MODIFIED | 0 |
| MISSING_LOCAL | 0 |
| EXTRA_LOCAL | 0 |
| UNRESOLVED | 0 |
| **Total** | **748** |

Every file in `native/libpg_query/` is byte-for-byte identical to the
corresponding file in the official pglast 7.24 sdist. There are **no locally
modified, extra, or missing files** relative to the distribution.

### 5b. Against upstream commit `c2c27b1e…` (Git blob SHA-1, content)

| Classification | Count |
| --- | ---: |
| MATCH_UPSTREAM | **748** |
| DIFFERS_FROM_UPSTREAM | 0 |
| LOCAL_ONLY | 0 |
| UPSTREAM_ONLY (not in the pglast sdist) | 249 |

Every local file matches the upstream commit's blob exactly. The 249
`UPSTREAM_ONLY` entries are files that **the pglast sdist itself does not
include** — they are absent from both the sdist and the local tree, so they are
not local omissions. Breakdown of the 249 upstream-only paths:

| Bucket | Count | Examples |
| --- | ---: | --- |
| `test/` (C harnesses, `.psql`, `testdata/`) | 212 | `test/*.c`, `test/sql/**` |
| `patches/` | 11 | `patches/*.patch` |
| `scripts/` (generators, Ruby) | 7 | `scripts/generate_*.rb` |
| `examples/` | 6 | `examples/simple.c` |
| `protobuf/` C++ output | 2 | `pg_query.pb.cc`, `pg_query.pb.h` |
| top-level + `src/postgres/COPYRIGHT`, `src/pg_query_outfuncs_protobuf_cpp.cc` | 10 | `README.md`, `CHANGELOG.md`, `Makefile.msvc`, `src/postgres/COPYRIGHT`, `testdata/fingerprint.json`, `tmp/.gitkeep` |
| `.github/` | 1 | `ci.yml` |

This is consistent with **pglast stripping the upstream `.c`/`.cc` test
harnesses, the Ruby/Perl code generators, and the PostgreSQL `COPYRIGHT` file**
when it repackages the tree. In particular, the absence of
`src/postgres/COPYRIGHT` is a property of the *sdist*, not of this experiment —
it is missing upstream-only, not local-only.

---

## 6. Generated / modified files

- **MODIFIED locally vs sdist:** none.
- **EXTRA locally vs sdist:** none.
- **GENERATED files present in the tree** (present in *both* sdist and upstream
  commit, unchanged by this project, identified by their own in-file headers):

| File | Generator (per file header) |
| --- | --- |
| `protobuf/pg_query.pb-c.c` | `protoc-c` from `protobuf/pg_query.proto` |
| `src/include/pg_query_{enum_defs,fingerprint_defs,outfuncs_conds,outfuncs_defs,readfuncs_conds,readfuncs_defs}.c` | `./scripts/generate_protobuf_and_funcs.rb` |
| `src/postgres/include/copyfuncs.{funcs,switch}.c`, `equalfuncs.{funcs,switch}.c` | `src/backend/nodes/gen_node_support.pl` |
| `src/postgres/src_backend_parser_gram.c`, `src_backend_parser_scan.c` | bison / flex (PostgreSQL build) |

These are upstream-generated artifacts, not project-generated. They are NOT
authored by this experiment. The only files *authored by this experiment* live
outside the vendored tree: `bindings/pg_native.py`,
`bindings/ast_adapter.py`, and `build/shim/*` (declarations only; documented in
`build/shim/README.md`).

---

## 7. The 86-vs-83 C-file discrepancy — resolved

Three different numbers appear in the project and all are now explained with
counted evidence. **None implies missing or modified source.**

### All `.c` files in the vendored tree: 86

| Directory | Count |
| --- | ---: |
| `src/` (non-recursive) | 18 |
| `src/include/` | 8 |
| `src/postgres/` (non-recursive) | 53 |
| `src/postgres/include/` | 4 |
| `protobuf/` (`pg_query.pb-c.c`) | 1 |
| `vendor/protobuf-c/` | 1 |
| `vendor/xxhash/` | 1 |
| **Total** | **86** |

### Files actually compiled: 74 (Windows MSVC) — matches Linux

`build/build_msvc.bat` compiles a **non-recursive** glob set:

```
src\*.c (18) + src\postgres\*.c (53) + vendor\protobuf-c\*.c (1)
           + vendor\xxhash\*.c (1) + protobuf\*.c (1) = 74 translation units
```

This is confirmed by `build/build.log` (74 source names) and by 74 `.obj` files
in `build/out/`. `scripts/native-parser/build_instrumented.sh` (the Linux path)
uses upstream's `Makefile`, whose `SRC_FILES` is the same 74-file set. **Both
platforms compile 74 units.**

### The "83" in `docs/native-parser/PHASE_03_1_REPORT.md`

That report's sentence reads "compiles every `.c` … (83 files: `src/*.c`, 57
`src/postgres/*.c`, protobuf-c, xxhash)". Its arithmetic is the recursive `src/`
subtree:

```
18 (src nonrec) + 8 (src/include) + 53 (src/postgres nonrec) + 4 (src/postgres/include)
= 83   ← and 57 = 53 + 4, so "57 src/postgres/*.c" = recursive postgres count
```

So **83 = every `.c` anywhere under `src/`**, counted recursively. It is a
*mislabelled description*: those 83 do **not** all get compiled — 12 of them
(the 8 in `src/include/` and 4 in `src/postgres/include/`) are `#include`d
fragments, not translation units. 83 is not a build count.

### The reconciliation

```
86 (all .c) = 83 (all .c under src/, recursive) + 1 protobuf-c + 1 xxhash + 1 pg_query.pb-c
74 (compiled) = 86 − 12 (the src/include + src/postgres/include fragments)
12 excluded = 8 (src/include/*.c) + 4 (src/postgres/include/*.c)   [all under src/]
```

Thus `86 − 74 = 12` and `83 − 74 = 9` is *not* the right subtraction, because the
83 already includes only the far-under-`src/` files; the correct view is that the
74 compiled units exclude all 12 `#include` fragments (8 in `src/include/` plus 4
in `src/postgres/include/`), and the 86 total adds the three vendor/protobuf
translation units to the 83 `src/` `.c` files.

### Exactly what is excluded and why

| File | Why not compiled |
| --- | --- |
| `src/include/pg_query_enum_defs.c`, `pg_query_fingerprint_conds.c`, `pg_query_fingerprint_defs.c`, `pg_query_json_helper.c`, `pg_query_outfuncs_conds.c`, `pg_query_outfuncs_defs.c`, `pg_query_readfuncs_conds.c`, `pg_query_readfuncs_defs.c` | `#include`d fragments used by the translation units in `src/*.c`; compiled as part of those, never stand-alone |
| `src/postgres/include/copyfuncs.funcs.c`, `copyfuncs.switch.c`, `equalfuncs.funcs.c`, `equalfuncs.switch.c` | Generated `#include` fragments for node copy/equal support; included by `src/postgres/src_backend_nodes_copyfuncs.c` / `..._equalfuncs.c` |

No translation unit is silently dropped: the 12 excluded files are `.c` files
used via `#include`, and the upstream `Makefile` and the MSVC batch use the
same non-recursive globs for exactly this reason.

---

## 8. License / notice inventory

| Component | Path | License | Notice present? |
| --- | --- | --- | --- |
| libpg_query core | `pg_query.h`, `src/*.c`, `srcdata/` | BSD-3-Clause (Lukas Fittl; Duboce Labs/pganalyze) | **Yes** — `native/libpg_query/LICENSE` (1,561 bytes, hash matches record) |
| PostgreSQL grammar/backend | `src/postgres/**` | PostgreSQL License | **Partial** — every affected header carries the standard "Portions Copyright … PostgreSQL Global Development Group" notice; the standalone `src/postgres/COPYRIGHT` is **absent because the pglast sdist strips it** (see §5b). Aggregated PostgreSQL License text is not currently reproduced in a dedicated project file. |
| protobuf-c | `vendor/protobuf-c/protobuf-c.c` | BSD-2-Clause (Dave Benson et al.) | **Yes** — full BSD-2-Clause text in the file header |
| xxHash | `vendor/xxhash/xxhash.c` | BSD-2-Clause (Yann Collet) | **Yes** — full BSD-2 text in the file header |
| Generated protobuf codec | `protobuf/pg_query.pb-c.c` | inherits protobuf-c (BSD-2-Clause) / libpg_query (BSD-3-Clause) | covered by the above |

> Correction note: protobuf-c was previously listed as BSD-3-Clause in this
> inventory; the vendored header (`protobuf-c.c`/`.h`) is BSD-2-Clause (two
> conditions, no non-endorsement clause, and its own `\copyright` tag says
> "BSD-2-Clause"). The provenance comparison, hashes and commit identification
> above are unaffected — this is a license-label correction only.

Project-level claims reviewed:

- `experiments/native_parser/licensing_inventory.md` and
  `docs/native-parser/LICENSE_PROVENANCE.md` correctly state the licenses and
  correctly disclaim that this is not legal advice. Their component→license
  mapping matches the file headers above.
- `THIRD_PARTY_NOTICES.md` (currently **modified, unstaged**) records pglast as
  GPL-3.0-or-later and now correctly states that in-process import creates a
  combined-work problem (`BLOCKED`). Its scope is the *runtime Python
  dependency tree*; it does **not** yet list libpg_query/protobuf-c/xxHash,
  because those are not shipped in the wheel today.

**Technical compatibility vs legal status (kept distinct):**

- *Apparent technical compatibility:* libpg_query BSD-3, PostgreSQL License,
  protobuf-c BSD-2, and xxHash BSD-2 are all permissive and compatible with
  Apache-2.0 redistribution **provided the notices and copyright texts are
  reproduced**. That is a redistribution obligation, not a legal sign-off.
- *Redistribution obligations:* BSD-3 and BSD-2 require retaining copyright +
  license text in source and binary redistributions; the PostgreSQL License is
  similarly permissive. Today these are satisfied in-source by the vendored
  files' own headers and `LICENSE`, but a shipped wheel would need the texts
  carried explicitly.
- *Legal review:* **pending.** No statement here certifies legal approval.

---

## 9. Limitations and unproven points

1. **Unsigned upstream commit.** `c2c27b1e…` has `verification.verified = false`
   on GitHub. Provenance of the *content* rests on the tree API blobs, not a GPG
   signature. A signed tag would strengthen this; none was checked.
2. **`src/postgres/COPYRIGHT` and PostgreSQL License text absent locally** —
   stripped by the pglast sdist, which is upstream-only (not a local deletion).
   The redistributed tree therefore relies on per-file "Portions Copyright"
   headers for PostgreSQL attribution. Reproducing the consolidated PostgreSQL
   License text before shipping is a documentation task, not a finding of
   provenance loss.
3. **`THIRD_PARTY_NOTICES.md` does not (yet) enumerate libpg_query et al.** —
   correct for the current wheel (they are not shipped), but a gap the moment
   any native binary is bundled.
4. **Build reproducibility was checked structurally, not re-executed.** The 74
   compiled units are confirmed from `build.log` and the 74 `.obj` files
   already present; this audit did not rerun MSVC or the Linux make. Rebuilding
   from the verified tree is expected to reproduce but was not re-run here.
5. **Only the sdist `libpg_query/` tree is covered.** pglast's own GPL Cython
   layer was not compared (out of scope; project claims it was never extracted).

---

## 10. Conclusion

- The original distribution **was found** (official PyPI sdist) and its SHA-256
  **matches the recorded hash exactly**.
- All **748** vendored files are **byte-identical** to that sdist: 0 modified,
  0 extra, 0 missing, 0 unresolved.
- All **748** files are also **byte-identical to upstream commit
  `c2c27b1e…` ("Release 17-6.2.5")**; the 249 files upstream has but the
  vendored tree lacks are exactly those the pglast sdist omits.
- Generated files are upstream-generated (protoc-c, the Ruby/Perl generators,
  bison/flex), not locally generated; the project authored only
  `bindings/*` and `build/shim/*` outside the tree.
- The **86-vs-83** gap is fully explained: 86 = all `.c`; 83 = all `.c` under
  `src/` recursively (misdescribed as "compiled"); **74** = actual translation
  units compiled on both Windows and Linux (86 − 12 `#include` fragments).
- Licenses are present and consistent with the documentation; redistribution
  obligations are real but Apache-2.0-compatible; **legal review remains
  pending** and is not claimed here.

**Audit status: `PROVENANCE_VERIFIED`**, on the evidence above, with the
unsigned-commit caveat in §9.1 and the two documentation follow-ups in §9.2–9.3
noted but not blocking.

---

## Appendix — reproduction commands

```powershell
# 1. Fetch PyPI metadata and check the published sdist digest
$d = Invoke-RestMethod "https://pypi.org/pypi/pglast/7.24/json"
$d.urls | ? packagetype -eq 'sdist' | % { $_.filename; $_.digests.sha256 }

# 2. Download to an isolated temp dir and hash
Invoke-WebRequest "<sdist url>" -OutFile "$env:TEMP\pglast724_audit\pglast-7.24.tar.gz"
(Get-FileHash "$env:TEMP\pglast724_audit\pglast-7.24.tar.gz" -Algorithm SHA256).Hash

# 3. Extract, then per-file SHA-256 vs local (compare.py) and
#    Git blob SHA-1 vs the upstream commit tree (compare_upstream.py)
```
