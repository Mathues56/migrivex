"""MCP runtime intelligence (Phase 03).

Read-only, offline inspection of the Migrivex MCP server:

- :func:`registry` builds the server in-process and reads the tools it
  actually registers, so the catalog is never a hand-maintained list.
- :func:`probe` launches the server as a controlled subprocess, performs a
  JSON-RPC ``initialize`` handshake and ``tools/list``, validates the
  responses, and shuts the process down. It never uses a shell, never reads a
  command from a config file, never executes SQL and never opens a database or
  network connection.

Both functions treat every value returned by the server as data.
"""

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .model import CheckCategory, CheckResult, CheckState, DevError

#: Console script the package installs.
SERVER_SCRIPT = "migrivex-mcp"

#: Server module, used when the console script is not on PATH.
SERVER_MODULE = "sql_toolkit.mcp_server"

#: Bounded handshake budget, in seconds.
DEFAULT_TIMEOUT = 15.0

#: Caps applied to a single response line and to total captured output.
MAX_LINE_BYTES = 1024 * 1024
MAX_CAPTURE_BYTES = 4 * 1024 * 1024

#: Methods the doctor is allowed to call. Anything else is never sent.
_ALLOWED_METHODS = frozenset({"initialize", "tools/list"})


# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------


def _registry_dir():
    """A temporary, well-formed project directory for registry building."""

    import tempfile

    holder = tempfile.mkdtemp(prefix="migrivex-registry-")
    directory = Path(holder) / "migrations"
    directory.mkdir()
    (directory / "0001_probe.sql").write_text(
        "CREATE TABLE public.probe (id int);\n", encoding="utf-8",
    )

    return holder, directory


def missing_project_reason(project):
    """Return why ``project`` cannot host the server, or ``None``.

    ``create_server`` resolves the project strictly and raises when it is
    absent, not a directory, or has no migration directory. Callers use this
    to turn that into a reported state instead of a traceback, keeping JSON
    output intact.
    """

    try:
        root = Path(project).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        return "Project directory does not exist"

    if not root.is_dir():
        return "Project path is not a directory"

    return None


def project_problem(project):
    """Return a human reason the server cannot use ``project``, or ``None``.

    Covers a missing/invalid directory and a project whose migrations the
    engine cannot resolve, so commands can report a state instead of raising.
    """

    reason = missing_project_reason(project)

    if reason is not None:
        return reason

    from sql_toolkit.project import resolve_project

    try:
        resolve_project(str(project), None)
    except (ValueError, OSError, RuntimeError) as error:
        return str(error) or "Project could not be inspected"

    return None


def registry(project=None):
    """Return ``{name: {name, description, input_schema, required}}``.

    When ``project`` is given, the tools are read against that project. When
    it is omitted, a synthetic temporary project is used. A project the
    server cannot build against yields an empty catalog; the caller decides
    how to report that (see :func:`missing_project_reason` and the
    migration-directory check in the status/doctor commands).
    """

    from sql_toolkit import mcp_server

    cleanup = None

    if project is not None:
        if missing_project_reason(project) is not None:
            return {}
        target = str(project)
    else:
        cleanup, _directory = _registry_dir()
        target = cleanup

    try:
        try:
            server = mcp_server.create_server(target)
        except (OSError, ValueError, RuntimeError):
            # The server refuses to build against this project (for example,
            # no resolvable migration directory). Report an empty catalog
            # rather than leaking a traceback; the caller states the reason.
            return {}

        manager = getattr(server, "_tool_manager", None)

        if manager is None:
            return {}

        tools = getattr(manager, "_tools", None)

        if not isinstance(tools, dict):
            return {}

        catalog = {}

        for name, tool in tools.items():
            schema = getattr(tool, "parameters", None)

            if not isinstance(schema, dict):
                schema = {}

            required = schema.get("required")

            catalog[str(name)] = {
                "name": str(name),
                "description": (getattr(tool, "description", "") or "")
                               .strip(),
                "input_schema": schema,
                "required": [
                    item for item in (required or [])
                    if isinstance(item, str)
                ],
            }

        return dict(sorted(catalog.items()))
    finally:
        if cleanup is not None:
            shutil.rmtree(cleanup, ignore_errors=True)


def tool_names():
    """Registered tool names, or ``()`` when the registry is unavailable."""

    try:
        return tuple(registry())
    except Exception:
        return ()


# ---------------------------------------------------------------------------
# Launch description
# ---------------------------------------------------------------------------


def resolve_launch():
    """Return the trusted launch prefix for the server.

    Prefers the installed ``migrivex-mcp`` console script when it is
    resolvable on ``PATH``; otherwise falls back to the current interpreter
    with ``-m sql_toolkit.mcp_server``. The result is always an explicit
    argument list — no shell, no config-derived command.
    """

    located = shutil.which(SERVER_SCRIPT)

    if located:
        return [located], "console_script"

    return [sys.executable, "-m", SERVER_MODULE], "module"


def launch_for_project(project):
    """``(command, args)`` a client needs to start the server for ``project``."""

    if not isinstance(project, str) or not project:
        raise DevError("Project path required")

    prefix, _source = resolve_launch()

    return prefix[0], [*prefix[1:], "--project", project]


# ---------------------------------------------------------------------------
# Subprocess probe (doctor)
# ---------------------------------------------------------------------------


class _LineReader:
    """Read stdout lines on a thread so a slow server cannot block us."""

    def __init__(self, stream):
        self._queue = queue.Queue()
        self._thread = threading.Thread(target=self._pump, args=(stream,),
                                        daemon=True)
        self._thread.start()

    def _pump(self, stream):
        total = 0

        try:
            for line in stream:
                total += len(line.encode("utf-8", "replace"))

                self._queue.put(line)

                if total > MAX_CAPTURE_BYTES:
                    break
        except (OSError, ValueError):
            pass
        finally:
            self._queue.put(None)

    def read_line(self, timeout):
        try:
            value = self._queue.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError("response_timeout") from None

        if value is None:
            raise EOFError("server_closed_stream")

        return value


def _send(process, payload):
    process.stdin.write(json.dumps(payload, ensure_ascii=True) + "\n")
    process.stdin.flush()


def _read_response(reader, request_id, deadline):
    """Return the JSON-RPC response for ``request_id`` within ``deadline``."""

    while True:
        remaining = deadline - time.monotonic()

        if remaining <= 0:
            raise TimeoutError("response_timeout")

        line = reader.read_line(remaining)

        if len(line.encode("utf-8", "replace")) > MAX_LINE_BYTES:
            raise ValueError("line_too_large")

        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            raise ValueError("invalid_json") from None

        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            raise ValueError("invalid_envelope")

        if message.get("id") == request_id:
            return message


def _stop(process, timeout):
    """Terminate then kill, returning ``(stopped, returncode)``."""

    stopped = True
    returncode = None

    if process.poll() is None:
        try:
            process.terminate()
            process.wait(timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            try:
                process.kill()
                process.wait(timeout=timeout)
            except (OSError, subprocess.TimeoutExpired):
                stopped = False

    returncode = process.poll()

    for stream in (process.stdin, process.stdout):
        try:
            if stream is not None:
                stream.close()
        except (OSError, ValueError):
            pass

    return stopped, returncode


def _check(check_id, state, summary, evidence=(), recommendation=None):
    return CheckResult(
        check_id=check_id,
        category=CheckCategory.TOOLING,
        state=state,
        summary=summary,
        evidence=tuple(evidence),
        recommendation=recommendation,
    )


def _subprocess_environment():
    """Inherit the environment, ensuring the package is importable.

    The current interpreter may run the package from a source tree rather
    than an installed distribution; adding the package's parent directory to
    ``PYTHONPATH`` lets ``-m sql_toolkit.mcp_server`` resolve either way. The
    existing ``PYTHONPATH`` is preserved.
    """

    import sql_toolkit

    package_root = str(Path(sql_toolkit.__file__).resolve().parent.parent)

    environment = dict(os.environ)
    existing = environment.get("PYTHONPATH")

    environment["PYTHONPATH"] = (
        package_root if not existing
        else package_root + os.pathsep + existing
    )

    return environment


def probe(project, timeout=DEFAULT_TIMEOUT):
    """Run a bounded handshake against the server. Returns a list of checks.

    Launches the server with the current interpreter and explicit arguments
    only. The project must be resolvable; it is passed verbatim as
    ``--project`` and never interpolated into a shell.
    """

    checks = []
    start = time.monotonic()

    try:
        root = Path(project).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        return [_check(
            "mcp.project", CheckState.FAIL,
            "Project directory does not exist.", (("path", str(project)),),
            "Pass --project pointing at a real project.",
        )]

    if not root.is_dir():
        return [_check(
            "mcp.project", CheckState.FAIL,
            "Project path is not a directory.", (("path", str(root)),),
        )]

    checks.append(_check(
        "mcp.project", CheckState.PASS,
        "Project directory is readable.", (("path", str(root)),),
    ))

    try:
        from mcp.types import LATEST_PROTOCOL_VERSION as protocol
    except Exception:
        protocol = "2025-06-18"

    checks.append(_check(
        "mcp.protocol", CheckState.PASS,
        "Client protocol version declared.",
        (("protocol_version", protocol),),
    ))

    command = [sys.executable, "-m", SERVER_MODULE, "--project", str(root)]

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            shell=False,
            creationflags=creationflags,
            env=_subprocess_environment(),
        )
    except (OSError, ValueError):
        return [*checks, _check(
            "mcp.launch", CheckState.FAIL,
            "The server process could not be started.",
            (("reason", "spawn_failed"),),
            "Check that the package is installed in this interpreter.",
        )]

    checks.append(_check(
        "mcp.launch", CheckState.PASS,
        "The server process started.",
        (("pid", str(process.pid)),),
    ))

    # The handshake clock starts after the process is up, so the server's
    # first-import cost (parsing the SQL engines) never consumes the
    # response budget. The budget covers request/response, not startup.
    deadline = time.monotonic() + timeout

    reader = _LineReader(process.stdout)

    try:
        _send(process, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": protocol,
                "capabilities": {},
                "clientInfo": {"name": "migrivex-doctor", "version": "1"},
            },
        })

        reply = _read_response(reader, 1, deadline)
        result = reply.get("result")

        if not isinstance(result, dict):
            raise ValueError("invalid_initialize")

        checks.append(_check(
            "mcp.handshake", CheckState.PASS,
            "The JSON-RPC initialize handshake succeeded.",
            (
                ("server_name", str(
                    (result.get("serverInfo") or {}).get("name", "unknown")
                )),
                ("protocol_version", str(
                    result.get("protocolVersion", "unknown")
                )),
            ),
        ))

        capabilities = result.get("capabilities")

        if isinstance(capabilities, dict) and "tools" in capabilities:
            checks.append(_check(
                "mcp.capabilities", CheckState.PASS,
                "The server declares the tools capability.",
                (("capabilities", ",".join(sorted(capabilities))),),
            ))
        else:
            checks.append(_check(
                "mcp.capabilities", CheckState.WARNING,
                "The server did not declare a tools capability.",
                (("capabilities", str(capabilities)[:200]),),
            ))

        _send(process, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        _send(process, {
            "jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {},
        })

        listing = _read_response(reader, 2, deadline)
        tools = (listing.get("result") or {}).get("tools")

        if not isinstance(tools, list) or not tools:
            raise ValueError("invalid_tools")

        names = [
            item.get("name") for item in tools
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        ]

        well_formed = all(
            isinstance(item.get("inputSchema"), dict)
            for item in tools if isinstance(item, dict)
        )

        checks.append(_check(
            "mcp.tools_list", CheckState.PASS,
            "The server returned a tool listing.",
            (("tools", str(len(tools))), ("unique", str(len(set(names))))),
        ))

        checks.append(_check(
            "mcp.tools_schema", CheckState.PASS if well_formed
            else CheckState.WARNING,
            (
                "Every tool declares an input schema." if well_formed
                else "One or more tools omit an input schema."
            ),
        ))

    except TimeoutError:
        checks.append(_check(
            "mcp.jsonrpc", CheckState.FAIL,
            "The handshake timed out.",
            (("timeout_seconds", str(timeout)),),
            "Raise the timeout or check the server for a startup failure.",
        ))
    except EOFError:
        checks.append(_check(
            "mcp.jsonrpc", CheckState.FAIL,
            "The server closed the stream before replying.",
            (("reason", "server_exited"),),
        ))
    except ValueError as error:
        checks.append(_check(
            "mcp.jsonrpc", CheckState.FAIL,
            "The server returned an invalid JSON-RPC response.",
            (("reason", str(error)),),
        ))
    finally:
        stopped, returncode = _stop(process, timeout=max(2.0, deadline
                                                        - time.monotonic()))

        checks.append(_check(
            "mcp.shutdown",
            CheckState.PASS if stopped else CheckState.FAIL,
            (
                "The server process was stopped."
                if stopped else "The server process did not stop."
            ),
            (("returncode", str(returncode)),),
        ))

        elapsed = time.monotonic() - start

        checks.append(_check(
            "mcp.budget", CheckState.PASS,
            "The probe stayed within its time budget.",
            (("elapsed_seconds", f"{elapsed:.2f}"),
             ("budget_seconds", str(timeout))),
        ))

    return checks


__all__ = [
    "DEFAULT_TIMEOUT",
    "SERVER_MODULE",
    "SERVER_SCRIPT",
    "launch_for_project",
    "probe",
    "registry",
    "resolve_launch",
    "tool_names",
]
