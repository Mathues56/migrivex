# Developer CLI — Phase 02 Report

Configuration consumption. Phase 01 wrote `migrivex.json` but nothing read it;
this phase makes the file real and adds a command to inspect it. No engine,
contract, version or migration was changed.

## Commands

| Command | Purpose |
| --- | --- |
| `migrivex config [--project DIR] [--json]` | Show and validate `migrivex.json`, read-only. |

## Config consumption

- Engine commands (`project`, `ast`, `graph`, `index`, `inspect`, `diagnose`,
  `security`, `preflight`, `preflight-v2`, `context-v3`, `memory`) and `mcp`
  fill in `--project` from `./migrivex.json` when no `--project` was given.
- A single recorded migration directory is added as `--migrations` where the
  command accepts it (two or more stay ambiguous for the user to choose).
- An explicit `--project`/`--migrations` always wins; the config is only read
  from the current directory, never searched for up the tree.
- A present-but-invalid config stops an engine command with exit 1 rather
  than being trusted. Injected values are announced on stderr so JSON on
  stdout stays clean.

## Audit outcome

- **REUSE**: `configuration.load_config`, `config_path`, `serialization`,
  `diagnostics.Style`, the `cli.py` subprocess dispatch.
- **EXTEND**: `cli.py` gained `_apply_config_defaults` and `config` in
  `DEVELOPER_COMMANDS`; `commands.HANDLERS` gained `config`; `model.py` gained
  `ConfigReport`; `diagnostics.py` gained `render_config`;
  `scripts/check_bandit.py` B603 pin moved (finding unchanged).
- **NEW**: `developer/config_resolution.py`, `tests/test_developer_config.py`.

## Verification

| Check | Result |
| --- | --- |
| compileall | 0 |
| ruff | clean |
| unittest | **2177** (2147 prior + 30 new) |
| selftest | 103 / 103 |
| MCP regression | ok, 12 tools |
| bandit | 0 High, 0 Medium, 10 Low (reviewed; gate exit 0) |
| offline | no network on any default path |
| JSON output | no ANSI in `--json` |

## Honest limits

- The config is read from the current directory only, not a parent tree.
- `preflight-v2` and `context-v3` take no `--migrations` flag, so only
  `--project` is injected for them.
- `config` validates structure and directory existence; it does not yet
  influence engine behaviour beyond path defaults.

## Boundaries

Version 0.2.0 unchanged. No commit, push, tag change, or PyPI publication.
No SQL executed; no database contacted; no credentials collected; no telemetry.
