# Third-party notices

Migrivex itself is licensed under the **Apache License 2.0** (see `LICENSE`).
Migrivex does not vendor third-party source code inside its package; it depends
on third-party libraries at runtime, and those libraries remain under their own
licenses. This file records what is required for compliance.

## Runtime dependencies (declared in `pyproject.toml`)

| Package | Version | License | Notes |
| --- | --- | --- | --- |
| `mcp` | 1.30.0 | MIT | MCP server/stdio SDK |
| `pglast` | 7.24 | **GPL-3.0-or-later** | PostgreSQL parser (see the important note below) |

## Transitive dependencies (installed by the above)

| Package | License |
| --- | --- |
| `pydantic`, `pydantic_core` | MIT |
| `anyio` | MIT |
| `starlette`, `sse-starlette` | BSD-3-Clause |
| `uvicorn` | BSD-3-Clause |
| `jsonschema`, `jsonschema-specifications`, `referencing`, `rpds-py` | MIT |
| `PyJWT` | MIT |
| `cryptography` | Apache-2.0 OR BSD-3-Clause |
| `cffi` | MIT-0 |
| `idna`, `pycparser` | BSD-3-Clause |
| `typing_extensions` | PSF-2.0 |
| `python-multipart` | Apache-2.0 |
| `annotated-types`, `attrs`, `h11` | MIT |

Verify the exact current set with `pip show <name>` or
`python -m pip list`; versions are pinned in `pyproject.toml` and
`requirements.txt`.

## Important note on `pglast` (GPL-3.0-or-later)

`pglast` is licensed under the **GNU General Public License v3.0 or later**. It
is a separate, installed dependency — not vendored into the Migrivex package and
not statically linked into it. Migrivex is a Python program that imports the
`pglast` library at runtime.

This has real consequences for distribution and must be reviewed by the
copyright holder before publishing:

- Distributing Migrivex **together with** pglast (for example in a bundled
  environment, a container image, or a wheel that vendored it) could be argued
  to form a combined work subject to the GPL. Migrivex does **not** vendor it:
  the wheel depends on pglast being installed separately by pip.
- A user who installs Migrivex and pglast in the same environment is running
  two separate programs; the GPL obligations attach to pglast itself.
- **Do not** bundle pglast inside the Migrivex wheel or sdist. Doing so would
  require re-examining the whole distribution under the GPL.
- If the project later requires the combined distribution to be Apache-2.0-only,
  the parser dependency must be reconsidered.

This file does not claim the two licenses are compatible for a combined work;
it records the dependency and its license so the decision can be made
explicitly.

## Assets

- **SVG design system** (`assets/design-v3/`, 16 files): created for this
  project; no third-party icon or font is embedded as a separate licensed work.
  Any font names referenced in the SVGs are generic system font stacks
  (`Arial, Helvetica, sans-serif`), not embedded font files.
- **Logo, hero, metrics, terminal GIF**: project-owned visual assets.
- **Raster previews** (`docs/_preview_v020.html`, `preview*.html`) are local
  build artifacts, not part of the distribution.

## Evaluation datasets

The `evaluation/` framework evaluates **Supabase** example migrations:

- Source: https://github.com/supabase/supabase
- License: **Apache-2.0** (verified in the repository `LICENSE`).
- Pinned commit: `9a27a1542c690287bc31d00e608e6609fc1a120a`.

The dataset files are **not redistributed** in the Migrivex package. The
framework reads them from a local checkout the operator supplies; only content
hashes and small ground-truth labels live in this repository. No third-party
migration text is bundled in the wheel or sdist.

## Fixtures and examples

- `examples/demo-shop/` migrations are original synthetic content written for
  this project.
- Test fixtures under `tests/` are synthetic.

## What this file is not

This is a compliance record, not legal advice. The copyright holder must
confirm ownership and the license compatibility decision before any public
distribution.
