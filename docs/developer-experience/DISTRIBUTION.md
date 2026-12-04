# Distribution

## Package metadata (from `pyproject.toml`)

| Field | Value |
| --- | --- |
| name | `migrivex` |
| version | `0.2.0` |
| requires-python | `>= 3.11` |
| license | not declared yet (copyright holder must confirm) |
| dependencies | `mcp==1.30.0`, `pglast==7.24` |
| optional | `tiktoken` (via Context Optimizer V3 estimate fallback) |
| entry points | `migrivex = sql_toolkit.cli:main`, `migrivex-mcp = sql_toolkit.mcp_server:main` |

## Inspect the installed distribution

```powershell
migrivex doctor --json
```

`package.installed` reports the version, whether installed metadata exists, and
whether it agrees with the imported package. `sql_toolkit.developer.distribution`
exposes the same data programmatically.

## Build artifacts

```powershell
python -m build --wheel --sdist
python -m twine check dist/*
```

Both artifacts are validated in this phase before any publication decision.

## PyPI availability

The package is **not** assumed published. `migrivex` is a name some other
projects have used; availability must be checked on PyPI before any upload and
is **out of scope for this phase**. No publication happens in Phase 01.

## Publication readiness (not executed)

The safe, credential-free path is **PyPI Trusted Publishing** with GitHub
Actions OIDC:

1. Configure a Trusted Publisher on the PyPI project, bound to this repository
   and a protected environment.
2. Add a release workflow that builds, runs `twine check`, and publishes via
   `pypa/gh-action-pypi-publish` with `id-token: write`.
3. Require the workflow to run from a tagged commit after CI passes.

No API token is stored in the repository. No action is taken in this phase;
activation requires explicit authorisation.

## Compatibility scope

Only what was actually exercised is claimed: Python 3.11–3.13 on Windows and
Linux (CI matrix), plus a local isolated-install check. macOS is not claimed.
