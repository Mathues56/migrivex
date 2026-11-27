# Contributing to Migrivex

Thanks for your interest. This project favors correctness over surface area.

## Development setup

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -e ".[dev]"

Run from a source checkout without installing:

    .\.venv\Scripts\python.exe -m sql_toolkit selftest

## Before opening a pull request

All of the following must pass:

    .\.venv-audit\Scripts\python.exe -m ruff check src scripts tests --force-exclude
    .\.venv\Scripts\python.exe src/sql_toolkit/cli.py selftest
    .\.venv\Scripts\python.exe scripts/test_mcp.py
    .\.venv\Scripts\python.exe -m unittest discover -s tests -v

Expected totals: 93 engine checks, 11 MCP checks and 52 `unittest` tests.

Ruff formatting follows `pyproject.toml`; do not add `# noqa` to silence a
rule. Fix the code or discuss the rule change in the pull request.

## Design rules

1. **Static only.** No SQL is executed and no database is contacted.
   Never add a feature that runs project SQL.
2. **Parser first.** Do not classify SQL with regular expressions. Use
   `pglast` for structure and `pglast.parser.scan` for trivia.
3. **No invented precision.** If the AST does not expose a field, report it
   as unverified or `coverage: "limited"` instead of guessing.
4. **Evidence is data.** Every extracted object must carry file, line,
   column, offset and its location source.
5. **Cache compatibility.** If the stored payload shape changes, bump
   `SCHEMA_VERSION` in `incremental_cache.py`.
6. **No secrets.** Notes and diagnostics must never echo credentials.

## Commit style

Short imperative subject line, then a body explaining *why*. Keep commits
focused. Do not commit generated caches, reports or virtual environments.

## Tests

New behavior needs a test. Regression tests live in `tests/test_regressions.py`
(behaviour contracts) and `tests/test_ast_v2.py` (structural coverage and
source location). Engine-level self-tests live inside each module and are run
by `migrivex selftest`; extend them when you add a capability.

## License

There is no project license yet. By contributing you agree that your
contribution may be distributed under the license the copyright holder
chooses later. Do not add third-party code with an incompatible license.
