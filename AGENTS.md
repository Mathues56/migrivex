# AGENTS.md

Guidance for AI coding agents working in this repository.

## Repository shape

    src/sql_toolkit/      Python package (src layout)
      cli.py              unified CLI, subcommand dispatch
      mcp_server.py       MCP stdio server (twelve tools)
      project.py          project and migration discovery
      postgres_ast.py     AST engine V2 (structural extraction)
      source_location.py  shared statement locator (lexer-based)
      dependency_graph.py object relationships
      context_optimizer.py budgeted context assembly
      error_engine.py     SQLSTATE classification
      error_memory.py     SQLite investigation memory
      incremental_cache.py cache with schema versioning
      migration_preflight.py static risk inspection
      security_engine.py  security declaration review
      docker_doctor.py    read-only Docker diagnostics
      paths.py            per-user data directory resolution
    tests/                unittest suites
    scripts/test_mcp.py   MCP protocol test
    examples/demo-shop/   synthetic fixture project

License: Apache-2.0 (`LICENSE`). Third-party dependency licenses, including
`pglast` (GPL-3.0-or-later), are recorded in `THIRD_PARTY_NOTICES.md`; do not
vendor third-party code into the package.

## Hard constraints

1. **Never execute SQL.** No database connection, no migration applied.
2. **Never read or modify private projects.** Work only in this repository.
3. **Do not invent metrics.** Report only what commands actually output.
4. **Do not add `# noqa` / `# nosec`** to make a gate pass.
5. **Do not weaken tests** to obtain approval.

## Verification commands

    .\.venv-audit\Scripts\python.exe -m ruff check src scripts tests --force-exclude
    .\.venv-audit\Scripts\python.exe scripts/check_bandit.py
    .\.venv\Scripts\python.exe -m sql_toolkit selftest
    .\.venv\Scripts\python.exe scripts/test_mcp.py
    .\.venv\Scripts\python.exe -m unittest discover -s tests -v

Expected: Ruff clean; Bandit 13 low findings (reviewed, `scripts/check_bandit.py`);
selftest 103/103; MCP 63 checks over twelve tools; unittest 2313 passing.

## Invariants to preserve

- Statement locations use `source_location.SourceLocator`; do not reintroduce
  `source.count("\n", 0, raw.stmt_location) + 1`.
- Cache payload shape changes require bumping `SCHEMA_VERSION`.
- Runtime data goes through `paths.py`, never the package directory.
- Internal imports are relative (`from .project import ...`); modules keep a
  script-mode shim so `python src/sql_toolkit/<module>.py` still works.
- Extracted objects always carry their evidence block.

## Style

Follow the existing formatting: two blank lines between top-level functions,
JSON output with `ensure_ascii=True`, no silent exception swallowing beyond
the documented `(OSError, ValueError)` boundaries.
