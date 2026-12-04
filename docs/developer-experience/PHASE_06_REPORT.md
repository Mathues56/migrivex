# Developer Experience — Phase 06 Report

Developer Documentation & Release Readiness. Consolidates the work of Phases
01–05 into a navigable, verified documentation set and a v0.3.0 readiness
review. **No functionality was added.** Version stays **0.2.0**; no tag,
release or publication.

## Documentation architecture

Four areas, indexed in `docs/README.md`:

| Area | Home |
| --- | --- |
| Getting Started | `docs/getting-started/`, `docs/developer-experience/INSTALLATION.md` |
| Integrations | `docs/developer-experience/MCP_*.md`, `GITHUB_ACTION.md`, `CI_POLICY.md`, `SARIF.md`, `docs/reference/MCP_TOOLS.md` |
| Technical Reference | `docs/reference/CLI.md`, `CONFIGURATION.md`, `docs/engines/01..06` |
| Trust & Engineering | `docs/evaluation/`, `SECURITY.md`, `CONTRIBUTING.md`, `docs/release/V030_READINESS.md` |

Existing deep reports (`docs/context-v3/`, `docs/error-v2/`,
`docs/preflight-v2/`, `docs/security-v2/`, `docs/V2_*_REPORT.md`) are preserved
as historical engineering records and linked, not rewritten.

## Document inventory (classification)

| Document | Class | Action |
| --- | --- | --- |
| `README.md` / `README.pt-BR.md` | CURRENT | nav gained a Documentation link |
| `AGENTS.md` | CURRENT | test count updated to 2,313 |
| `CHANGELOG.md` | CURRENT | Phase 06 recorded |
| `ROADMAP.md` | CURRENT | Phase 06 checked |
| `SECURITY.md` | CURRENT | unchanged |
| `CONTRIBUTING.md` | OUTDATED → CURRENT | stale counts (93/11/52) replaced with the real gate; project structure added |
| `docs/developer-experience/INSTALLATION.md` | INCOMPLETE → CURRENT | states PyPI is not available; wheel + source paths; first-project link |
| `docs/developer-experience/DOCTOR.md` | CURRENT | abbreviated JSON example fenced as `text` |
| `docs/developer-experience/PHASE_0*.md` | HISTORICAL | preserved, not rewritten |
| `docs/reference/CLI.md` | MISSING → CURRENT | derived from real `--help` |
| `docs/reference/CONFIGURATION.md` | MISSING → CURRENT | from `configuration.py` |
| `docs/reference/MCP_TOOLS.md` | MISSING → CURRENT | from the live registry |
| `docs/engines/01..06` | MISSING → CURRENT | consolidated references |
| `docs/getting-started/FIRST_PROJECT.md` | MISSING → CURRENT | verified commands |
| `docs/developer-experience/TROUBLESHOOTING.md` | MISSING → CURRENT | real problems |
| `docs/evaluation/SUMMARY.md` | MISSING → CURRENT | honest Phase 05 summary |
| `docs/release/V030_READINESS.md` | MISSING → CURRENT | readiness review |
| `.github/PULL_REQUEST_TEMPLATE.md` | OUTDATED → CURRENT | real gate |
| `.github/ISSUE_TEMPLATE/*` | CURRENT | unchanged (accurate) |

## CLI reference validation

Every command was run with `--help` and its real flags recorded. Two
corrections found during authoring:

- `migrivex ast --project DIR` runs `analyze` automatically (the parser module
  exposes an `analyze` subcommand the top-level CLI injects); the reference
  states this rather than showing an invocation that fails.
- `migrivex preflight-v2 --project DIR` takes the **project root**, not the
  migration directory.

## Documentation validation engine

`scripts/check_docs.py` (standard library only) checks:

- relative links resolve to existing files;
- referenced local SVGs are well-formed XML;
- Markdown is UTF-8 decodable;
- fenced `json` examples parse as JSON;
- the CLI reference documents every real command;
- `migrivex X.Y.Z` version strings match `pyproject.toml`.

It never executes a code block and never reaches the network. Result: **128
files checked, 0 problems** (exit 0).

## Release readiness

`docs/release/V030_READINESS.md` classifies each item. Summary:

- **READY:** wheel, sdist, twine, isolated install, entry points, six engines,
  12 MCP tools, CLI, Action (local), evaluation framework, all new docs.
- **PENDING:** `LICENSE` file (none exists — copyright holder must choose),
  PyPI publication, commit push, tag/release, remote GitHub Actions run.
- **NOT APPLICABLE:** wheel committed to `dist/`.

No license was invented during Phase 06; the absence was recorded as a blocker.
(The Apache-2.0 license was adopted afterwards in the final release-preparation
step; see the Unreleased changelog and `docs/release/V030_READINESS.md`.)

## Visual integration

`assets/design-v3/` holds the approved system (16 SVGs: hero, architecture,
six engines, light/dark, plus its generator scripts and previews). SHA-256 was
captured before and after; **no SVG was modified or regenerated**. The READMEs
already render an earlier asset set; wiring design-v3 into the READMEs and
tracking the new SVGs is prepared as a **separate commit**
(`docs: integrate approved Migrivex visual design system`) so documentation and
visual changes stay independent. The hero's v0.2.0 numbers are preserved and
labelled as release figures.

## Verification

| Check | Result |
| --- | --- |
| unittest | 2,313 |
| selftest | 103 / 103 |
| MCP regression | ok, 12 tools |
| ruff | clean |
| bandit gate | exit 0 (17 reviewed low) |
| documentation validation | 128 files, 0 problems |
| wheel + sdist | built |
| twine | PASSED |
| isolated install | ok |
| git diff --check | clean |

## Boundaries

No SQL, no database, no credentials, no telemetry. No version bump, tag,
release or publication. `assets/design-v3/` unchanged. Historical reports
preserved.
