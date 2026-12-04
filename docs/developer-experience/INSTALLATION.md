# Installation

Migrivex is **not yet published on PyPI**. `pip install migrivex` does not work
today. Install from a wheel or from source, as below.

## Requirements

- Python **≥ 3.11** (declared in `pyproject.toml`; `migrivex doctor` fails a
  lower interpreter explicitly).
- No database and no network are required to install or run.
- Runtime dependencies: `mcp`, `pglast` (pinned in `pyproject.toml`).

## Install from a wheel

Build a wheel from the repository (or use one provided to you), then install
it:

```powershell
python -m build --wheel
pip install dist/migrivex-0.2.0-py3-none-any.whl
```

The wheel is built and validated in this repository's release checks; `dist/`
is not committed.

## Install from source

```powershell
git clone https://github.com/Mathues56/migrivex
cd migrivex
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

Both installs create the console scripts `migrivex` and `migrivex-mcp`.

## Verify the installation

```powershell
migrivex --version            # prints migrivex 0.2.0
migrivex doctor               # local health report
migrivex info                 # engines, commands, MCP tools count
```

`migrivex doctor` exits `0` when every check passes, `2` on warnings (for
example, optional `tiktoken` absent), and `1` on a failure.

## Optional dependency

`tiktoken` is optional. Without it, Context Optimizer V3 reports
`count_mode: estimated` and never claims an exact token count. Install it only
if exact counts matter:

```powershell
pip install tiktoken
```

## Offline behaviour

After installation, every developer command runs offline. `doctor` and `info`
open no sockets; `migrivex mcp-setup` prints configuration and opens no
connection.

## Where memory and cache live

Runtime data is written outside the package, following platform conventions
(`%LOCALAPPDATA%\migrivex` on Windows, `~/.local/share/migrivex` elsewhere).
Override the base with `MIGRIVEX_DATA_DIR`. `migrivex cache` reports the
location and never deletes anything.

## Next

- [First project](../getting-started/FIRST_PROJECT.md)
- [Troubleshooting](../developer-experience/TROUBLESHOOTING.md)
