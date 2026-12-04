"""Doctor orchestration (Phase 01).

The shallow doctor is fast: it checks the interpreter, the installed package,
dependencies and module importability, and touches the project directory
read-only. The ``--deep`` path additionally *runs* one tiny probe per engine,
so a working import is never mistaken for a working engine.

A deep probe is still bounded and local: it parses a fixed snippet in memory,
never touches a database and never writes outside a temporary directory.
"""

from . import environment
from .model import (
    CheckCategory,
    CheckResult,
    CheckState,
    DoctorReport,
)

#: Every check the shallow doctor runs, in report order.
SHALLOW_CHECKS = (
    environment.check_python,
    environment.check_package,
    environment.check_required_dependencies,
    environment.check_optional_dependencies,
    environment.check_parser,
    environment.check_engines,
    environment.check_mcp,
    environment.check_ansi_terminal,
)

#: A self-contained snippet used by the deep engine probes.
PROBE_SQL = "CREATE TABLE public.orders (id int PRIMARY KEY);"


def _safe(check, *args, **kwargs):
    """Run one check; a raising check becomes a FAIL, never a crash."""

    try:
        return check(*args, **kwargs)
    except Exception as exc:
        return CheckResult(
            check_id=getattr(check, "__name__", "unknown"),
            category=CheckCategory.RUNTIME,
            state=CheckState.FAIL,
            summary=(
                f"Check {getattr(check, '__name__', '?')} raised "
                f"{type(exc).__name__}."
            ),
            evidence=(("error", str(exc)[:200]),),
            recommendation="Report this as a bug with the command output.",
        )


def _deep_probes():
    """Run one bounded functional probe per engine."""

    probes = []

    # Engine 01: AST extraction over a fixed snippet.
    try:
        from sql_toolkit.postgres_ast import extract

        report = extract(PROBE_SQL, "probe.sql")
        objects = report.get("objects") if isinstance(report, dict) else None

        ok = bool(objects)

        probes.append(CheckResult(
            check_id="engine.deep.ast",
            category=CheckCategory.ENGINE,
            state=CheckState.PASS if ok else CheckState.WARNING,
            summary=(
                "PostgreSQL AST V2 parsed a probe statement."
                if ok
                else "PostgreSQL AST V2 returned no objects for a "
                     "known-good statement."
            ),
            evidence=(("objects", str(len(objects or ()))),),
        ))
    except Exception as exc:
        probes.append(_probe_fail("engine.deep.ast", "AST V2", exc))

    # Engine 06: full diagnostic over a structured error.
    try:
        from sql_toolkit.error_v2 import ErrorIntelligenceV2

        result = ErrorIntelligenceV2().diagnose(
            {"sqlstate": "42P01", "schema": "public", "table": "orders"},
        )

        ok = bool(result.hypotheses)

        probes.append(CheckResult(
            check_id="engine.deep.error",
            category=CheckCategory.ENGINE,
            state=CheckState.PASS if ok else CheckState.WARNING,
            summary=(
                "Error Intelligence V2 produced bounded hypotheses."
                if ok
                else "Error Intelligence V2 produced no hypotheses for a "
                     "known condition."
            ),
            evidence=(
                ("status", str(result.status)),
                ("hypotheses", str(len(result.hypotheses))),
                ("root_cause_verified", "false"),
            ),
        ))
    except Exception as exc:
        probes.append(_probe_fail("engine.deep.error", "Error V2", exc))

    return tuple(probes)


def _probe_fail(check_id, label, exc):
    return CheckResult(
        check_id=check_id,
        category=CheckCategory.ENGINE,
        state=CheckState.FAIL,
        summary=f"{label} probe raised {type(exc).__name__}.",
        evidence=(("error", str(exc)[:200]),),
        recommendation="Reinstall the package and report the failure.",
    )


def run_doctor(*, project=None, deep=False):
    """Return a :class:`DoctorReport`."""

    checks = []

    for check in SHALLOW_CHECKS:
        checks.append(_safe(check))

    checks.append(_safe(environment.check_project_directory, project))
    checks.append(_safe(environment.check_write_permission, project))

    if deep:
        checks.extend(_deep_probes())
    else:
        checks.append(CheckResult(
            check_id="engine.deep",
            category=CheckCategory.ENGINE,
            state=CheckState.SKIPPED,
            summary=(
                "Deep engine probes were not run."
            ),
            recommendation="Run `migrivex doctor --deep` to exercise engines.",
        ))

    limitations = []

    if not deep:
        limitations.append(
            "Import checks do not prove an engine runs; use --deep."
        )

    return DoctorReport(
        checks=tuple(checks),
        scope="local",
        deep=bool(deep),
        limitations=tuple(limitations),
    )


__all__ = [
    "PROBE_SQL",
    "SHALLOW_CHECKS",
    "run_doctor",
]
