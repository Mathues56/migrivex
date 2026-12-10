# Native Parser — Binding API

The public surface of `src/sql_toolkit/native_parser/`. This is experimental;
no engine uses it yet.

## Opening a parser

```python
from sql_toolkit.native_parser import open_parser

parser = open_parser()                 # reads MIGRIVEX_PG_QUERY_LIBRARY
parser = open_parser("/path/to/pg_query.dll")   # explicit path wins
```

`open_parser` loads the **schema** immediately (fails fast if
`ast_schema.json` is missing) but loads the **library lazily**, on first use.
A missing library therefore raises at the first parse with a clear message.

### Library discovery rules

- Explicit argument, then the `MIGRIVEX_PG_QUERY_LIBRARY` environment variable.
- **No** scan of the current directory or `PATH`. A DLL dropped into the working
  directory is never loaded implicitly (security).
- **No** automatic download.
- **No** silent fallback to pglast.

If nothing is configured:

```text
NativeLibraryNotFound: No libpg_query library configured. Pass an explicit path
or set MIGRIVEX_PG_QUERY_LIBRARY to a libpg_query build for this platform.
```

### Validation on load

When the library is first used, the loader checks:

1. Python pointer size matches the platform architecture (`NativeABIError`).
2. The required symbols exist (`pg_query_parse`, `pg_query_scan`, …).
3. A parse of empty input reports grammar version **170007** (PostgreSQL 17.7).
   A mismatch raises `NativeVersionMismatch` and tells you to regenerate the
   schema.

## Methods

| Method | Returns | pglast equivalent |
| --- | --- | --- |
| `parse_sql_json(sql)` | JSON text | `pglast.parser.parse_sql_json` |
| `parse_sql(sql)` | `tuple[RawStmt]` of typed nodes | `pglast.parse_sql` |
| `scan(sql)` | `list[Token]` | `pglast.parser.scan` |
| `split(sql)` | `tuple[str, ...]` | `pglast.parser.split` |
| `fingerprint(sql)` | fingerprint hex string | `pglast.parser.fingerprint` |
| `is_utility_stmt(sql)` | `bool` | *(none in pglast)* |

`Token` has `start`, `end` (both **character** offsets, `end` inclusive),
`name`, `kind` — the same fields as pglast's `Token`.

## Errors

All native failures derive from `NativeParserError`:

| Error | When |
| --- | --- |
| `NativeLibraryNotFound` | no path configured / path missing |
| `NativeLibraryError` | load failed or library unusable |
| `NativeVersionMismatch` | grammar version is not 17.7 |
| `NativeABIError` | missing symbol or pointer-size mismatch |
| `NativeParseError` | invalid SQL; has `.message`, `.cursorpos` (1-based char) |
| `NativeInputLimitError` | input exceeds `Limits.max_input_bytes` |
| `NativeOutputLimitError` | JSON exceeds `Limits.max_output_bytes` |
| `NativeDepthLimitError` | tree exceeds `Limits.max_depth` |
| `NativeNodeLimitError` | tree exceeds `Limits.max_nodes` |

`NativeParseError` carries `message`, `cursorpos`, `lineno`, `funcname`,
`filename`, `context`. `cursorpos` is 1-based and equals `pglast_index + 1`.

## Limits

```python
from sql_toolkit.native_parser import Limits, DEFAULT_LIMITS, NativeParser
from sql_toolkit.native_parser.native_loader import discover_library

parser = NativeParser(discover_library(), limits=Limits(max_input_bytes=1_000_000))
```

See `RESOURCE_LIMITS.md` for what each limit does and does **not** guarantee.

## Capabilities

```python
from sql_toolkit.native_parser import PRODUCTION_SAFE

PRODUCTION_SAFE.level("parse_sql")        # "experimental"
PRODUCTION_SAFE.supports("deparse")       # False
PRODUCTION_SAFE.production_safe           # False (Phase 02)
```

## Building the library

The Phase 01 MSVC build is a **test artifact**, not a distribution artifact:

```bash
experiments/native_parser/build/build_msvc.bat   # Windows/MSVC
```

For other platforms, build upstream libpg_query with its own `make`. See
`experiments/native_parser/build/distribution_research.md`.

## What is deliberately absent

`deparse`, `comments`, `plpgsql`, and a visitor/transformer API are not
implemented and are reported `UNSUPPORTED`. They are recorded in
`capabilities.py`, not stubbed.
