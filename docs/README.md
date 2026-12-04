# Migrivex documentation

Local PostgreSQL intelligence for developers and AI coding agents. Six static
engines over your migration history, exposed through a CLI, a Python API and an
MCP server — plus a GitHub Action and a reproducible evaluation framework.

Nothing here executes SQL or contacts a database.

This page is the map. Start with **Getting Started**, then pick the area you
need.

## Getting Started

| Document | What it covers |
| --- | --- |
| [Installation](developer-experience/INSTALLATION.md) | Requirements, wheel and source install, verifying the install |
| [First project](../README.md#quick-start) | A first command on the bundled Demo Shop example |
| [Project setup](developer-experience/PROJECT_SETUP.md) | `migrivex init` and the `migrivex.json` contract |
| [Doctor](developer-experience/DOCTOR.md) | `migrivex doctor` and `migrivex info` |
| [Troubleshooting](developer-experience/TROUBLESHOOTING.md) | Common errors and how to resolve them |

## Integrations

| Document | What it covers |
| --- | --- |
| [MCP overview](developer-experience/MCP_SETUP.md) | Configuring an MCP client for the stdio server |
| [MCP clients](developer-experience/MCP_CLIENTS.md) | Claude Code, OpenAI Codex, VS Code, generic clients |
| [MCP status](developer-experience/MCP_STATUS.md) | `mcp status` and `mcp tools` |
| [MCP doctor](developer-experience/MCP_DOCTOR.md) | A bounded JSON-RPC handshake |
| [MCP tools reference](reference/MCP_TOOLS.md) | The twelve registered tools |
| [GitHub Action](developer-experience/GITHUB_ACTION.md) | CI review of changed migrations |
| [CI policy](developer-experience/CI_POLICY.md) | `report-only`, `fail-on-high`, `fail-on-critical` |
| [SARIF](developer-experience/SARIF.md) | SARIF 2.1.0 export |

## Technical Reference

| Document | What it covers |
| --- | --- |
| [CLI reference](reference/CLI.md) | Every command, flag, default and exit code |
| [Configuration reference](reference/CONFIGURATION.md) | `migrivex.json` fields and resolution |
| [Engineering overview](V2_ARCHITECTURE_OVERVIEW.md) | How the six engines fit together |
| [Engine 01 — PostgreSQL AST](engines/01-postgresql-ast.md) | Structural extraction with evidence |
| [Engine 02 — Dependency Graph](engines/02-dependency-graph.md) | Typed edges, impact, cycles |
| [Engine 03 — Security Intelligence](engines/03-security-intelligence.md) | Declared roles, RLS, privileges |
| [Engine 04 — Migration Preflight](engines/04-migration-preflight.md) | Candidate operation risk |
| [Engine 05 — Context Optimizer](engines/05-context-optimizer.md) | Bounded, verified context |
| [Engine 06 — Error Intelligence](engines/06-error-intelligence.md) | SQLSTATE and root-cause hypotheses |

## Trust & Engineering

| Document | What it covers |
| --- | --- |
| [Security policy](../SECURITY.md) | Threat model, reviewed Bandit findings, residual risk |
| [Evaluation methodology](evaluation/METHODOLOGY.md) | How the engines are measured |
| [Evaluation datasets](evaluation/DATASETS.md) | Pinned, licensed datasets |
| [Evaluation metrics](evaluation/METRICS.md) | Precision, recall, coverage, determinism |
| [Evaluation limitations](evaluation/LIMITATIONS.md) | What the numbers do and do not mean |
| [Contributing](../CONTRIBUTING.md) | Setup, conventions, quality gate |
| [License](../LICENSE) | Apache License 2.0 |
| [Third-party notices](../THIRD_PARTY_NOTICES.md) | Dependency licenses, incl. pglast (GPL-3.0-or-later) |
| [Changelog](../CHANGELOG.md) | Release history |
| [Roadmap](../ROADMAP.md) | Intent, not commitment |
| [Release readiness](release/V030_READINESS.md) | Pre-release checklist for v0.3.0 |

## Historical reports

The per-engine and per-phase reports (`docs/context-v3/`, `docs/error-v2/`,
`docs/preflight-v2/`, `docs/developer-experience/PHASE_*.md`,
`docs/V2_*_REPORT.md`) are preserved as written. They record the conditions of
the time and are not rewritten when newer numbers appear.

## Notes on versions

The bundled visual assets and the README `metrics` image state the **v0.2.0**
release numbers (2,226 verified checks, 2,060 unit tests). Current development
figures live in `AGENTS.md` and the changelog's Unreleased section; the two are
deliberately distinct.
