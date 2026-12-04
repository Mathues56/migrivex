"""Terminal presentation for Developer Experience commands (Phase 01).

Standard library only. Colour is opt-in and never leaks into JSON. The
Render layer decides once whether to emit ANSI, honouring ``NO_COLOR``,
``CLICOLOR``, ``TERM=dumb``, redirected output and common CI variables, so
the same command is safe to pipe into another tool.
"""

import os
import sys

#: Institutional green, matched to the visual identity.
GREEN = "32"
DIM = "2"
BOLD = "1"
RED = "31"
YELLOW = "33"
CYAN = "36"

_STATE_COLORS = {
    "pass": GREEN,
    "warning": YELLOW,
    "fail": RED,
    "skipped": DIM,
    "not_applicable": DIM,
}

_STATE_GLYPHS = {
    "pass": "PASS",
    "warning": "WARN",
    "fail": "FAIL",
    "skipped": "SKIP",
    "n/a": "N/A",
}


def color_supported(stream):
    """Return ``(supported, reason)`` for ANSI colour on ``stream``."""

    if os.environ.get("NO_COLOR"):
        return False, "NO_COLOR set"

    if os.environ.get("MIGRIVEX_NO_COLOR"):
        return False, "MIGRIVEX_NO_COLOR set"

    if os.environ.get("TERM", "") == "dumb":
        return False, "TERM=dumb"

    if os.environ.get("CLICOLOR", "") == "0":
        return False, "CLICOLOR=0"

    # Common CI markers: keep logs free of escape codes.
    for variable in ("CI", "GITHUB_ACTIONS", "GITLAB_CI", "TF_BUILD",
                     "BUILDKITE", "CIRCLECI"):
        if os.environ.get(variable):
            return False, f"{variable} set"

    if stream is None or not hasattr(stream, "isatty"):
        return False, "not a tty"

    try:
        if not stream.isatty():
            return False, "redirected"
    except (OSError, ValueError):
        return False, "stream unavailable"

    return True, "tty"


class Style:
    """Minimal ANSI wrapper that degrades to plain text."""

    def __init__(self, enabled):
        self.enabled = bool(enabled)

    def wrap(self, text, *codes):
        if not self.enabled or not codes:
            return text

        prefix = "".join(f"\x1b[{code}m" for code in codes)
        return f"{prefix}{text}\x1b[0m"

    def state(self, state_text):
        return self.wrap(
            state_text, _STATE_COLORS.get(state_text.lower(), BOLD)
        )

    def dim(self, text):
        return self.wrap(text, DIM)

    def bold(self, text):
        return self.wrap(text, BOLD)

    def green(self, text):
        return self.wrap(text, GREEN)


def state_label(state):
    return _STATE_GLYPHS.get(state, state.upper()[:8])


def render_doctor(report, enabled=False, stream=None):
    """Render a human doctor report. Returns the text (no trailing newline)."""

    style = Style(enabled)
    stream = stream or sys.stdout

    lines = []
    lines.append(style.bold("migrivex doctor"))
    lines.append(style.dim(
        f"scope: {report['scope']}  deep: {str(report['deep']).lower()}"
    ))
    lines.append("")

    current = None

    for check in report["checks"]:
        category = check["category"]

        if category != current:
            current = category
            lines.append(style.dim(f"[{category}]"))

        label = state_label(check["state"])
        colored = style.state(label)
        padding = " " * max(0, 6 - len(label))
        lines.append(f"  {colored}{padding} {check['summary']}")

        for item in check.get("evidence", ()):
            lines.append(style.dim(
                f"         {item['name']}: {item['value']}"
            ))

        if check.get("recommendation"):
            lines.append(f"         -> {check['recommendation']}")

    counts = report["counts"]
    lines.append("")
    lines.append(style.dim(
        "  ".join(
            f"{name}: {counts[name]}"
            for name in ("pass", "warning", "fail", "skipped",
                         "not_applicable")
        )
    ))
    lines.append(style.dim(
        "no network · no credentials · no telemetry · no SQL executed"
    ))

    return "\n".join(lines)


def render_info(report, enabled=False):
    """Render a human capability report."""

    style = Style(enabled)
    lines = []

    lines.append(style.bold(f"migrivex {report['version']}"))
    lines.append(style.dim(
        f"Python {report['python_version']} · "
        f"{len(report['engines'])} engines · "
        f"{len(report['commands'])} commands · "
        f"{len(report['mcp_tools'])} MCP tools"
    ))
    lines.append("")

    lines.append(style.dim("[engines]"))

    for engine in report["engines"]:
        availability = engine["availability"]
        label = state_label(
            "pass" if availability in ("imported", "functional")
            else "fail" if availability == "unavailable"
            else "n/a"
        )
        lines.append(
            f"  {style.state(label):6} {engine['name']}"
            f"  {style.dim('(' + availability + ')')}"
        )

    lines.append("")
    lines.append(style.dim("[commands]"))
    lines.append("  " + ", ".join(report["commands"]))

    lines.append("")
    lines.append(style.dim("[mcp tools]"))
    lines.append("  " + ", ".join(report["mcp_tools"]))

    if report.get("optional_dependencies"):
        lines.append("")
        lines.append(style.dim("[optional dependencies]"))

        for dep in report["optional_dependencies"]:
            mark = "yes" if dep["available"] else "no"
            lines.append(f"  {dep['name']}: {mark}  {dep['purpose']}")

    if report.get("contracts"):
        lines.append("")
        lines.append(style.dim("[contracts]"))

        for contract in report["contracts"]:
            lines.append(
                f"  {contract['name']}: {contract['version']}"
            )

    return "\n".join(lines)


def render_init(plan, enabled=False):
    """Render an init plan or applied result."""

    style = Style(enabled)
    lines = []

    project = plan["project"]
    lines.append(style.bold("migrivex init"))
    lines.append(style.dim(
        f"project: {project['root']}  kind: {project['kind']}"
    ))

    if project.get("evidence"):
        for item in project["evidence"]:
            lines.append(style.dim(f"  evidence: {item}"))

    lines.append("")

    if plan.get("reason"):
        lines.append(f"  {plan['reason']}")

    verb = "created" if plan.get("applied") else "would create"
    lines.append(f"  {verb}: {plan['config_path']}")
    lines.append("")

    for line in plan["config_contents"].splitlines():
        lines.append(style.dim(f"    {line}"))

    if not plan.get("applied"):
        lines.append("")
        lines.append(style.dim(
            "  Preview only. Re-run with --apply to write the file."
        ))

    return "\n".join(lines)


def render_cache(summary, enabled=False):
    """Render cache diagnostics."""

    style = Style(enabled)

    if not summary["available"]:
        return "\n".join([
            style.bold("migrivex cache"),
            style.dim("  no cache found"),
        ])

    lines = [
        style.bold("migrivex cache"),
        style.dim(f"  location: {summary['location']}"),
        f"  records: {summary['records']}",
        f"  size: {summary['total_bytes']} bytes",
        (
            "  schema versions: "
            + (
                ", ".join(str(v) for v in summary["schema_versions"])
                or "none"
            )
        ),
        f"  compatible: {summary['compatible']}",
        f"  integrity: {summary['integrity']}",
    ]

    for reason in summary.get("reasons", ()):
        lines.append(style.dim(f"  note: {reason}"))

    return "\n".join(lines)


def render_config(report, enabled=False):
    """Render the validated config state. Returns text (no trailing newline)."""

    style = Style(enabled)
    lines = [style.bold("migrivex config"), style.dim(
        f"  path: {report['path']}"
    )]

    if not report["found"]:
        lines.append("")
        lines.append(f"  {report['reason'] or 'no config found'}")
        lines.append(style.dim(
            "  Run `migrivex init --apply` to create one."
        ))
        return "\n".join(lines)

    lines.append(f"  valid: {str(report['valid']).lower()}")

    if report.get("reason"):
        lines.append(style.state("WARN") + f" {report['reason']}")

    if report["valid"]:
        kind = report.get("project_kind") or "unknown"
        version = report.get("schema_version")
        lines.append(style.dim(
            f"  schema: {version if version is not None else 'unspecified'}"
            f"  kind: {kind}"
        ))
        lines.append("")
        lines.append(style.dim("[migration directories]"))

        if not report["migration_directories"]:
            lines.append(style.dim("  (none recorded)"))
        else:
            for item in report["migration_directories"]:
                mark = "exists" if item["exists"] else "MISSING"
                label = "PASS" if item["exists"] else "WARN"
                lines.append(
                    f"  {style.state(label):6} {item['path']}"
                    f"  {style.dim(mark)}"
                )

    lines.append("")
    lines.append(style.dim(
        "no network · no credentials · no telemetry · no SQL executed"
    ))

    return "\n".join(lines)


__all__ = [
    "Style",
    "color_supported",
    "render_cache",
    "render_config",
    "render_doctor",
    "render_info",
    "render_init",
    "state_label",
]
