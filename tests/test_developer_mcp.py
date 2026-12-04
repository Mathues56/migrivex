"""Tests for MCP Setup Intelligence (Developer Experience, Phase 03).

Covers per-client config generation, client aliases, executable resolution,
``mcp setup`` (preview and guarded write), ``mcp status``, ``mcp tools``,
``mcp doctor`` (against the real server and against a controlled fake), the
JSON-RPC parsing/termination helpers, Unicode and space paths, and
backward-compatible server startup.

Every test is offline and uses synthetic temporary files.
"""

import io
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.developer import mcp_runtime
from sql_toolkit.developer.mcp_commands import (
    EXIT_FAIL,
    EXIT_OK,
    EXIT_WARNING,
    doctor_main,
    setup_main,
    setup_report,
    status_main,
    status_report,
    tools_main,
    tools_report,
)
from sql_toolkit.developer.mcp_setup import (
    CLIENT_ALIASES,
    SUPPORTED_CLIENTS,
    build_config,
    detect_targets,
)
from sql_toolkit.developer.model import DevError

REPO = Path(__file__).resolve().parents[1]
DEMO = REPO / "examples" / "demo-shop"
EXPECTED_TOOLS = 12


class TempProject:
    def __init__(self, name="proj"):
        self.name = name

    def __enter__(self):
        self.root = Path(tempfile.mkdtemp(prefix="migrivex-mcp-")) / self.name
        (self.root / "migrations").mkdir(parents=True)
        (self.root / "migrations" / "0001.sql").write_text(
            "CREATE TABLE public.t (id int);\n", encoding="utf-8",
        )
        return self.root

    def __exit__(self, *exc):
        import shutil

        shutil.rmtree(self.root.parent, ignore_errors=True)


def run(main, args):
    buffer = io.StringIO()

    with redirect_stdout(buffer):
        code = main(args)

    return code, buffer.getvalue()


class ClientConfigTests(unittest.TestCase):
    def test_claude_code_shape(self):
        text, target, _notes = build_config("claude_code", "/p")
        data = json.loads(text)
        entry = data["mcpServers"]["migrivex"]
        self.assertEqual(entry["command"], "migrivex-mcp")
        self.assertEqual(entry["args"], ["--project", "/p"])
        self.assertIn(".mcp.json", target)

    def test_codex_shape(self):
        text, target, _notes = build_config("codex", "/p")
        data = tomllib.loads(text)
        entry = data["mcp_servers"]["migrivex"]
        self.assertEqual(entry["command"], "migrivex-mcp")
        self.assertEqual(entry["args"], ["--project", "/p"])
        self.assertIn("config.toml", target)

    def test_vscode_shape(self):
        text, target, _notes = build_config("vscode", "/p")
        data = json.loads(text)
        entry = data["servers"]["migrivex"]
        self.assertEqual(entry["type"], "stdio")
        self.assertEqual(entry["command"], "migrivex-mcp")
        self.assertIn("mcp.json", target)

    def test_every_supported_client_emits_valid_text(self):
        for client in SUPPORTED_CLIENTS:
            text, _target, _notes = build_config(client, "/p")
            self.assertTrue(text.strip(), client)

    def test_aliases_resolve(self):
        self.assertEqual(CLIENT_ALIASES["claude-code"], "claude_code")
        self.assertEqual(CLIENT_ALIASES["vs-code"], "vscode")

    def test_unknown_client_rejected(self):
        with self.assertRaises(DevError):
            build_config("emacs", "/p")

    def test_missing_project_rejected(self):
        with self.assertRaises(DevError):
            build_config("claude_code", "")

    def test_absolute_executable_without_console_script(self):
        with mock.patch("shutil.which", return_value=None):
            text, _t, _n = build_config("claude_code", "/p",
                                        executable="absolute")

        entry = json.loads(text)["mcpServers"]["migrivex"]
        self.assertEqual(entry["command"], sys.executable)
        self.assertEqual(entry["args"][:2], ["-m", "sql_toolkit.mcp_server"])
        self.assertIn("--project", entry["args"])

    def test_absolute_executable_with_console_script(self):
        with mock.patch("shutil.which", return_value="/opt/venv/bin/migrivex-mcp"):
            text, _t, _n = build_config("codex", "/p", executable="absolute")

        entry = tomllib.loads(text)["mcp_servers"]["migrivex"]
        self.assertEqual(entry["command"], "/opt/venv/bin/migrivex-mcp")

    def test_unicode_and_space_path_round_trips(self):
        project = "C:/Users/José/My Project/Base de Dados"

        claude, _t, _n = build_config("claude_code", project)

        self.assertEqual(
            json.loads(claude)["mcpServers"]["migrivex"]["args"][1],
            project,
        )

        codex, _t, _n = build_config("codex", project)
        self.assertEqual(
            tomllib.loads(codex)["mcp_servers"]["migrivex"]["args"][1],
            project,
        )


class SetupCommandTests(unittest.TestCase):
    def test_preview_does_not_write(self):
        with TempProject() as root:
            code, output = run(setup_main, [
                "--client", "codex", "--project", str(root), "--json",
            ])
            self.assertEqual(code, EXIT_OK)
            self.assertFalse((root / ".codex").exists())
            self.assertFalse(json.loads(output)["written"])

    def test_unknown_client_exit_fail(self):
        code, output = run(setup_main, ["--client", "emacs", "--json"])
        self.assertEqual(code, EXIT_FAIL)
        self.assertEqual(json.loads(output)["reason"].split(":")[0],
                         "Unsupported MCP client")

    def test_alias_accepted(self):
        code, output = run(setup_main, [
            "--client", "claude-code", "--json",
        ])
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(json.loads(output)["client"], "claude_code")

    def test_write_creates_file_inside_project(self):
        with TempProject() as root:
            code, _output = run(setup_main, [
                "--client", "vscode", "--project", str(root),
                "--write", ".vscode/mcp.json", "--json",
            ])
            self.assertEqual(code, EXIT_OK)
            written = root / ".vscode" / "mcp.json"
            self.assertTrue(written.is_file())
            self.assertEqual(
                json.loads(written.read_text(encoding="utf-8"))
                ["servers"]["migrivex"]["type"],
                "stdio",
            )

    def test_write_never_overwrites(self):
        with TempProject() as root:
            target = root / ".mcp.json"
            target.write_text('{"keep": true}', encoding="utf-8")

            code, _output = run(setup_main, [
                "--client", "claude_code", "--project", str(root),
                "--write", ".mcp.json", "--json",
            ])

            self.assertEqual(code, EXIT_FAIL)
            self.assertEqual(target.read_text(encoding="utf-8"),
                             '{"keep": true}')

    def test_write_outside_project_refused(self):
        with TempProject() as root:
            code, output = run(setup_main, [
                "--client", "vscode", "--project", str(root),
                "--write", "../escape.json", "--json",
            ])
            self.assertEqual(code, EXIT_FAIL)
            self.assertIn("outside the project", json.loads(output)["reason"])

    def test_json_output_is_clean(self):
        code, output = run(setup_main, [
            "--client", "codex", "--project", "/p", "--json",
        ])
        self.assertEqual(code, EXIT_OK)
        self.assertNotIn("\x1b", output)
        json.loads(output)

    def test_report_envelope_flags(self):
        document = setup_report("/p", "codex")
        self.assertFalse(document["written"])
        self.assertFalse(document["credentials_requested"])
        self.assertEqual(document["transport"], "stdio")

    def test_refused_write_creates_no_directories_outside_project(self):
        """A refused traversal must not leave directories outside the root."""

        with TempProject() as root:
            base = root.parent
            before = {path.name for path in base.iterdir()}

            code, output = run(setup_main, [
                "--client", "vscode", "--project", str(root),
                "--write", "../escaped/deep/x.json", "--json",
            ])

            after = {path.name for path in base.iterdir()}

        self.assertEqual(code, EXIT_FAIL)
        self.assertIn("outside the project", json.loads(output)["reason"])
        self.assertEqual(after - before, set())


class TargetDetectionTests(unittest.TestCase):
    def test_detects_existing_entry(self):
        with TempProject() as root:
            (root / ".mcp.json").write_text(
                json.dumps({"mcpServers": {"migrivex": {"command": "x"}}}),
                encoding="utf-8",
            )
            targets = detect_targets(root)

        self.assertEqual(len(targets), 1)
        self.assertTrue(targets[0]["has_entry"])

    def test_detects_file_without_entry(self):
        with TempProject() as root:
            (root / ".mcp.json").write_text(
                json.dumps({"mcpServers": {"other": {"command": "x"}}}),
                encoding="utf-8",
            )
            targets = detect_targets(root)

        self.assertFalse(targets[0]["has_entry"])

    def test_invalid_config_reported_not_raised(self):
        with TempProject() as root:
            (root / ".mcp.json").write_text("{broken", encoding="utf-8")
            targets = detect_targets(root)

        self.assertEqual(targets[0]["reason"], "unreadable")

    def test_no_files_returns_empty(self):
        with TempProject() as root:
            self.assertEqual(detect_targets(root), [])


class StatusTests(unittest.TestCase):
    def test_status_reports_server_available(self):
        document = status_report(str(DEMO))
        self.assertTrue(document["server_available"])
        self.assertEqual(document["tool_count"], EXPECTED_TOOLS)
        self.assertEqual(document["transport"], "stdio")
        self.assertIsNotNone(document["protocol_version"])

    def test_status_reports_missing_project_without_raising(self):
        """A missing project is a reported state, never a traceback."""

        code, output = run(status_main, [
            "--project", "/definitely/not/here", "--json",
        ])
        document = json.loads(output)
        self.assertEqual(code, EXIT_WARNING)
        self.assertFalse(document["server_available"])
        self.assertEqual(document["tool_count"], 0)
        self.assertEqual(document["reason"],
                         "Project directory does not exist")

    def test_status_reports_missing_migration_directory(self):
        with TempProject() as root:
            import shutil

            shutil.rmtree(root / "migrations")

            code, output = run(status_main, [
                "--project", str(root), "--json",
            ])
            document = json.loads(output)

        self.assertEqual(code, EXIT_WARNING)
        self.assertFalse(document["server_available"])
        self.assertEqual(document["reason"], "No migration directory found")

    def test_status_never_claims_client_connected(self):
        document = status_report(str(DEMO))
        self.assertFalse(document["client_connected"])

    def test_status_json_clean_and_exit(self):
        code, output = run(status_main, ["--project", str(DEMO), "--json"])
        self.assertEqual(code, EXIT_OK)
        self.assertNotIn("\x1b", output)
        json.loads(output)

    def test_status_flags_offline(self):
        document = status_report(str(DEMO))
        for flag in ("network_accessed", "credentials_collected",
                     "telemetry_sent", "sql_executed", "database_modified"):
            self.assertIs(document[flag], False)


class ToolsTests(unittest.TestCase):
    def test_registry_has_twelve_tools(self):
        document = tools_report(str(DEMO))
        self.assertEqual(document["count"], EXPECTED_TOOLS)
        self.assertEqual(document["registry_source"], "live")

    def test_tools_include_required_schemas(self):
        document = tools_report(str(DEMO))
        by_name = {tool["name"]: tool for tool in document["tools"]}
        self.assertIn("inspect_context", by_name)
        self.assertEqual(by_name["inspect_context"]["required"], ["query"])
        self.assertIsInstance(by_name["inspect_context"]["input_schema"], dict)

    def test_tools_json_clean(self):
        code, output = run(tools_main, ["--json"])
        self.assertEqual(code, EXIT_OK)
        self.assertNotIn("\x1b", output)
        self.assertEqual(json.loads(output)["count"], EXPECTED_TOOLS)

    def test_registry_is_not_a_parallel_list(self):
        """Removing a tool from the server lowers the reported count."""

        real = mcp_runtime.registry(str(DEMO))

        with mock.patch.object(mcp_runtime, "registry", return_value={}):
            self.assertEqual(tools_report(str(DEMO))["count"], 0)

        self.assertEqual(len(real), EXPECTED_TOOLS)


class _FakeReader:
    def __init__(self, lines):
        self._lines = list(lines)

    def read_line(self, _timeout):
        if not self._lines:
            raise TimeoutError("response_timeout")

        value = self._lines.pop(0)

        if isinstance(value, Exception):
            raise value

        return value


class JsonRpcTests(unittest.TestCase):
    def test_returns_matching_response(self):
        reader = _FakeReader([
            json.dumps({"jsonrpc": "2.0", "id": 99, "result": {}}) + "\n",
            json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"ok": True}})
            + "\n",
        ])
        import time

        reply = mcp_runtime._read_response(reader, 1, time.monotonic() + 5)
        self.assertEqual(reply["result"], {"ok": True})

    def test_invalid_json_rejected(self):
        import time

        reader = _FakeReader(["{not json\n"])

        with self.assertRaises(ValueError):
            mcp_runtime._read_response(reader, 1, time.monotonic() + 5)

    def test_bad_envelope_rejected(self):
        import time

        reader = _FakeReader([json.dumps({"id": 1}) + "\n"])

        with self.assertRaises(ValueError):
            mcp_runtime._read_response(reader, 1, time.monotonic() + 5)

    def test_timeout_propagates(self):
        import time

        reader = _FakeReader([])

        with self.assertRaises(TimeoutError):
            mcp_runtime._read_response(
                reader, 1, time.monotonic() + 0.01,
            )

    def test_oversized_line_rejected(self):
        import time

        big = "x" * (mcp_runtime.MAX_LINE_BYTES + 10) + "\n"
        reader = _FakeReader([big])

        with self.assertRaises(ValueError):
            mcp_runtime._read_response(reader, 1, time.monotonic() + 5)


class ProbeTests(unittest.TestCase):
    def test_real_handshake_passes(self):
        checks = mcp_runtime.probe(str(DEMO), timeout=30)
        states = {check.check_id: check.state for check in checks}

        for check_id in ("mcp.handshake", "mcp.capabilities",
                         "mcp.tools_list", "mcp.shutdown"):
            self.assertIn(check_id, states)
            self.assertEqual(states[check_id].value, "pass", check_id)

    def test_missing_project_fails_cleanly(self):
        checks = mcp_runtime.probe("/definitely/not/here")
        self.assertEqual(checks[0].check_id, "mcp.project")
        self.assertEqual(checks[0].state.value, "fail")

    def test_unimportable_server_reports_failure_and_shuts_down(self):
        with mock.patch.object(mcp_runtime, "SERVER_MODULE",
                               "sql_toolkit.no_such_module"):
            checks = mcp_runtime.probe(str(DEMO), timeout=10)

        states = {check.check_id: check.state.value for check in checks}
        self.assertEqual(states["mcp.jsonrpc"], "fail")
        self.assertEqual(states["mcp.shutdown"], "pass")

    def test_doctor_json_exit_fail_on_bad_project(self):
        code, output = run(doctor_main, [
            "--project", "/definitely/not/here", "--json",
        ])
        self.assertEqual(code, EXIT_FAIL)
        self.assertFalse(json.loads(output)["sql_executed"])

    def test_doctor_invalid_timeout(self):
        code, _output = run(doctor_main, ["--timeout", "0"])
        self.assertEqual(code, EXIT_FAIL)

    def test_stop_reports_exit(self):
        process = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            shell=False,
        )
        try:
            stopped, code = mcp_runtime._stop(process, timeout=5)
            self.assertTrue(stopped)
            self.assertIsNotNone(code)
        finally:
            if process.poll() is None:
                process.kill()


class BackwardCompatibilityTests(unittest.TestCase):
    def test_server_module_main_still_parses_project(self):
        """The server entry point still requires --project."""

        from sql_toolkit import mcp_server

        with mock.patch.object(sys, "argv",
                              ["migrivex-mcp", "--project", str(DEMO)]), \
                mock.patch.object(mcp_server.FastMCP, "run") as run_autos:
            code = mcp_server.main()

        self.assertEqual(code, 0)
        run_autos.assert_called_once()

    def test_mcp_dispatch_routes_subcommands(self):
        from sql_toolkit import cli
        from sql_toolkit.developer.mcp_commands import HANDLERS

        with mock.patch.dict(HANDLERS, {"tools": mock.Mock(return_value=0)}):
            code = cli._run_mcp(["tools", "--json"])

        self.assertEqual(code, 0)

    def test_mcp_subcommand_blocked_by_invalid_config(self):
        """An invalid cwd config refuses the subcommand, matching engines."""

        import os

        from sql_toolkit import cli

        with TempProject() as root:
            (root / "migrivex.json").write_text("{broken", encoding="utf-8")

            buffer = io.StringIO()
            previous = os.getcwd()
            os.chdir(root)

            try:
                with redirect_stdout(buffer):
                    code = cli._run_mcp(["tools", "--json"])
            finally:
                os.chdir(previous)

        self.assertEqual(code, 1)
        self.assertEqual(json.loads(buffer.getvalue())["reason"],
                         "invalid_config")

    def test_mcp_dispatch_launches_server_without_subcommand(self):
        from sql_toolkit import cli

        with mock.patch.object(cli, "_apply_config_defaults",
                               return_value=(["--project", "/p"], True)), \
                mock.patch("sql_toolkit.mcp_server.main",
                           return_value=0) as server_main:
            code = cli._run_mcp(["--project", "/p"])

        self.assertEqual(code, 0)
        server_main.assert_called_once()


if __name__ == "__main__":
    unittest.main()
