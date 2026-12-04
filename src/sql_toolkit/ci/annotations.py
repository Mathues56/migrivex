"""GitHub Actions annotations (Phase 04).

Emits ``::warning file=...`` style workflow commands for findings that have a
real location. Two rules govern everything here:

- **Escape before emit.** A finding message or path derived from the analyzed
  repository is untrusted; ``%``, CR and LF are escaped per the GitHub
  workflow-command spec, and ``:``/``,`` are escaped inside properties. A
  message can therefore never inject a new workflow command.
- **Never invent a location.** A finding with no line is not annotated as if
  it had one; it is either skipped or emitted without file properties, and
  the caller decides.

Quantities and sizes are bounded so a pathological repository cannot flood the
log.
"""

from .model import Severity

#: Minimum severity that produces an annotation by default.
DEFAULT_MIN_SEVERITY = Severity.MEDIUM

#: Hard cap on annotations emitted in one run.
MAX_ANNOTATIONS = 100

#: Hard cap on a single annotation message length.
MAX_MESSAGE_LENGTH = 1000


def escape_data(value):
    """Escape a workflow-command *message* body."""

    return (
        str(value)
        .replace("%", "%25")
        .replace("\r", "%0D")
        .replace("\n", "%0A")
    )


def escape_property(value):
    """Escape a workflow-command *property* value (``key=value``)."""

    return (
        escape_data(value)
        .replace(":", "%3A")
        .replace(",", "%2C")
    )


def _level(severity):
    if severity in (Severity.CRITICAL, Severity.HIGH):
        return "error"
    if severity == Severity.MEDIUM:
        return "warning"
    return "notice"


def _clip(text):
    if len(text) <= MAX_MESSAGE_LENGTH:
        return text

    return text[: MAX_MESSAGE_LENGTH - 3] + "..."


def build_annotations(findings, min_severity=DEFAULT_MIN_SEVERITY):
    """Return a list of workflow-command lines for ``findings``.

    Only findings at or above ``min_severity`` are annotated, and only the
    first :data:`MAX_ANNOTATIONS` after deterministic ordering. Findings with
    no location are emitted without ``file``/``line`` properties — never with
    a fabricated one.
    """

    threshold = min_severity.rank

    selected = sorted(
        (item for item in findings if item.severity.rank <= threshold),
        key=lambda item: (
            item.severity.rank,
            item.rule_id,
            item.location.path if item.location else "",
            item.location.line if item.location else 0,
        ),
    )

    lines = []

    for finding in selected[:MAX_ANNOTATIONS]:
        level = _level(finding.severity)
        message = _clip(
            f"{finding.rule_id}: {finding.message}"
        )

        properties = []

        if finding.location is not None:
            properties.append(
                "file=" + escape_property(finding.location.path)
            )

            if finding.location.has_line:
                properties.append(f"line={finding.location.line}")

                if finding.location.column:
                    properties.append(
                        f"col={finding.location.column}"
                    )

        properties.append("title=" + escape_property(
            f"Migrivex {finding.severity}"
        ))

        header = ",".join(properties)

        lines.append(f"::{level} {header}::{escape_data(message)}")

    return lines


__all__ = [
    "DEFAULT_MIN_SEVERITY",
    "MAX_ANNOTATIONS",
    "MAX_MESSAGE_LENGTH",
    "build_annotations",
    "escape_data",
    "escape_property",
]
