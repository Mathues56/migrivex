# Native Parser — Architecture (Phase 02)

> **Status: experimental foundation.** Not wired into the six engines. `pglast`
> remains the production parser. Nothing here executes SQL or connects to a
> database.

## Purpose

`src/sql_toolkit/native_parser/` is an independent, typed binding to
**libpg_query 17-6.2.5** (BSD-3-Clause / PostgreSQL License) built from the
library's public C header and Protobuf schema. It exists so Migrivex can, in a
later phase, drop the GPL-licensed `pglast` wrapper without changing engine
behaviour. Phase 02 turns the Phase 01 proof of concept into a modular
foundation; it does not migrate the engines.

## Module map

| Module | Responsibility |
| --- | --- |
| `native_loader.py` | Explicit library discovery, loading, version/arch/ABI validation, C signatures, raw C calls, deterministic freeing. |
| `native_errors.py` | The error hierarchy (`NativeParserError` base; typed subclasses). |
| `native_binding.py` | ctypes structure mirrors of `pg_query.h`; imported by the loader and ABI tests. |
| `native_memory.py` | Ownership model documentation and an `owned_result` context manager. |
| `limits.py` | Verifiable input/output/node/depth limits and their documented limitations. |
| `ast_schema.py` | Loads the generated descriptor; builds node classes lazily; field specs. |
| `ast_enums.py` | Rebuilds `IntEnum`s from the schema (member names match pglast). |
| `ast_nodes.py` | The `Node` base class and the attribute contract. |
| `ast_builder.py` | JSON → typed tree (oneof collapse, repeated tuples, List unwrap, limits). |
| `parser.py` | Public API: `parse_sql`, `parse_sql_json`, `scan`, `split`, `fingerprint`, `is_utility_stmt`. |
| `scanner.py` | Decodes the scan protobuf without a protobuf runtime. |
| `source_locations.py` | Byte↔character offsets, line/column; no mis-normalising. |
| `parser_contract.py` | Declarative, test-backed statement of guarantees. |
| `capabilities.py` | Honest feature support levels. |
| `tools/generate_schema.py` | Development tool that derives `ast_schema.json` from `pg_query.proto`. |

`native_binding.py` holds only data layout; `native_memory.py` holds only the
ownership rule. Neither adds runtime indirection: the loader imports the structs
directly and uses the same `try/finally` freeing inline.

## Data flow

```
SQL text
  └─ native_loader.parse_raw (C: pg_query_parse)  → JSON bytes (freed)
       ├─ parser.parse_sql_json  → JSON str
       ├─ parser.parse_sql_json_document → dict
       └─ ast_builder.build (schema-driven) → tuple[RawStmt]  (typed nodes)
  └─ native_loader.scan_raw  (C: pg_query_scan) → protobuf → scanner.decode_scan_result
```

## Schema provenance

`ast_schema.json` is generated, not hand-written, from libpg_query's
`protobuf/pg_query.proto` by `tools/generate_schema.py`. The descriptor records
the source file name, its SHA-256, and the libpg_query version. The `.proto`
itself is **not** vendored into the package (AGENTS.md). See
`LICENSE_PROVENANCE.md`.

## Deliberate non-goals (Phase 02)

- No engine integration, no CLI/MCP changes.
- No deparse, comments, or PL/pgSQL (reported `UNSUPPORTED`).
- No concurrency guarantee; no memory-safety proof.
- No production build pipeline (the Phase 01 MSVC build is a test artifact).

## Where risk lives

- **Memory safety** is not proven; only coarse non-leak tests exist.
- **Scan** is correct but slow (pure-Python protobuf decode, ~43 ms/corpus).
- **Enum integers** intentionally differ from pglast (names match; integers do
  not). No engine reads them, but this must be revisited before integration.
