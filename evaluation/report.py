"""Report generation: JSON, Markdown and CSV.

Reports never blend real and synthetic populations. The JSON document is the
canonical machine record; the Markdown is for humans; the CSV is for tabular
tooling. The only naturally variable fields (timings, memory) live under
``performance`` so a canonical comparison can ignore them.
"""

import csv
import io
import json

from . import __version__


def _json(document):
    return json.dumps(
        document, indent=2, sort_keys=True, ensure_ascii=True,
        allow_nan=False,
    )


def to_json(document):
    return _json(document) + "\n"


def _fmt(value):
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def to_markdown(document):
    """Render a human-readable Markdown summary."""

    environment = document.get("environment", {})
    lines = []

    lines.append("# Migrivex evaluation report")
    lines.append("")
    lines.append(f"- Migrivex: `{environment.get('migrivex_version')}`")
    lines.append(f"- Parser: `{environment.get('parser')}`")
    lines.append(f"- Python: `{environment.get('python')}`")
    lines.append(f"- Platform: `{environment.get('platform')}`")
    lines.append(f"- Evaluation framework: `{__version__}`")
    lines.append("")

    lines.append("## Real datasets")
    lines.append("")

    real = document.get("real_datasets", [])

    if not real:
        lines.append("_No real datasets were evaluated._")
    else:
        lines.append("| Dataset | Tier | Verified | Files | Bytes |")
        lines.append("| --- | --- | --- | ---: | ---: |")
        for ds in real:
            lines.append(
                f"| {ds['dataset']} | {ds['tier']} "
                f"| {'yes' if ds['verified'] else 'NO'} "
                f"| {ds['files']} | {ds['bytes']} |"
            )

    lines.append("")
    lines.append("## Coverage and correctness")
    lines.append("")

    for ds in real:
        lines.append(f"### {ds['dataset']}")
        lines.append("")

        for engine_name, data in sorted(ds.get("engines", {}).items()):
            observation = data["observation"]
            facts = observation.get("facts", {})

            status = "ok" if observation["ok"] else "FAILED"
            lines.append(f"- **{engine_name}**: {status}")

            if not observation["ok"]:
                lines.append(
                    f"  - error: `{observation.get('error')}`"
                )
                continue

            if engine_name == "ast":
                lines.append(
                    f"  - objects: {facts.get('object_count')}, "
                    f"files: {facts.get('files')}, "
                    f"limited constructs: "
                    f"{', '.join(facts.get('coverage_limited') or []) or 'none'}"
                )
            elif engine_name == "graph":
                lines.append(
                    f"  - nodes: {facts.get('node_count')}, "
                    f"edges: {facts.get('edge_count')}, "
                    f"isolated: {facts.get('isolated')}"
                )
            elif engine_name == "security":
                lines.append(
                    f"  - status: {facts.get('status')}, "
                    f"findings: {facts.get('finding_count')}"
                )
            elif engine_name == "preflight":
                lines.append(
                    f"  - status: {facts.get('status')}, "
                    f"coverage_complete: {facts.get('coverage_complete')}, "
                    f"findings: {len(facts.get('findings') or [])}"
                )

        lines.append("")

    synthetic = document.get("synthetic_scenarios", [])

    lines.append("## Synthetic scenarios")
    lines.append("")

    if not synthetic:
        lines.append("_No synthetic scenarios were run._")
    else:
        lines.append("| Scenario | Tags | AST objects | Graph edges |")
        lines.append("| --- | --- | ---: | ---: |")
        for scenario in synthetic:
            ast = scenario.get("engines", {}).get("ast", {})
            graph = scenario.get("engines", {}).get("graph", {})
            lines.append(
                f"| {scenario['scenario']} "
                f"| {', '.join(scenario.get('tags') or [])} "
                f"| {ast.get('facts', {}).get('object_count', '?')} "
                f"| {graph.get('facts', {}).get('edge_count', '?')} |"
            )

    lines.append("")
    lines.append("## Performance (median, real datasets)")
    lines.append("")
    lines.append("| Dataset | Engine | Median ms | P95 ms | Peak traced B |")
    lines.append("| --- | --- | ---: | ---: | ---: |")

    for ds in real:
        for engine_name, data in sorted(ds.get("engines", {}).items()):
            perf = data.get("performance", {})
            lines.append(
                f"| {ds['dataset']} | {engine_name} "
                f"| {perf.get('median_ms', 'n/a')} "
                f"| {perf.get('p95_ms', 'n/a')} "
                f"| {perf.get('peak_traced_bytes', 'n/a')} |"
            )

    lines.append("")
    lines.append(
        "> Static analysis of declared text only. No SQL executed, no "
        "database contacted. Real and synthetic results are separate "
        "populations and are never aggregated into one score."
    )
    lines.append("")

    return "\n".join(lines)


def to_csv(document):
    """Render a flat CSV of per-dataset per-engine facts."""

    buffer = io.StringIO()
    writer = csv.writer(buffer)

    writer.writerow([
        "dataset", "tier", "verified", "engine", "ok",
        "median_ms", "p95_ms", "peak_traced_bytes",
    ])

    for ds in document.get("real_datasets", []):
        for engine_name, data in sorted(ds.get("engines", {}).items()):
            observation = data["observation"]
            perf = data.get("performance", {})
            writer.writerow([
                ds["dataset"], ds["tier"], ds["verified"], engine_name,
                observation["ok"], perf.get("median_ms"),
                perf.get("p95_ms"), perf.get("peak_traced_bytes"),
            ])

    return buffer.getvalue()


__all__ = ["to_csv", "to_json", "to_markdown"]
