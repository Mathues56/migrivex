"""Human-readable rendering of a Preflight V2 report.

The JSON contract stays the source of truth. This module only turns an
already validated report into plain ASCII text for a terminal: findings
are grouped per statement, analysis limits are separated from real risks
and each risky statement gets a "safer pattern" hint.
"""

import re
import textwrap

from .safe_patterns import advise

SEVERITY_ORDER = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO")

#: Findings that describe what the analysis could not establish, not a
#: risk in the migration itself.
LIMITATION_RULES = frozenset({
    "PREFLIGHT-DEPENDENCY-002",
    "PREFLIGHT-OPERATIONAL-002",
    "PREFLIGHT-SECURITY-003",
    "PREFLIGHT-SECURITY-004",
    "PREFLIGHT-STRUCTURAL-003",
    "PREFLIGHT-STRUCTURAL-004",
})

_REASONS = {
    "ingestion_incomplete": (
        "some earlier migrations use statements the engine only models "
        "partially, so what already exists cannot be fully established"
    ),
    "parse_error": "a migration could not be parsed",
    "duplicate_migration_filename": "duplicate migration file names",
}

_MARK = {
    "CRITICAL": "[CRITICAL]",
    "HIGH": "[HIGH]    ",
    "MEDIUM": "[MEDIUM]  ",
    "LOW": "[LOW]     ",
    "INFO": "[INFO]    ",
}

MAX_BULLETS = 4
MAX_SQL = 110


def _rank(severity):
    try:
        return SEVERITY_ORDER.index(severity)
    except ValueError:
        return len(SEVERITY_ORDER)


def _is_limitation(finding):
    return (
        finding.get("rule_id") in LIMITATION_RULES
        or finding.get("dimension") == "COVERAGE"
        or finding.get("confidence") == "UNKNOWN"
    )


def statement_at(source, offset):
    """Return the SQL statement that starts at ``offset`` in ``source``."""

    if not isinstance(offset, int) or not 0 <= offset <= len(source):
        return ""

    i = offset
    n = len(source)
    quote = None
    quote_tag = ""

    while i < n:
        ch = source[i]
        two = source[i:i + 2]

        if quote:
            if quote == "$":
                if source.startswith(quote_tag, i):
                    i += len(quote_tag)
                    quote = None
                    continue
            elif ch == quote:
                quote = None
        elif two == "--":
            newline = source.find("\n", i)
            i = n if newline < 0 else newline
            continue
        elif two == "/*":
            end = source.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "$":
            tag = re.match(r"\$[A-Za-z_]*\$", source[i:])
            if tag:
                quote = "$"
                quote_tag = tag.group(0)
                i += len(quote_tag)
                continue
        elif ch == ";":
            return source[offset:i + 1].strip()

        i += 1

    return source[offset:].strip()


def _clip(text, width):
    flat = re.sub(r"\s+", " ", text).strip()

    return flat if len(flat) <= width else flat[: width - 3] + "..."


def _plural(count, word):
    return f"{count} {word}" + ("" if count == 1 else "s")


def _blocked(report):
    reason = report.get("reason", "unknown")
    detail = report.get("detail")
    line = f"Migrivex could not analyze this project: {reason}"

    if detail:
        line += f" ({detail})"

    return line + "\nNo SQL was executed and no database was contacted."


def render(report, candidate_source="", candidate_name=None):
    """Return a readable ASCII report for a Preflight V2 ``report``."""

    if report.get("status") == "blocked":
        return _blocked(report)

    findings = list(report.get("findings", ()))
    name = candidate_name or "candidate migration"
    real = [f for f in findings if not _is_limitation(f)]
    limits = [f for f in findings if _is_limitation(f)]

    lines = [f"Migrivex preflight - {name}", ""]

    highest = min((_rank(f["severity"]) for f in real), default=None)
    verdict = (
        "no concrete risk found"
        if highest is None else SEVERITY_ORDER[highest] + " risk"
        if highest < len(SEVERITY_ORDER) else "findings reported"
    )
    counts = [
        f"{sum(1 for f in real if f['severity'] == level)} {level.lower()}"
        for level in SEVERITY_ORDER
        if any(f["severity"] == level for f in real)
    ]
    coverage = (
        "complete" if report.get("coverage_complete") else "PARTIAL"
    )

    lines.append(f"Result:   {verdict}")
    lines.append(
        f"Findings: {len(real)} risk(s), {len(limits)} analysis note(s)"
        + (f"  [{', '.join(counts)}]" if counts else "")
    )
    lines.append(f"Coverage: {coverage}")
    lines.append("")

    # -- risks, grouped by statement ------------------------------------
    groups = {}
    offsets = {}

    for finding in real:
        evidence = (finding.get("evidence") or [{}])[0]
        line_no = evidence.get("line")
        groups.setdefault(line_no, []).append(finding)

        for item in finding.get("evidence") or ():
            if (
                item.get("line") == line_no
                and isinstance(item.get("offset"), int)
            ):
                offsets.setdefault(line_no, item["offset"])

    ordered = sorted(
        groups.items(),
        key=lambda item: (
            min(_rank(f["severity"]) for f in item[1]),
            item[0] or 0,
        ),
    )

    if ordered:
        lines.append("Risks")
        lines.append("-----")

    for line_no, group in ordered:
        top = min(group, key=lambda f: _rank(f["severity"]))["severity"]
        sql = statement_at(candidate_source, offsets.get(line_no))
        place = f"line {line_no}" if line_no else "unknown line"

        lines.append(f"{_MARK.get(top, '[?]')} {place}")

        if sql:
            lines.append(f"    {_clip(sql, MAX_SQL)}")

        seen = set()
        bullets = []

        for finding in sorted(group, key=lambda f: _rank(f["severity"])):
            text = _clip(finding.get("message", ""), 140)

            if text in seen:
                continue

            seen.add(text)
            bullets.append((finding["severity"], text))

        for severity, text in bullets[:MAX_BULLETS]:
            lines.append(f"    - {severity.lower()}: {text}")

        if len(bullets) > MAX_BULLETS:
            lines.append(
                f"    - (+{len(bullets) - MAX_BULLETS} more "
                "in --format json)"
            )

        for advice in advise(sql):
            lines.append(f"    > Safer: {advice.title}")
            lines.extend(
                textwrap.wrap(
                    advice.detail, 84,
                    initial_indent="      ", subsequent_indent="      ",
                )
            )

            for example_line in advice.example.splitlines():
                lines.append(f"        {example_line}")

        lines.append("")

    # -- analysis limits --------------------------------------------------
    if limits or not report.get("coverage_complete"):
        lines.append("Analysis notes (not risks in your SQL)")
        lines.append("--------------------------------------")

        by_rule = {}

        for finding in limits:
            by_rule.setdefault(finding["rule_id"], []).append(finding)

        for rule, items in sorted(by_rule.items()):
            lines.append(
                f"  * {_clip(items[0].get('message', rule), 120)}"
                + (f"  (x{len(items)})" if len(items) > 1 else "")
            )

        reasons = sorted({
            reason
            for finding in limits
            for reason in finding.get("unknowns", ())
            if isinstance(reason, str) and reason in _REASONS
        })

        for reason in reasons:
            lines.append(f"  * {_REASONS[reason]}")

        lines.append(
            "  Tip: pass --postgres-version (for example 150000) so "
            "version-dependent rules can be answered precisely."
        )
        lines.append("")

    lines.append(
        "Static analysis only: no SQL was executed and no database was "
        "contacted. Use --format json for the full machine contract."
    )

    return "\n".join(lines)
