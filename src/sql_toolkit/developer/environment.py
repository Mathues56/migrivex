"""Environment Intelligence (Phase 01).

Local, offline checks about the interpreter, the installed package and its
optional pieces. Every check reports what it actually observed. Import alone
is reported as ``imported``, never as ``functional``.

No network. No credentials. No telemetry. No subprocess unless ``deep`` is
explicitly requested, and even then only interpreter-local probes.
"""

import importlib.metadata
import importlib.util
import platform
import sys

from .model import (
    CheckCategory,
    CheckResult,
    CheckState,
    EngineAvailability,
)

#: Minimum interpreter the package declares (``requires-python``).
MIN_PYTHON = (3, 11)

#: Import names whose absence changes what an engine can do.
OPTIONAL_IMPORTS = (
    ("pglast", "SQL parsing for AST, graph and preflight engines", True),
    ("mcp", "MCP stdio server and client transport", True),
    ("tiktoken", "Exact token counting for Context Optimizer V3", False),
)

#: Engine modules, keyed by the developer-facing engine name.
ENGINE_MODULES = (
    ("engine_01_ast_v2", "PostgreSQL AST V2", "sql_toolkit.postgres_ast"),
    ("engine_02_graph_v2", "Dependency Graph V2",
     "sql_toolkit.dependency_graph_v2"),
    ("engine_03_security_v2", "Security Intelligence V2",
     "sql_toolkit.security_v2"),
    ("engine_04_preflight_v2", "Migration Preflight V2",
     "sql_toolkit.preflight_v2"),
    ("engine_05_context_v3", "Context Optimizer V3",
     "sql_toolkit.context_v3"),
    ("engine_06_error_v2", "Error Intelligence V2",
     "sql_toolkit.error_v2"),
)


def _installed_version(name):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None
    except (OSError, ValueError):
        return None


def _module_available(name):
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def check_python():
    """Interpreter version against the declared minimum."""

    version = sys.version_info
    current = f"{version.major}.{version.minor}.{version.micro}"
    minimum = f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]}"

    if (version.major, version.minor) >= MIN_PYTHON:
        state = CheckState.PASS
        summary = f"Python {current} satisfies >= {minimum}."
        recommendation = None
    else:
        state = CheckState.FAIL
        summary = f"Python {current} is below the required {minimum}."
        recommendation = f"Install Python {minimum} or newer."

    return CheckResult(
        check_id="runtime.python",
        category=CheckCategory.RUNTIME,
        state=state,
        summary=summary,
        evidence=(
            ("version", current),
            ("required", f">={minimum}"),
            ("implementation", platform.python_implementation()),
            ("platform", sys.platform),
        ),
        recommendation=recommendation,
    )


def check_package():
    """The installed ``migrivex`` distribution is present and readable."""

    version = _installed_version("migrivex")

    if version is None:
        return CheckResult(
            check_id="package.installed",
            category=CheckCategory.PACKAGE,
            state=CheckState.WARNING,
            summary=(
                "migrivex is importable but no installed distribution "
                "metadata was found (likely a source checkout)."
            ),
            evidence=(("version", "unknown"),),
            recommendation=(
                "Install the wheel (pip install .) to record distribution "
                "metadata."
            ),
        )

    import sql_toolkit

    runtime_version = getattr(sql_toolkit, "__version__", None)

    if runtime_version is None or runtime_version != version:
        return CheckResult(
            check_id="package.installed",
            category=CheckCategory.PACKAGE,
            state=CheckState.WARNING,
            summary=(
                "Installed metadata and the imported package disagree on "
                "the version."
            ),
            evidence=(
                ("metadata_version", str(version)),
                ("imported_version", str(runtime_version)),
            ),
            recommendation=(
                "Reinstall from the wheel to align metadata and code."
            ),
        )

    return CheckResult(
        check_id="package.installed",
        category=CheckCategory.PACKAGE,
        state=CheckState.PASS,
        summary=f"migrivex {version} is installed and importable.",
        evidence=(
            ("version", str(version)),
            ("imported_version", str(runtime_version)),
        ),
    )


def check_required_dependencies():
    """Required runtime dependencies (pglast, mcp)."""

    missing = []

    for name, _purpose, required in OPTIONAL_IMPORTS:
        if not required:
            continue

        if not _module_available(name):
            missing.append(name)

    if missing:
        return CheckResult(
            check_id="dependencies.required",
            category=CheckCategory.PACKAGE,
            state=CheckState.FAIL,
            summary=(
                "Required dependency missing: " + ", ".join(missing) + "."
            ),
            evidence=tuple(
                (name, "missing") for name in missing
            ),
            recommendation=(
                "Reinstall migrivex so its required dependencies are "
                "resolved."
            ),
        )

    return CheckResult(
        check_id="dependencies.required",
        category=CheckCategory.PACKAGE,
        state=CheckState.PASS,
        summary="Required dependencies are importable.",
        evidence=tuple(
            (name, "available")
            for name, _purpose, required in OPTIONAL_IMPORTS
            if required
        ),
    )


def check_optional_dependencies():
    """Optional dependencies such as tiktoken."""

    rows = tuple(
        (name, "available" if _module_available(name) else "absent")
        for name, _purpose, required in OPTIONAL_IMPORTS
        if not required
    )

    absent = [name for name, state in rows if state == "absent"]

    if absent:
        return CheckResult(
            check_id="dependencies.optional",
            category=CheckCategory.PACKAGE,
            state=CheckState.WARNING,
            summary=(
                "Optional dependency absent: " + ", ".join(absent) +
                "; exact token counting falls back to an estimate."
            ),
            evidence=rows,
            recommendation=(
                "Install tiktoken only if exact token counts are required."
            ),
        )

    return CheckResult(
        check_id="dependencies.optional",
        category=CheckCategory.PACKAGE,
        state=CheckState.PASS,
        summary="Optional dependencies are available.",
        evidence=rows,
    )


def engine_availability():
    """Per-engine availability: imported, functional, or unavailable.

    Import is the only thing checked here. ``FUNCTIONAL`` is set by the deep
    path, which actually runs a tiny probe; the shallow doctor never claims
    it.
    """

    results = []

    for key, name, module in ENGINE_MODULES:
        if not _module_available(module):
            availability = EngineAvailability.UNAVAILABLE
        else:
            try:
                importlib.import_module(module)
            except Exception:
                availability = EngineAvailability.UNAVAILABLE
            else:
                availability = EngineAvailability.IMPORTED

        results.append((key, name, module, availability))

    return tuple(results)


def check_engines():
    """The six engines import cleanly."""

    rows = engine_availability()
    unavailable = [
        name for _key, name, _module, availability in rows
        if availability is EngineAvailability.UNAVAILABLE
    ]

    evidence = tuple(
        (name, str(availability))
        for _key, name, _module, availability in rows
    )

    if unavailable:
        return CheckResult(
            check_id="engines.importable",
            category=CheckCategory.ENGINE,
            state=CheckState.FAIL,
            summary=(
                "Engines failed to import: " + ", ".join(unavailable) + "."
            ),
            evidence=evidence,
            recommendation=(
                "Reinstall the package; a broken install should not run "
                "analysis."
            ),
        )

    return CheckResult(
        check_id="engines.importable",
        category=CheckCategory.ENGINE,
        state=CheckState.PASS,
        summary="All six engines import. Import is not a functional test.",
        evidence=evidence,
        recommendation=(
            "Run `migrivex doctor --deep` to exercise each engine."
        ),
    )


def check_parser():
    """The PostgreSQL parser is importable and reports a version."""

    if not _module_available("pglast"):
        return CheckResult(
            check_id="engine.parser",
            category=CheckCategory.ENGINE,
            state=CheckState.FAIL,
            summary="The PostgreSQL parser (pglast) is not importable.",
            evidence=(("pglast", "missing"),),
            recommendation="Reinstall migrivex to restore pglast.",
        )

    try:
        import pglast

        version = getattr(pglast, "__version__", None)
    except Exception:
        version = None

    return CheckResult(
        check_id="engine.parser",
        category=CheckCategory.ENGINE,
        state=CheckState.PASS,
        summary="The PostgreSQL parser (pglast) is importable.",
        evidence=(("pglast", str(version or "unknown")),),
    )


def check_mcp():
    """The MCP transport library is importable. No connection is made."""

    if not _module_available("mcp"):
        return CheckResult(
            check_id="tooling.mcp",
            category=CheckCategory.TOOLING,
            state=CheckState.FAIL,
            summary="The MCP library is not importable.",
            evidence=(("mcp", "missing"),),
            recommendation="Reinstall migrivex to restore the MCP library.",
        )

    version = _installed_version("mcp")

    return CheckResult(
        check_id="tooling.mcp",
        category=CheckCategory.TOOLING,
        state=CheckState.PASS,
        summary="The MCP library is importable. No connection was opened.",
        evidence=(
            ("mcp", str(version or "unknown")),
            ("transport", "stdio"),
        ),
    )


def check_ansi_terminal():
    """Terminal supports colour and how the environment influences output."""

    from .diagnostics import color_supported

    supported, reason = color_supported(sys.stdout)

    return CheckResult(
        check_id="tooling.terminal",
        category=CheckCategory.TOOLING,
        state=CheckState.PASS if supported else CheckState.NOT_APPLICABLE,
        summary=(
            "Colour output is enabled."
            if supported
            else f"Plain output ({reason})."
        ),
        evidence=(
            ("colour", "yes" if supported else "no"),
            ("reason", reason),
            ("isatty", str(bool(getattr(sys.stdout, "isatty", None) and
                                 sys.stdout.isatty()))),
        ),
    )


def check_project_directory(project=None):
    """The current/declared project directory is readable."""

    from pathlib import Path

    target = Path(project) if project else Path.cwd()

    try:
        resolved = target.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        return CheckResult(
            check_id="project.directory",
            category=CheckCategory.PROJECT,
            state=CheckState.WARNING,
            summary=f"Project directory could not be resolved: {target}.",
            evidence=(("path", str(target)), ("error", type(exc).__name__)),
            recommendation=(
                "Run doctor inside an existing project directory."
            ),
        )

    if not resolved.is_dir():
        return CheckResult(
            check_id="project.directory",
            category=CheckCategory.PROJECT,
            state=CheckState.WARNING,
            summary="The project path is not a directory.",
            evidence=(("path", str(resolved)),),
            recommendation="Point --project at a directory.",
        )

    return CheckResult(
        check_id="project.directory",
        category=CheckCategory.PROJECT,
        state=CheckState.PASS,
        summary="The project directory is readable.",
        evidence=(("path", str(resolved)),),
    )


def check_write_permission(project=None):
    """The process can read the project; writes are only probed in tmp."""

    from pathlib import Path

    target = Path(project) if project else Path.cwd()

    try:
        resolved = target.resolve(strict=True)
    except (OSError, RuntimeError):
        return CheckResult(
            check_id="project.readable",
            category=CheckCategory.PROJECT,
            state=CheckState.SKIPPED,
            summary="Project path unavailable; readability not checked.",
            evidence=(("path", str(target)),),
        )

    readable = resolved.is_dir() and any(resolved.iterdir())

    return CheckResult(
        check_id="project.readable",
        category=CheckCategory.PROJECT,
        state=CheckState.PASS if readable else CheckState.WARNING,
        summary=(
            "The project directory is readable."
            if readable
            else "The project directory is empty."
        ),
        evidence=(("path", str(resolved)),),
        recommendation=(
            None if readable else "Run `migrivex init` to configure it."
        ),
    )


__all__ = [
    "ENGINE_MODULES",
    "MIN_PYTHON",
    "OPTIONAL_IMPORTS",
    "check_ansi_terminal",
    "check_engines",
    "check_mcp",
    "check_optional_dependencies",
    "check_package",
    "check_parser",
    "check_project_directory",
    "check_python",
    "check_required_dependencies",
    "check_write_permission",
    "engine_availability",
]
