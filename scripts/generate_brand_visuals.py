"""Generate the v0.2.0 hero and metrics SVGs.

Both are hand-controlled diagrams: the numbers come from the published 0.2.0
release and are listed once in ``METRICS`` so light and dark variants cannot
drift apart.

Outputs:
    assets/brand/v2/hero-{light,dark}.svg
    assets/brand/v2/metrics-{light,dark}.svg
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "brand" / "v2"

#: Verified in the 0.2.0 release environment. Do not change without rerunning
#: the full quality gate.
METRICS = {
    "verified_checks": "2,226",
    "unit_tests": "2,060",
    "engines": "6",
    "mcp_tools": "12",
    "sqlstate": "261",
    "bandit": "0",
    "version": "0.2.0",
}

THEMES = {
    "light": {
        "ink": "#172019",
        "muted": "#636C76",
        "line": "#D0D7DE",
        "panel": "#F6F8FA",
        "accent": "#15803D",
        "accent_fill": "#EAF7EF",
        "bg": "#FFFFFF",
    },
    "dark": {
        "ink": "#F5F5F5",
        "muted": "#9198A1",
        "line": "#30363D",
        "panel": "#161B22",
        "accent": "#39DA91",
        "accent_fill": "#13291E",
        "bg": "#0D1117",
    },
}


def esc(text):
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


HERO = """<svg xmlns="http://www.w3.org/2000/svg"
     width="1000" height="300" viewBox="0 0 1000 300"
     role="img" aria-label="Migrivex architecture: SQL migrations flow into
     Migrivex and out to AI coding agents, backed by six intelligence
     engines, a Python API, a CLI, an MCP server and JSON contracts.">
  <style>
    text {{ font-family: Arial, Helvetica, sans-serif; }}
    .label {{ font-size: 17px; font-weight: 500; fill: {ink}; }}
    .sub {{ font-size: 12px; fill: {muted}; }}
    .node {{ fill: {panel}; stroke: {line}; }}
    .act {{ fill: {accent_fill}; stroke: {accent}; }}
    .metric {{ font-size: 26px; font-weight: 600; fill: {accent}; }}
  </style>
  <rect width="1000" height="300" fill="{bg}"/>
  <rect x="1" y="1" width="998" height="298" rx="12"
        fill="none" stroke="{line}"/>

  <g>
    <rect x="40" y="34" width="210" height="70" rx="8" class="node"/>
    <rect x="395" y="34" width="210" height="70" rx="8" class="act"/>
    <rect x="750" y="34" width="210" height="70" rx="8" class="node"/>

    <text x="145" y="66" text-anchor="middle" class="label">SQL Migrations</text>
    <text x="145" y="86" text-anchor="middle" class="sub">local source files</text>

    <text x="500" y="66" text-anchor="middle" class="label">Migrivex</text>
    <text x="500" y="86" text-anchor="middle" class="sub">six static engines</text>

    <text x="855" y="66" text-anchor="middle" class="label">AI Coding Agents</text>
    <text x="855" y="86" text-anchor="middle" class="sub">structured context</text>
  </g>

  <g stroke="{accent}" stroke-width="1.5" fill="none">
    <path d="M250 69H395"/>
    <path d="M605 69H750"/>
    <path d="M387 64L395 69L387 74"/>
    <path d="M742 64L750 69L742 74"/>
  </g>

  <g stroke="{line}" fill="none">
    <path d="M40 126H960"/>
  </g>

  <g>
    <rect x="40" y="150" width="280" height="52" rx="7" class="node"/>
    <rect x="360" y="150" width="280" height="52" rx="7" class="node"/>
    <rect x="680" y="150" width="280" height="52" rx="7" class="node"/>
    <text x="60" y="172" class="label">Python API</text>
    <text x="60" y="190" class="sub">ErrorIntelligenceV2 · engines</text>
    <text x="380" y="172" class="label">CLI · 13 commands</text>
    <text x="380" y="190" class="sub">migrivex diagnose-v2 · preflight-v2</text>
    <text x="700" y="172" class="label">MCP · 12 tools</text>
    <text x="700" y="190" class="sub">stdio transport · offline</text>
  </g>

  <g>
    <rect x="40" y="216" width="280" height="52" rx="7" class="node"/>
    <rect x="360" y="216" width="280" height="52" rx="7" class="node"/>
    <rect x="680" y="216" width="280" height="52" rx="7" class="node"/>
    <text x="60" y="238" class="label">JSON contracts</text>
    <text x="60" y="256" class="sub">versioned · validated after serialization</text>
    <text x="380" y="238" class="label">Evidence preservation</text>
    <text x="380" y="256" class="sub">every reference resolves</text>
    <text x="700" y="238" class="label">Incremental cache</text>
    <text x="700" y="256" class="sub">schema versioned · invalidated explicitly</text>
  </g>
</svg>
"""

METRICS_SVG = """<svg xmlns="http://www.w3.org/2000/svg"
     width="1000" height="260" viewBox="0 0 1000 260"
     role="img" aria-label="Migrivex v0.2.0 verified metrics: 2,226 total
     automated checks, 6 intelligence engines, 12 MCP tools, 2,060 unit
     tests, 261 SQLSTATE conditions and 0 medium or high Bandit findings.">
  <style>
    text {{ font-family: Arial, Helvetica, sans-serif; }}
    .value {{ font-size: 40px; font-weight: 600; fill: {ink}; }}
    .value-a {{ font-size: 40px; font-weight: 600; fill: {accent}; }}
    .cap {{ font-size: 13px; fill: {muted}; }}
  </style>
  <rect width="1000" height="260" fill="{bg}"/>
  <rect x="1" y="1" width="998" height="258" rx="12"
        fill="none" stroke="{line}"/>

  <text x="40" y="42" font-size="12" letter-spacing="2"
        fill="{accent}">VERIFIED IN v0.2.0</text>

  <g text-anchor="middle">
    <text x="180" y="104" class="value-a">2,226</text>
    <text x="180" y="130" class="cap">Verified checks</text>

    <text x="500" y="104" class="value">6</text>
    <text x="500" y="130" class="cap">Intelligence engines</text>

    <text x="820" y="104" class="value">12</text>
    <text x="820" y="130" class="cap">MCP tools</text>
  </g>

  <path d="M340 70V140M660 70V140" stroke="{line}"/>
  <path d="M40 156H960" stroke="{line}"/>

  <g text-anchor="middle">
    <text x="180" y="204" class="value">2,060</text>
    <text x="180" y="230" class="cap">Unit tests</text>

    <text x="500" y="204" class="value">261</text>
    <text x="500" y="230" class="cap">SQLSTATE conditions</text>

    <text x="820" y="204" class="value">0</text>
    <text x="820" y="230" class="cap">Medium / High Bandit findings</text>
  </g>

  <path d="M340 170V240M660 170V240" stroke="{line}"/>
</svg>
"""


def render(template, theme):
    text = template

    for token, value in THEMES[theme].items():
        text = text.replace("{" + token + "}", value)

    return text


def main():
    OUT.mkdir(parents=True, exist_ok=True)

    written = []

    for theme in ("light", "dark"):
        for name, template in (
            ("hero", HERO),
            ("metrics", METRICS_SVG),
        ):
            path = OUT / f"{name}-{theme}.svg"
            path.write_text(render(template, theme), encoding="utf-8")
            written.append(path)

    return written


if __name__ == "__main__":
    for item in main():
        print(item.relative_to(ROOT))
