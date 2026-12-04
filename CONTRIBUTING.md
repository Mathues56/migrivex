# Contributing to Migrivex

Thanks for your interest. This project favors correctness over surface area.

## Development setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

The `dev` extra installs `bandit`, `pip-audit`, `ruff`, `build`, `twine` and
`detect-secrets`. Run from a source checkout without installing:

```powershell
.\.venv\Scripts\python.exe -m sql_toolkit selftest
```

## Project structure

```
src/sql_toolkit/        the package (six engines + cli + mcp_server)
  postgres_ast.py       Engine 01 (AST)          dependency_graph_v2.py  Engine 02
  security_v2/          Engine 03                preflight_v2/           Engine 04
  context_v3/           Engine 05                error_v2/               Engine 06
  developer/            doctor, info, init, config, cache, mcp setup/status/doctor/tools
  ci/                   migrivex ci (GitHub Action support)
tests/                  unittest suites, synthetic fixtures only
evaluation/             reproducible evaluation framework (dev-only, not packaged)
docs/                   documentation (see docs/README.md)
scripts/                quality gates and generators
```

## Before opening a pull request

All of the following must pass with exit code `0`:

```powershell
.\.venv\Scripts\python.exe -m compileall -q src/sql_toolkit
.\.venv\Scripts\python.exe -m ruff check src tests scripts evaluation
.\.venv\Scripts\python.exe scripts/check_bandit.py
.\.venv\Scripts\python.exe -m sql_toolkit selftest
.\.venv\Scripts\python.exe scripts/test_mcp.py
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe scripts/check_docs.py
```

Expected (current development baseline): Ruff clean; 103 selftests; MCP
regression over 12 tools; 2,313 unit tests; Bandit gate green (17 reviewed low
findings). These are the dev numbers; the README visual metrics state the
**v0.2.0 release** numbers and are intentionally different.

Ruff formatting follows `pyproject.toml`; do not add `# noqa` to silence a
rule. Fix the code or discuss the rule change in the pull request.

## Design rules (preserve these contractions)

1. **Static only.** No SQL is executed and no database is contacted. Never add
   a feature that runs project SQL.
2. **Parser first.** Do not classify SQL with regular expressions. Use
   `pglast` for structure and `pglast.parser.scan` for trivia.
3. **No invented precision.** If the AST does not expose a field, report it as
   unverified or `coverage: "limited"` instead of guessing.
4. **Evidence is data.** Every extracted object must carry file, line, column,
   offset and its location source.
5. **Cache compatibility.** If the stored payload shape changes, bump
   `SCHEMA_VERSION` in `incremental_cache.py`.
6. **Contracts are versioned.** Engine JSON contracts carry a schema version;
   changing a payload shape requires a documented version bump and updated
   validation, not a silent edit.
7. **No secrets.** Notes and diagnostics must never echo credentials.

## Tests and fixtures

- New behavior needs a test. Regression tests live in
  `tests/test_regressions.py`; structural coverage in `tests/test_ast_v2.py`.
- Engine self-tests live inside each module and are run by
  `migrivex selftest`; extend them when you add a capability.
- **Use synthetic fixtures.** Do not add private migrations, real credentials
  or production dumps. The CI and evaluation suites build throwaway Git
  repositories and temporary projects.

## Reproducibility

- Pin anything you fetch (commit SHA, content hash). Do not depend on a moving
  branch for a result you report.
- Evaluation results are reproducible from a pinned checkout; see
  `docs/evaluation/REPRODUCIBILITY.md`.

## Security

- Report vulnerabilities privately to the maintainer rather than in a public
  issue. See `SECURITY.md`.
- Never print credentials, tokens or connection strings in notes or
  diagnostics.

## Commit style

Short imperative subject line, then a body explaining *why*. Keep commits
focused. Do not commit generated caches, reports, virtual environments, cloned
repositories or `dist/` artifacts.

## Pull requests

- Keep a pull request focused on one change.
- Describe the *why* and how you validated it (commands run, results).
- Do not reduce the quality gate to make a change pass.

## License

Migrivex is licensed under the **Apache License 2.0** (see `LICENSE`). By
submitting a contribution you agree that it is licensed under the same terms
(Apache-2.0), including the patent grant in Section 3. Do not add third-party
code with an incompatible license; if a dependency is not Apache-2.0
compatible, document it in `THIRD_PARTY_NOTICES.md` and raise it in the pull
request before merging.

The copyright holder retains the right to confirm ownership of contributed
code before any public distribution.
