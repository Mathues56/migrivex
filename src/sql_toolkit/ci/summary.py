"""GitHub Job Summary rendering (Phase 04).

Builds a professional Markdown summary of a CI result. Every value derived
from the analyzed repository (paths, rule ids, messages) is escaped so it
cannot inject Markdown/HTML structure. Size and row counts are bounded, and
no secrets, SQL bodies or private values are rendered — only filenames,
rule ids, severities and counts.
"""

from .model import CiOutcome, CiResult

#: Hard cap on the rendered summary, in characters.
MAX_SUMMARY_CHARS = 60000

#: Hard cap on findings listed individually.
MAX_LISTED_FINDINGS = 50


def escape_markdown(value):
    """Escape characters that would let untrusted text alter Markdown.

    Only the characters that change structure in inline context are escaped:
    pipes (table cells), backticks and angle brackets (code/HTML), and
    backslashes. Underscores and hashes are left alone because they appear
    harmless inside table cells and prose and escaping them obscures the
    text; a value used as a heading is not derived from the repository.
    """

    text = str(value)

    # Collapse newlines so one finding cannot break out of its table row.
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")

    for character in ("\\", "`", "|", "<", ">"):
        text = text.replace(character, "\\" + character)

    return text


_OUTCOME_LABEL = {
    CiOutcome.PASSED: "PASSED",
    CiOutcome.POLICY_VIOLATION: "POLICY VIOLATION",
    CiOutcome.PARTIAL: "PARTIAL",
    CiOutcome.SETUP_ERROR: "SETUP ERROR",
    CiOutcome.USAGE_ERROR: "USAGE ERROR",
}


def _clip(text):
    if len(text) <= MAX_SUMMARY_CHARS:
        return text

    return (
        text[: MAX_SUMMARY_CHARS - 80]
        + "\n\n_Report truncated to the size limit._\n"
    )


def build_summary(result, *, tool_version):
    """Return a Markdown string for ``result``."""

    if not isinstance(result, CiResult):
        raise TypeError("CiResult required")

    lines = []

    lines.append("## Migrivex migration review")
    lines.append("")
    lines.append(f"- **Migrivex:** `{escape_markdown(tool_version)}`")
    lines.append(
        f"- **Base:** `{escape_markdown(result.base)}`"
    )
    lines.append(
        f"- **Head:** `{escape_markdown(result.head)}`"
    )
    lines.append(
        f"- **Policy:** `{escape_markdown(str(result.policy))}`"
    )
    lines.append(
        f"- **Outcome:** **{_OUTCOME_LABEL[result.outcome]}**"
    )
    lines.append(
        "- **Analysis:** "
        + ("complete" if result.coverage_complete else "partial")
    )
    lines.append("")

    if result.reason:
        lines.append(f"> {escape_markdown(result.reason)}")
        lines.append("")

    lines.append("### Changed migrations")
    lines.append("")

    if not result.changed:
        lines.append("_No migration files changed between the revisions._")
    else:
        lines.append("| Kind | File | Head bytes | Base bytes |")
        lines.append("| --- | --- | ---: | ---: |")

        for change in result.changed[:MAX_LISTED_FINDINGS]:
            head_bytes = (
                "-" if change.content is None
                else str(len(change.content.encode("utf-8")))
            )
            base_bytes = (
                "-" if change.base_content is None
                else str(len(change.base_content.encode("utf-8")))
            )
            lines.append(
                f"| {escape_markdown(str(change.kind))} "
                f"| `{escape_markdown(change.path)}` "
                f"| {head_bytes} | {base_bytes} |"
            )

        if len(result.changed) > MAX_LISTED_FINDINGS:
            lines.append(
                f"\n_{len(result.changed) - MAX_LISTED_FINDINGS} more "
                "not listed._"
            )

    lines.append("")
    lines.append("### Findings by severity")
    lines.append("")

    counts = result.severity_counts or {}
    lines.append("| Severity | Count |")
    lines.append("| --- | ---: |")

    for severity in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"):
        lines.append(f"| {severity} | {counts.get(severity, 0)} |")

    lines.append(f"| **Total** | **{len(result.findings)}** |")
    lines.append("")

    if result.findings:
        lines.append("### Evidence")
        lines.append("")
        lines.append("| Severity | Rule | File | Line | Message |")
        lines.append("| --- | --- | --- | ---: | --- |")

        for finding in result.findings[:MAX_LISTED_FINDINGS]:
            location = finding.location
            path = (
                f"`{escape_markdown(location.path)}`"
                if location is not None else "-"
            )
            line = (
                str(location.line)
                if location is not None and location.has_line else "-"
            )
            lines.append(
                f"| {escape_markdown(str(finding.severity))} "
                f"| `{escape_markdown(finding.rule_id)}` "
                f"| {path} | {line} "
                f"| {escape_markdown(finding.message)} |"
            )

        if len(result.findings) > MAX_LISTED_FINDINGS:
            lines.append(
                f"\n_{len(result.findings) - MAX_LISTED_FINDINGS} more "
                "findings not listed._"
            )

        lines.append("")

    if result.limitations or result.reasons:
        lines.append("### Limitations")
        lines.append("")

        for item in dict.fromkeys(
            (*result.limitations, *result.reasons)
        ):
            lines.append(f"- {escape_markdown(item)}")

        lines.append("")

    lines.append(
        "> Static analysis of declared migration text only. It never "
        "executes SQL, never contacts a database, and a clean result is "
        "not a safety guarantee."
    )

    return _clip("\n".join(lines) + "\n")


__all__ = [
    "MAX_LISTED_FINDINGS",
    "MAX_SUMMARY_CHARS",
    "build_summary",
    "escape_markdown",
]
