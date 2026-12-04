"""Capability discovery (Phase 01).

Everything reported here is derived from live registries and installed
metadata, never from a hardcoded count:

- engines come from the module table in :mod:`environment`;
- CLI commands come from ``sql_toolkit.cli.COMMANDS``;
- MCP tools are read from the server's registered tool set by inspecting the
  built server, so a promoted or removed tool changes the answer;
- optional dependencies come from :mod:`environment`.

No stubs, no placeholder numbers.
"""

import sys

from .environment import (
    OPTIONAL_IMPORTS,
    _module_available,
    engine_availability,
)
from .model import (
    CapabilityReport,
    EngineCapability,
    OptionalDependency,
)

#: CLI commands that are not dispatched through ``COMMANDS``.
EXTRA_COMMANDS = ("mcp", "selftest")

#: Engine entry points surfaced to a developer.
ENGINE_ENTRY_POINTS = {
    "engine_01_ast_v2": "sql_toolkit.postgres_ast:extract",
    "engine_02_graph_v2": "sql_toolkit.dependency_graph_v2:"
                          "build_structured_graph",
    "engine_03_security_v2": "sql_toolkit.security_v2:mcp_adapter."
                             "security_review_v2",
    "engine_04_preflight_v2": "sql_toolkit.preflight_v2:"
                              "MigrationPreflightEngine.analyze",
    "engine_05_context_v3": "sql_toolkit.context_v3:"
                            "ContextOptimizerV3.optimize_document",
    "engine_06_error_v2": "sql_toolkit.error_v2:ErrorIntelligenceV2.diagnose",
}


def _version():
    import sql_toolkit

    return getattr(sql_toolkit, "__version__", "unknown")


def _cli_commands():
    from sql_toolkit.cli import COMMANDS, DEVELOPER_COMMANDS

    ordered = tuple(COMMANDS) + tuple(DEVELOPER_COMMANDS) + EXTRA_COMMANDS

    # Deduplicate while preserving order.
    seen = set()
    unique = []

    for name in ordered:
        if name not in seen:
            seen.add(name)
            unique.append(name)

    return tuple(unique)


def _mcp_tools():
    """Registered MCP tool names, read from the live server definition.

    The server registers tools with ``@server.tool()`` inside
    ``create_server``. Building a server against a temporary directory is
    cheap and opens no connection, but the tool registry is a private detail,
    so several shapes are tried and an empty result is honest rather than
    guessed.
    """

    try:
        from sql_toolkit import mcp_server
    except Exception:
        return ()

    import tempfile

    try:
        with tempfile.TemporaryDirectory() as tmp:
            # The server requires a resolvable, non-empty migration directory;
            # write one tiny statement so the tool registry builds without
            # touching the user's project or opening a connection.
            from pathlib import Path

            directory = Path(tmp) / "migrations"
            directory.mkdir()
            (directory / "0001_probe.sql").write_text(
                "CREATE TABLE public.probe (id int);\n", encoding="utf-8",
            )

            server = mcp_server.create_server(tmp)
    except Exception:
        return ()

    # Newer MCP SDKs expose a tool manager holding a ``_tools`` mapping.
    for holder_path in ("_tool_manager", "tool_manager"):
        holder = getattr(server, holder_path, None)

        if holder is None:
            continue

        for attr in ("_tools", "tools"):
            registry = getattr(holder, attr, None)

            if isinstance(registry, dict) and registry:
                return tuple(sorted(str(name) for name in registry))

    return ()


def _engine_capabilities():
    commands = set(_cli_commands())
    tools = set(_mcp_tools())

    engine_commands = {
        "engine_01_ast_v2": ("ast",),
        "engine_02_graph_v2": ("graph",),
        "engine_03_security_v2": ("security",),
        "engine_04_preflight_v2": ("preflight-v2",),
        "engine_05_context_v3": ("context-v3",),
        "engine_06_error_v2": ("diagnose-v2",),
    }

    engine_tools = {
        "engine_01_ast_v2": (),
        "engine_02_graph_v2": (
            "search_dependencies", "inspect_impact", "inspect_cycles",
        ),
        "engine_03_security_v2": ("inspect_security_v2",),
        "engine_04_preflight_v2": ("inspect_preflight_v2",),
        "engine_05_context_v3": ("inspect_context_v3",),
        "engine_06_error_v2": ("diagnose_error_v2",),
    }

    capabilities = []

    for key, name, module, availability in engine_availability():
        capabilities.append(EngineCapability(
            key=key,
            name=name,
            module=module,
            entry_point=ENGINE_ENTRY_POINTS.get(key, module),
            availability=availability,
            commands=tuple(
                item for item in engine_commands.get(key, ())
                if item in commands
            ),
            mcp_tools=tuple(
                item for item in engine_tools.get(key, ())
                if item in tools
            ),
        ))

    return tuple(capabilities)


def _optional_dependencies():
    return tuple(
        OptionalDependency(
            name=name,
            purpose=purpose,
            available=_module_available(name),
            required=required,
        )
        for name, purpose, required in OPTIONAL_IMPORTS
        if not required
    )


def _contracts():
    from sql_toolkit.context_v3 import CONTEXT_SCHEMA_VERSION
    from sql_toolkit.error_v2 import SCHEMA_VERSION as diagnostic_schema

    contracts = [
        ("diagnostic", str(diagnostic_schema)),
        ("context", str(CONTEXT_SCHEMA_VERSION)),
    ]

    try:
        from sql_toolkit.preflight_v2 import SCHEMA_VERSION as preflight_schema

        contracts.append(("preflight", str(preflight_schema)))
    except ImportError:
        pass

    return tuple(sorted(contracts))


def build_capability_report():
    """Return the ``info`` report derived from live interfaces."""

    engines = _engine_capabilities()

    return CapabilityReport(
        version=_version(),
        python_version=".".join(str(part) for part in sys.version_info[:3]),
        engines=engines,
        commands=_cli_commands(),
        mcp_tools=_mcp_tools(),
        optional_dependencies=_optional_dependencies(),
        contracts=_contracts(),
        limitations=(
            (
                "Engines are reported as imported; `doctor --deep` "
                "exercises them."
            ),
            (
                "MCP tool names are read from the installed server; no "
                "connection is opened."
            ),
        ),
    )


__all__ = [
    "ENGINE_ENTRY_POINTS",
    "EXTRA_COMMANDS",
    "build_capability_report",
]
