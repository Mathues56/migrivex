# Release readiness — v0.3.0

Prepared for a future **v0.3.0**. This report classifies readiness; it does not
change the version (still **0.2.0**), create a tag, or publish anything.

Status vocabulary: **READY** (verified), **PENDING** (needs a decision or an
external step), **BLOCKED** (cannot proceed yet), **NOT APPLICABLE**.

## Package metadata

| Item | Status | Evidence |
| --- | --- | --- |
| `version = "0.2.0"` | READY | `pyproject.toml` |
| `requires-python = ">=3.11"` | READY | declared; `doctor` enforces |
| Runtime deps pinned (`mcp==1.30.0`, `pglast==7.24`) | READY | `pyproject.toml` |
| Entry points (`migrivex`, `migrivex-mcp`) | READY | installed and run in isolated venv |
| Wheel builds | READY | `python -m build` exit 0 |
| Sdist builds | READY | `python -m build` exit 0 |
| Twine check | READY | PASSED on wheel + sdist |
| Isolated install | READY | fresh venv installs; CLI runs |
| `pip check` | READY | no broken requirements |
| `README`/`README.pt-BR` packaged | READY | MANIFEST includes them |
| `docs/` packaged in sdist | READY | `recursive-include docs *.md *.json` |

## License

| Item | Status | Note |
| --- | --- | --- |
| `LICENSE` file | READY | Apache License 2.0, byte-identical to the official text (SHA-256 `cfc7749b…`), adopted 2026-12-04. Copyright line intentionally left as the Apache template pending confirmation of ownership. |
| `pyproject.toml` license metadata | READY | `license = "Apache-2.0"`, `license-files = ["LICENSE"]` (PEP 639) |
| `THIRD_PARTY_NOTICES.md` | READY | runtime + transitive dependency licenses; pglast (GPL-3.0-or-later) and Supabase datasets (Apache-2.0) recorded |
| Redistribution rights confirmation | **PENDING** | copyright holder must confirm ownership of code and contributions before public distribution; **pglast is GPL-3.0-or-later** and must not be vendored into the wheel/sdist |

## Distribution

| Item | Status | Note |
| --- | --- | --- |
| PyPI publication | **PENDING / BLOCKED** | not published; `pip install migrivex` does not work. Requires the license decision and explicit approval. |
| Wheel committed to `dist/` | NOT APPLICABLE | `dist/` is not committed by design |
| GitHub Marketplace Action publication | PENDING | the composite action exists; publishing is a separate, approved step |
| Git push of local commits | **PENDING** | `a276af5`, `ed6328f`, `21aa5c3` and Phase 06 are local; not pushed |
| Tag / GitHub Release | PENDING | not created; requires approval |

## Functionality

| Item | Status | Evidence |
| --- | --- | --- |
| Six engines | READY | selftest 103/103 |
| CLI (`doctor`…`ci`) | READY | reference derived from real `--help` |
| MCP server (12 tools) | READY | MCP regression ok |
| GitHub Action | READY (local) | action.yml valid; CI eval passes locally |
| GitHub Action remote run | **PENDING** | `action-validation.yml` has not run on GitHub |
| Evaluation framework | READY | reports generated, deterministic facts |

## Documentation

| Item | Status | Evidence |
| --- | --- | --- |
| Central index (`docs/README.md`) | READY | four-area architecture |
| Getting started | READY | `INSTALLATION`, `FIRST_PROJECT` |
| CLI reference | READY | derived from real parsers |
| Configuration reference | READY | validated against `configuration.py` |
| MCP tools reference | READY | derived from live registry |
| Six engine references | READY | `docs/engines/01..06` |
| GitHub Action doc | READY | `GITHUB_ACTION.md` |
| Evaluation docs | READY | `docs/evaluation/*` |
| Troubleshooting | READY | `TROUBLESHOOTING.md` |
| Contributing | READY | gate matches real config |
| Documentation validator | READY | `scripts/check_docs.py` exit 0 |
| Changelog Unreleased | READY | Phases 04–06 recorded |
| ROADMAP | READY | Phases 01–06 checked |

## Security

| Item | Status | Evidence |
| --- | --- | --- |
| Bandit gate | READY | 0 High/Medium; 17 reviewed low |
| Reviewed findings documented | READY | `SECURITY.md` |
| No credentials in repo | READY | no secrets committed; `.env` excluded |
| Temporary/private artifacts excluded | READY | cloned datasets and caches outside the repo; not staged |

## Blockers before v0.3.0

1. **Confirm redistribution rights** (copyright holder) — Apache-2.0 is adopted
   as the license, but ownership of the code and contributions must be
   confirmed, and the **pglast GPL-3.0-or-later** dependency must be reviewed
   (see `THIRD_PARTY_NOTICES.md`). This blocks PyPI/Marketplace publication.
2. **Publish local commits** and choose whether to tag.
3. **Remote GitHub Actions run** of `action-validation.yml` to confirm the
   workflow on GitHub (local runs only so far).

None of these are technical defects in the package.

## Decision left to the owner

- Bump to `0.3.0` (version change is **not** done in this phase).
- Publish to PyPI and/or the Marketplace.
- Create tag and release notes for v0.3.0.
