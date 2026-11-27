# Changelog

All notable changes to this project are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This project uses [Semantic Versioning](https://semver.org/). Because 0.1.0
is the initial development release, the public API may still change.

## [0.1.1] - 2026-11-27

### Added
- Installable Python package.
- Migrivex and Migrivex MCP entry points.
- Seven packaging and isolation tests.
- GitHub Actions validation matrix.
- Security and contribution documentation.
- Adaptive light and dark visual identity.

### Improved
- PostgreSQL AST analysis.
- Package-relative imports.
- Local cache and memory isolation.
- Dependency reproducibility.
- Technical documentation.

### Validation
- 93 core engine checks.
- 52 unit tests.
- 11 MCP integration checks.
- Wheel and source distribution validated.

### Known limitations
- Static analysis only.
- Limited SQL semantic coverage.
- Token and latency benchmarks pending.
- Residual security risks documented in SECURITY.md.

## [Unreleased]

## [0.1.0] - 2026-11-27

Initial development release.

### Added

- **PostgreSQL AST V2** (`postgres_ast.py`): structural extraction for
  tables, columns, primary keys, foreign keys, unique and check
  constraints, indexes (including expression indexes), views, materialized
  views, functions, procedures, triggers, sequences, enums, extensions,
  policies, schemas, ALTER TABLE and DROP.
- **Source Location Intelligence** (`source_location.py`): statement
  line/column/offset resolved from `pglast.parser.scan` tokens, with an
  explicit fallback to `stmt_location` when the lexer cannot locate a
  token.
- Evidence block on every extracted object (`line`, `column`, `offset`,
  `statement_type`, `evidence.location_source`, `evidence.reported_offset`).
- Per-user data directory for cache and investigation memory
  (`paths.py`), overridable with `MIGRIVEX_DATA_DIR`.
- Package metadata (`pyproject.toml`, setuptools, `src` layout).
- Console scripts `migrivex` and `migrivex-mcp`; `python -m sql_toolkit`.
- Reproducible Ruff configuration in `pyproject.toml`.
- Project documents: `SECURITY.md`, `CONTRIBUTING.md`, `ROADMAP.md`,
  `AGENTS.md`, `CHANGELOG.md`, issue and pull-request templates, CI.

### Changed

- Internal imports use the `sql_toolkit` package; the modules still run as
  scripts through a compatibility shim.
- Cache records carry `schema_version = 2`; incompatible records are
  treated as cache misses. `engine_signature` now includes
  `source_location.py` and the schema version.
- Dependency graph, security engine and migration preflight consume the
  shared locator and emit `column`, `offset` and `location_source`.

### Fixed

- Statement line numbers were reported one or more lines early because
  `stmt_location` points at preceding whitespace or comments.
- Ruff findings from the prior pass (B023 loop binding, SIM102, RUF059,
  PLW1510, ISC004, PIE810) are resolved without suppressing rules.

### Security

- Reviewed Bandit `B404`/`B603` findings in `cli.py` and
  `docker_doctor.py`; both use fixed executables, `shell=False`, explicit
  timeouts and inspected exit codes. Residual `PATH` risk for Docker is
  documented in `SECURITY.md`.
