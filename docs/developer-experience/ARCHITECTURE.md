# Developer Experience — Architecture (Phase 01)

The developer layer is an independent package under
`src/sql_toolkit/developer/`. It adds diagnostics and setup tooling **around**
the six engines. It never imports into, rewrites or re-implements an engine:
the developer layer depends on the engines, not the other way round.

## Modules

| Module | Responsibility |
| --- | --- |
| `model.py` | Immutable contracts: `CheckResult`, `CheckState`, `DoctorReport`, `EngineCapability`, `DetectedProject`, `InitPlan`, `CacheSummary`, `DistributionInfo`. |
| `environment.py` | Offline checks: interpreter, package metadata, required/optional dependencies, parser, engine importability, MCP library, terminal colour, project directory. |
| `capabilities.py` | Live discovery of engines, CLI commands, MCP tools (by building the server's registry), optional dependencies and contracts. |
| `doctor.py` | Orchestrates checks; shallow path is fast, `--deep` runs bounded functional probes. |
| `configuration.py` | The `migrivex.json` contract, validated reads and atomic writes. |
| `project_setup.py` | Evidence-driven layout detection and `init` planning. |
| `config_resolution.py` | Config inspection and `--project`/`--migrations` defaulting (Phase 02). |
| `cache_diagnostics.py` | Read-only summary of the on-disk cache. |
| `distribution.py` | Installed distribution metadata (no network). |
| `mcp_setup.py` | STDIO config proposals for Claude Code, Codex and VS Code. |
| `mcp_runtime.py` | Live tool registry and a bounded JSON-RPC handshake probe (Phase 03). |
| `mcp_commands.py` | `mcp setup|status|doctor|tools` handlers (Phase 03). |
| `diagnostics.py` | Terminal presentation: colour policy, renderers. |
| `serialization.py` | Deterministic, bounded JSON. |
| `commands.py` | Argument parsing and exit codes for each command. |

## Reuse / extend / new (audit outcome)

| Component | Status | Note |
| --- | --- | --- |
| `cli.py` dispatch | **EXTEND** | Added `DEVELOPER_COMMANDS`, dispatched in-process. |
| `docker_doctor.py` | **REUSE** | Preserved; now reachable as `doctor-docker` so `doctor` is free. |
| `paths.py` | **REUSE** | Cache location and platform conventions reused directly. |
| `project.py` (`DEFAULT_DIRECTORIES`) | **REUSE** | Layout names reused for detection. |
| `mcp_server.create_server` | **REUSE** | Built in a temp dir to read the live tool registry. |
| Environment checks | **NEW** | No prior implementation. |
| Doctor / info / init / cache / mcp-setup | **NEW** | No prior implementation. |
| Project config contract | **NEW** | Minimal, additive; no engine reads it yet. |

## Trust model

- Engines and their contracts are untouched.
- The doctor treats installed metadata and modules as observations, never as
  guarantees: import is reported as `imported`, not `functional`.
- Config files are untrusted: parsed as data, never executed, validated before
  use, and written atomically.
- Nothing accesses the network, collects credentials or sends telemetry.

## Data flow

```text
migrivex doctor  -> environment checks (+ optional deep probes) -> report
migrivex info    -> capabilities (live registries)               -> report
migrivex init    -> detection -> plan -> [--apply] atomic write
migrivex config  -> validate migrivex.json (read-only)          -> report
engine commands  -> config_resolution fills --project/--migrations
migrivex cache   -> read-only cache scan                         -> summary
migrivex mcp-setup -> per-client STDIO config (printed, not written)
migrivex mcp setup  -> one client's config; --write FILE must be opt-in
migrivex mcp status -> server availability vs client connection (separate)
migrivex mcp doctor -> controlled subprocess handshake (initialize + tools/list)
migrivex mcp tools  -> catalog read from the live server registry
```
