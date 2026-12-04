"""Tests for the Developer Experience layer (Phase 01).

Covers environment checks, the doctor (shallow and deep), capability
discovery, project detection and init, configuration safety, cache and
distribution diagnostics, MCP setup generation, terminal presentation and
JSON serialization. Every test runs offline and touches only temporary
directories.
"""

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sql_toolkit.developer import (
    CheckCategory,
    CheckResult,
    CheckState,
    DevError,
    DoctorReport,
    InitPlan,
    capabilities,
    environment,
    run_doctor,
)
from sql_toolkit.developer.cache_diagnostics import summarize_cache
from sql_toolkit.developer.commands import (
    EXIT_FAIL,
    EXIT_OK,
    EXIT_WARNING,
    cache_main,
    doctor_main,
    info_main,
    init_main,
    mcp_setup_main,
)
from sql_toolkit.developer.configuration import (
    CONFIG_NAME,
    atomic_write,
    build_config,
    load_config,
)
from sql_toolkit.developer.diagnostics import (
    color_supported,
    render_cache,
    render_doctor,
    render_info,
    render_init,
    state_label,
)
from sql_toolkit.developer.distribution import build_distribution_info
from sql_toolkit.developer.mcp_setup import (
    SUPPORTED_CLIENTS,
    build_all,
)
from sql_toolkit.developer.mcp_setup import (
    build_config as build_mcp_config,
)
from sql_toolkit.developer.project_setup import detect_project, plan_init
from sql_toolkit.developer.serialization import dumps, write_json


class TempProject:
    """A throwaway project directory with an optional migration layout."""

    def __init__(self, layout="migrations", sql=None):
        self.layout = layout
        self.sql = sql or "CREATE TABLE public.t (id int);\n"

    def __enter__(self):
        self.root = Path(tempfile.mkdtemp())

        if self.layout:
            directory = self.root / self.layout
            directory.mkdir(parents=True)
            (directory / "0001_init.sql").write_text(
                self.sql, encoding="utf-8",
            )

        return self.root

    def __exit__(self, *exc):
        import shutil

        shutil.rmtree(self.root, ignore_errors=True)


class ModelTests(unittest.TestCase):
    def test_check_result_requires_fields(self):
        for changes in (
            {"check_id": ""},
            {"summary": ""},
        ):
            values = {
                "check_id": "x", "category": CheckCategory.RUNTIME,
                "state": CheckState.PASS, "summary": "s",
            }
            values.update(changes)

            with self.assertRaises(DevError):
                CheckResult(**values)

    def test_check_result_rejects_bad_state(self):
        with self.assertRaises(DevError):
            CheckResult(
                check_id="x", category=CheckCategory.RUNTIME,
                state="pass", summary="s",
            )

    def test_report_status_rolls_up(self):
        def check(state):
            return CheckResult(
                check_id=state, category=CheckCategory.RUNTIME,
                state=state, summary="s",
            )

        self.assertEqual(
            DoctorReport(checks=(check(CheckState.PASS),))
            .as_report()["status"],
            "pass",
        )
        self.assertEqual(
            DoctorReport(checks=(check(CheckState.WARNING),))
            .as_report()["status"],
            "warning",
        )
        self.assertEqual(
            DoctorReport(checks=(check(CheckState.FAIL),))
            .as_report()["status"],
            "fail",
        )

    def test_report_counts_every_state(self):
        result = run_doctor().as_report()
        self.assertEqual(
            sum(result["counts"].values()), len(result["checks"]),
        )

    def test_report_never_claims_network_or_sql(self):
        result = run_doctor().as_report()
        self.assertIs(result["network_accessed"], False)
        self.assertIs(result["credentials_collected"], False)
        self.assertIs(result["telemetry_sent"], False)
        self.assertIs(result["sql_executed"], False)

    def test_init_plan_defaults_to_not_applied(self):
        from sql_toolkit.developer.model import DetectedProject

        plan = InitPlan(
            project=DetectedProject(root="/x", kind="postgres"),
            config_path="/x/migrivex.json",
            config_contents="{}",
            created=True,
        )

        self.assertFalse(plan.applied)
        self.assertTrue(plan.as_report()["would_create"])


class EnvironmentTests(unittest.TestCase):
    def test_python_check_reports_version(self):
        result = environment.check_python()
        self.assertEqual(result.check_id, "runtime.python")
        self.assertIn(result.state, (CheckState.PASS, CheckState.FAIL))

    def test_python_check_fails_below_minimum(self):
        fake = mock.Mock(major=3, minor=9, micro=0)

        with mock.patch.object(environment.sys, "version_info", fake):
            result = environment.check_python()

        self.assertEqual(result.state, CheckState.FAIL)
        self.assertIsNotNone(result.recommendation)

    def test_package_check_reports_disagreement(self):
        """Installed metadata vs imported version must be reconciled."""

        with mock.patch.object(
            environment, "_installed_version", return_value="0.0.1",
        ):
            result = environment.check_package()

        self.assertEqual(result.state, CheckState.WARNING)

    def test_required_dependency_failure_is_reported(self):
        with mock.patch.object(
            environment, "_module_available",
            side_effect=lambda name: name != "pglast",
        ):
            result = environment.check_required_dependencies()

        self.assertEqual(result.state, CheckState.FAIL)
        self.assertIn("pglast", result.summary)

    def test_optional_dependency_absent_is_warning(self):
        with mock.patch.object(
            environment, "_module_available", return_value=False,
        ):
            result = environment.check_optional_dependencies()

        self.assertEqual(result.state, CheckState.WARNING)

    def test_engines_imported_not_claimed_functional(self):
        result = environment.check_engines()
        self.assertEqual(result.check_id, "engines.importable")
        self.assertIn(
            "not a functional test", result.summary.lower(),
        )

    def test_engine_availability_values(self):
        rows = environment.engine_availability()
        self.assertEqual(len(rows), 6)

        for _key, _name, _module, availability in rows:
            self.assertIn(
                availability,
                (
                    environment.EngineAvailability.IMPORTED,
                    environment.EngineAvailability.UNAVAILABLE,
                ),
            )

    def test_parser_and_mcp_checks_shape(self):
        for check in (environment.check_parser, environment.check_mcp):
            result = check()
            self.assertIsInstance(result, CheckResult)


class DoctorTests(unittest.TestCase):
    def test_shallow_doctor_marks_deep_skipped(self):
        report = run_doctor()
        deep = [
            item for item in report.checks
            if item.check_id == "engine.deep"
        ]
        self.assertEqual(len(deep), 1)
        self.assertEqual(deep[0].state, CheckState.SKIPPED)

    def test_shallow_doctor_is_offline(self):
        result = run_doctor().as_report()
        self.assertIs(result["network_accessed"], False)

    def test_deep_doctor_runs_engine_probes(self):
        report = run_doctor(deep=True)
        ids = {item.check_id for item in report.checks}
        self.assertIn("engine.deep.ast", ids)
        self.assertIn("engine.deep.error", ids)

        for item in report.checks:
            if item.check_id.startswith("engine.deep."):
                self.assertIn(
                    item.state, (CheckState.PASS, CheckState.WARNING,
                                 CheckState.FAIL),
                )

    def test_deep_ast_probe_parses(self):
        report = run_doctor(deep=True)
        ast_probe = next(
            item for item in report.checks
            if item.check_id == "engine.deep.ast"
        )
        self.assertEqual(ast_probe.state, CheckState.PASS)

    def test_deep_error_probe_never_verifies_root_cause(self):
        report = run_doctor(deep=True)
        error_probe = next(
            item for item in report.checks
            if item.check_id == "engine.deep.error"
        )
        evidence = dict(error_probe.evidence)
        self.assertEqual(evidence.get("root_cause_verified"), "false")

    def test_check_that_raises_becomes_fail(self):
        def boom(*_args, **_kwargs):
            raise RuntimeError("exploded")

        from sql_toolkit.developer import doctor as doctor_module

        with mock.patch.object(doctor_module, "SHALLOW_CHECKS", (boom,)):
            report = run_doctor()

        self.assertEqual(report.checks[0].state, CheckState.FAIL)

    def test_project_check_accepts_missing_directory(self):
        result = run_doctor(project="/definitely/not/here")
        project_checks = [
            item for item in result.checks
            if item.category is CheckCategory.PROJECT
        ]
        self.assertTrue(project_checks)
        for item in project_checks:
            self.assertIn(
                item.state, (CheckState.WARNING, CheckState.SKIPPED),
            )


class CapabilityTests(unittest.TestCase):
    def test_report_has_six_engines(self):
        report = capabilities.build_capability_report()
        self.assertEqual(len(report.engines), 6)

    def test_commands_include_developer_commands(self):
        commands = capabilities.build_capability_report().commands
        for name in ("doctor", "info", "init", "cache", "mcp-setup"):
            self.assertIn(name, commands)

    def test_mcp_tools_are_discovered_from_server(self):
        tools = capabilities._mcp_tools()
        self.assertEqual(len(tools), 12)
        self.assertIn("diagnose_error_v2", tools)

    def test_engine_commands_are_subset_of_cli(self):
        report = capabilities.build_capability_report()
        commands = set(report.commands)

        for engine in report.engines:
            for command in engine.commands:
                self.assertIn(command, commands)

    def test_engine_tools_are_subset_of_mcp(self):
        report = capabilities.build_capability_report()
        tools = set(report.mcp_tools)

        for engine in report.engines:
            for tool in engine.mcp_tools:
                self.assertIn(tool, tools)

    def test_no_hardcoded_tool_count(self):
        """MCP tool count follows the live registry, not a constant."""

        real = capabilities._mcp_tools()

        with mock.patch.object(capabilities, "_mcp_tools", return_value=()):
            report = capabilities.build_capability_report()

        self.assertEqual(len(report.mcp_tools), 0)
        self.assertTrue(real)

    def test_report_serializes(self):
        report = capabilities.build_capability_report().as_report()
        text = dumps(report)
        self.assertIn('"engines"', text)

    def test_optional_dependencies_present(self):
        report = capabilities.build_capability_report()
        names = {dep.name for dep in report.optional_dependencies}
        self.assertIn("tiktoken", names)

    def test_contracts_include_diagnostic_schema(self):
        report = capabilities.build_capability_report()
        names = {name for name, _version in report.contracts}
        self.assertIn("diagnostic", names)


class ProjectSetupTests(unittest.TestCase):
    def test_detects_supabase_layout(self):
        with TempProject(layout="supabase/migrations") as root:
            project = detect_project(root)

        self.assertEqual(project.kind, "supabase")
        self.assertIn("supabase/migrations",
                      project.migration_directories)
        self.assertTrue(project.evidence)

    def test_detects_postgres_layout(self):
        with TempProject(layout="migrations") as root:
            project = detect_project(root)

        self.assertEqual(project.kind, "postgres")

    def test_unknown_layout_is_reported_as_unknown(self):
        with tempfile.TemporaryDirectory() as root:
            project = detect_project(root)

        self.assertEqual(project.kind, "unknown")
        self.assertEqual(project.migration_directories, ())

    def test_missing_project_raises(self):
        with self.assertRaises(DevError):
            detect_project("/definitely/not/here")

    def test_migration_path_outside_project_raises(self):
        with TempProject() as root, self.assertRaises(DevError):
            detect_project(root, migrations="../evil")

    def test_plan_does_not_write_by_default(self):
        with TempProject(layout="migrations") as root:
            plan = plan_init(root)
            self.assertFalse((root / CONFIG_NAME).exists())

        self.assertTrue(plan.created)
        self.assertFalse(plan.applied)

    def test_plan_apply_writes_config(self):
        with TempProject(layout="migrations") as root:
            plan = plan_init(root, apply=True)
            self.assertTrue((root / CONFIG_NAME).exists())

        self.assertTrue(plan.applied)

    def test_plan_never_overwrites_existing_config(self):
        with TempProject(layout="migrations") as root:
            (root / CONFIG_NAME).write_text('{"schema_version": 1}',
                                            encoding="utf-8")
            plan = plan_init(root, apply=True)
            contents = (root / CONFIG_NAME).read_text(encoding="utf-8")

        self.assertFalse(plan.applied)
        self.assertEqual(contents, '{"schema_version": 1}')

    def test_plan_without_layout_does_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            plan = plan_init(root, apply=True)
            self.assertFalse((Path(root) / CONFIG_NAME).exists())

        self.assertFalse(plan.created)

    def test_symlinked_migration_directory_ignored(self):
        with TempProject() as root:
            link = root / "supabase"
            link.mkdir()

            try:
                os.symlink(root / "migrations",
                           link / "migrations", target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")

            project = detect_project(root)

        self.assertNotIn("supabase/migrations",
                         project.migration_directories)


class ConfigurationTests(unittest.TestCase):
    def test_build_config_is_stable(self):
        from sql_toolkit.developer.model import DetectedProject

        project = DetectedProject(
            root="/p", kind="postgres",
            migration_directories=("migrations",),
        )

        first = build_config(project)
        second = build_config(project)
        self.assertEqual(first, second)
        self.assertIn("schema_version", json.loads(first))

    def test_load_absent_returns_none(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertIsNone(load_config(root))

    def test_load_invalid_json_raises(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / CONFIG_NAME).write_text("{not json",
                                                 encoding="utf-8")
            with self.assertRaises(DevError):
                load_config(root)

    def test_load_non_object_raises(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / CONFIG_NAME).write_text("[]", encoding="utf-8")
            with self.assertRaises(DevError):
                load_config(root)

    def test_load_bad_directories_type_raises(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / CONFIG_NAME).write_text(
                '{"migration_directories": [1, 2]}', encoding="utf-8",
            )
            with self.assertRaises(DevError):
                load_config(root)

    def test_valid_config_loads(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / CONFIG_NAME).write_text(
                '{"schema_version": 1, '
                '"migration_directories": ["migrations"]}',
                encoding="utf-8",
            )
            data = load_config(root)

        self.assertEqual(data["migration_directories"], ["migrations"])

    def test_atomic_write_replaces(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "out.json"
            atomic_write(path, "first")
            atomic_write(path, "second")
            self.assertEqual(path.read_text(encoding="utf-8"), "second")

    def test_atomic_write_leaves_no_temp_file(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "out.json"
            atomic_write(path, "x")
            leftovers = [
                item for item in Path(root).iterdir()
                if item.name != "out.json"
            ]
        self.assertEqual(leftovers, [])

    def test_oversize_config_raises(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / CONFIG_NAME).write_text(
                "x" * (300 * 1024), encoding="utf-8",
            )
            with self.assertRaises(DevError):
                load_config(root)


class CacheDiagnosticsTests(unittest.TestCase):
    def test_missing_cache_reports_unavailable(self):
        with tempfile.TemporaryDirectory() as root:
            summary = summarize_cache(Path(root) / "absent")
        self.assertFalse(summary.available)

    def test_empty_cache_is_available(self):
        with tempfile.TemporaryDirectory() as root:
            summary = summarize_cache(root)
        self.assertTrue(summary.available)
        self.assertEqual(summary.record_count, 0)

    def test_counts_records_and_bytes(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "a.json").write_text(
                '{"schema_version": 1}', encoding="utf-8",
            )
            summary = summarize_cache(root)

        self.assertEqual(summary.record_count, 1)
        self.assertGreater(summary.total_bytes, 0)

    def test_corrupt_record_degrades_integrity(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "bad.json").write_text("not json",
                                                encoding="utf-8")
            summary = summarize_cache(root)

        self.assertEqual(summary.integrity, "degraded")

    def test_incompatible_schema_flagged(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "a.json").write_text(
                '{"schema_version": 99}', encoding="utf-8",
            )
            summary = summarize_cache(root)

        self.assertFalse(summary.compatible)

    def test_never_deletes_records(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "a.json").write_text(
                '{"schema_version": 1}', encoding="utf-8",
            )
            summarize_cache(root)
            self.assertTrue((Path(root) / "a.json").exists())


class DistributionTests(unittest.TestCase):
    def test_info_is_well_formed(self):
        info = build_distribution_info()
        report = info.as_report()
        for key in ("name", "version", "requires_python", "entry_points"):
            self.assertIn(key, report)

    def test_source_checkout_is_reported(self):
        import importlib.metadata

        with mock.patch(
            "importlib.metadata.metadata",
            side_effect=importlib.metadata.PackageNotFoundError,
        ):
            info = build_distribution_info()

        self.assertFalse(info.metadata_ok)
        self.assertTrue(info.reasons)


class McpSetupTests(unittest.TestCase):
    def test_all_supported_clients_generate(self):
        proposals = build_all("/tmp/project")
        for client in SUPPORTED_CLIENTS:
            self.assertIn(client, proposals)

    def test_claude_code_shape(self):
        text, _target, _notes = build_mcp_config(
            "claude_code", "/p",
        )
        data = json.loads(text)
        self.assertIn("mcpServers", data)
        self.assertEqual(
            data["mcpServers"]["migrivex"]["command"], "migrivex-mcp",
        )
        self.assertEqual(
            data["mcpServers"]["migrivex"]["args"][0], "--project",
        )

    def test_codex_shape_is_valid_toml(self):
        import tomllib

        text, _target, _notes = build_mcp_config("codex", "/p")
        data = tomllib.loads(text)
        self.assertIn("mcp_servers", data)
        self.assertEqual(
            data["mcp_servers"]["migrivex"]["command"], "migrivex-mcp",
        )

    def test_vscode_shape(self):
        text, _target, _notes = build_mcp_config("vscode", "/p")
        data = json.loads(text)
        self.assertEqual(data["servers"]["migrivex"]["type"], "stdio")

    def test_unsupported_client_raises(self):
        with self.assertRaises(DevError):
            build_mcp_config("not-a-client", "/p")

    def test_no_tokens_in_any_config(self):
        proposals = build_all("/p")

        for proposal in proposals.values():
            lowered = proposal["config"].lower()

            for forbidden in ("token", "api_key", "apikey", "secret",
                              "password"):
                self.assertNotIn(forbidden, lowered)

    def test_only_stdio_offered(self):
        proposals = build_all("/p")

        for proposal in proposals.values():
            lowered = proposal["config"].lower()
            self.assertNotIn('"sse"', lowered)
            self.assertNotIn('"http"', lowered)


class DiagnosticsRenderTests(unittest.TestCase):
    def test_state_labels(self):
        self.assertEqual(state_label("pass"), "PASS")
        self.assertEqual(state_label("warning"), "WARN")
        self.assertEqual(state_label("fail"), "FAIL")

    def test_no_color_env_disables_colour(self):
        with mock.patch.dict(os.environ, {"NO_COLOR": "1"}):
            supported, reason = color_supported(io.StringIO())
        self.assertFalse(supported)
        self.assertIn("NO_COLOR", reason)

    def test_ci_env_disables_colour(self):
        with mock.patch.dict(os.environ, {"CI": "true"}, clear=True):
            supported, _reason = color_supported(io.StringIO())
        self.assertFalse(supported)

    def test_redirected_stream_disables_colour(self):
        supported, _reason = color_supported(io.StringIO())
        self.assertFalse(supported)

    def test_doctor_rendering_has_no_ansi_when_disabled(self):
        document = run_doctor().as_report()
        text = render_doctor(document, enabled=False)
        self.assertNotIn("\x1b[", text)
        self.assertIn("migrivex doctor", text)

    def test_doctor_rendering_has_ansi_when_enabled(self):
        document = run_doctor().as_report()
        text = render_doctor(document, enabled=True)
        self.assertIn("\x1b[", text)

    def test_info_rendering_never_emits_ansi_when_disabled(self):
        document = capabilities.build_capability_report().as_report()
        text = render_info(document, enabled=False)
        self.assertNotIn("\x1b[", text)

    def test_init_rendering_shows_preview(self):
        from sql_toolkit.developer.model import DetectedProject

        plan = InitPlan(
            project=DetectedProject(
                root="/p", kind="postgres",
                migration_directories=("migrations",),
            ),
            config_path="/p/migrivex.json",
            config_contents="{}",
            created=True,
        ).as_report()

        text = render_init(plan, enabled=False)
        self.assertIn("would create", text)
        self.assertIn("--apply", text)

    def test_cache_rendering_unavailable(self):
        text = render_cache({"available": False}, enabled=False)
        self.assertIn("no cache", text)


class SerializationTests(unittest.TestCase):
    def test_dumps_is_deterministic(self):
        document = {"b": 1, "a": [2, 3]}
        self.assertEqual(dumps(document), dumps(document))

    def test_dumps_sorts_keys(self):
        self.assertEqual(dumps({"b": 1, "a": 2}), '{"a":2,"b":1}')

    def test_dumps_rejects_non_finite(self):
        with self.assertRaises(DevError):
            dumps({"x": float("nan")})

    def test_oversize_document_becomes_bounded_marker(self):
        text = dumps({"data": "x" * 5000}, max_bytes=200)
        parsed = json.loads(text)
        self.assertEqual(parsed["status"], "resource_limit")
        self.assertTrue(parsed["truncated"])
        self.assertLessEqual(len(text.encode("utf-8")), 200)

    def test_write_json_adds_newline(self):
        buffer = io.StringIO()
        write_json({"a": 1}, buffer)
        self.assertTrue(buffer.getvalue().endswith("\n"))


class CommandTests(unittest.TestCase):
    def _run(self, handler, argv):
        buffer = io.StringIO()
        old = os.environ.pop("NO_COLOR", None)

        try:
            with mock.patch("sys.stdout", buffer):
                code = handler(argv)
        finally:
            if old is not None:
                os.environ["NO_COLOR"] = old

        return code, buffer.getvalue()

    def test_doctor_json_is_parseable(self):
        code, output = self._run(doctor_main, ["--json"])
        document = json.loads(output)
        self.assertIn(code, (EXIT_OK, EXIT_WARNING, EXIT_FAIL))
        self.assertEqual(document["command"], "doctor")

    def test_doctor_json_has_no_ansi(self):
        _code, output = self._run(doctor_main, ["--json"])
        self.assertNotIn("\x1b[", output)

    def test_info_json_counts_engines(self):
        code, output = self._run(info_main, ["--json"])
        document = json.loads(output)
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(len(document["engines"]), 6)

    def test_init_json_preview(self):
        with TempProject(layout="migrations") as root:
            code, output = self._run(
                init_main, ["--project", str(root), "--json"],
            )
            created = (Path(root) / CONFIG_NAME).exists()

        self.assertFalse(created)
        self.assertEqual(code, EXIT_OK)
        self.assertTrue(json.loads(output)["would_create"])

    def test_cache_json(self):
        code, output = self._run(cache_main, ["--json"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("available", json.loads(output))

    def test_mcp_setup_json_writes_nothing(self):
        code, output = self._run(mcp_setup_main, ["--json"])
        document = json.loads(output)
        self.assertEqual(code, EXIT_OK)
        self.assertFalse(document["written"])
        self.assertFalse(document["credentials_requested"])

    def test_init_nonexistent_project_fails(self):
        code, output = self._run(
            init_main, ["--project", "/definitely/not/here", "--json"],
        )
        self.assertEqual(code, EXIT_FAIL)
        self.assertEqual(json.loads(output)["status"], "invalid_request")


class CliIntegrationTests(unittest.TestCase):
    def test_developer_commands_registered(self):
        from sql_toolkit.cli import DEVELOPER_COMMANDS

        for name in ("doctor", "info", "init", "cache", "mcp-setup"):
            self.assertIn(name, DEVELOPER_COMMANDS)

    def test_docker_doctor_preserved(self):
        from sql_toolkit.cli import COMMANDS

        self.assertIn("doctor-docker", COMMANDS)
        self.assertEqual(COMMANDS["doctor-docker"][0], "docker_doctor.py")


if __name__ == "__main__":
    unittest.main()
