# Developer Experience — Phase 01 Report

Installation Intelligence: an offline, stdlib-only developer layer around the
six engines. No engine, contract, migration or version was changed.

## Commands added

| Command | Purpose |
| --- | --- |
| `migrivex doctor [--json] [--deep] [--project DIR]` | Local health report. |
| `migrivex info [--json]` | Engines, commands, MCP tools, contracts. |
| `migrivex init [--project DIR] [--migrations DIR] [--apply] [--json]` | Detect layout; propose/write `migrivex.json`. |
| `migrivex cache [--json]` | Read-only cache summary. |
| `migrivex mcp-setup [--project DIR] [--json]` | STDIO config for Claude Code, Codex, VS Code. |

`migrivex doctor-docker` preserves the former Docker doctor under a clear name;
`migrivex doctor` is now the installation doctor.

## Audit outcome

- **REUSE**: `paths.py`, `project.DEFAULT_DIRECTORIES`, `docker_doctor.py`,
  `mcp_server.create_server` (for tool discovery), the CLI dispatch table.
- **EXTEND**: `cli.py` gained `DEVELOPER_COMMANDS`; `check_bandit.py` baseline
  gained two reviewed B105 entries; `SECURITY.md` count updated.
- **NEW**: the whole `sql_toolkit.developer` package (11 modules) plus
  `tests/test_developer_experience.py`.

## Verification

| Check | Result |
| --- | --- |
| compileall | 0 |
| ruff | clean |
| unittest | **2147** (2060 prior + 87 new) |
| selftest | 103 / 103 |
| MCP regression | 63 checks, 12 tools |
| bandit | 0 High, 0 Medium, 10 Low (reviewed; gate exit 0) |
| pip check | clean |
| wheel + sdist | built; twine PASSED |
| isolated install | 0.2.0; doctor/info/init verified; no tiktoken |
| offline | no network on any default path |
| paths with spaces / Unicode | init and doctor verified |
| JSON output | no ANSI in any `--json` |

## Honest limits

- Import ≠ function: only `--deep` probes engines, and only two engines have a
  deep probe.
- `migrivex.json` is written but not yet consumed by the engines.
- macOS untested; PyPI availability unverified and publication not performed.

## Boundaries

Version 0.2.0 unchanged. No commit, push, tag change, or PyPI publication.
No SQL executed; no database contacted; no credentials collected; no telemetry.
