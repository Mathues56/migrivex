"""Generate the v0.2.0 architecture diagram (light and dark).

The diagram shows SQL migrations feeding six static engines, and the engines
feeding three interfaces: Python API, CLI and MCP. It deliberately does not
imply that every engine runs for every query: a note states that each
interface selects the engines it needs.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "architecture"

W, H = 1200, 760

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

ENGINES = (
    ("01", "PostgreSQL AST V2", "objects · statements · locations"),
    ("02", "Dependency Graph V2", "identities · edges · impact"),
    ("03", "Security Intelligence V2", "roles · policies · privileges"),
    ("04", "Migration Preflight V2", "candidate · impact · risk"),
    ("05", "Context Optimizer V3", "retrieval · budget · cache"),
    ("06", "Error Intelligence V2", "condition · hypotheses · evidence"),
)

TEMPLATE = """<svg xmlns="http://www.w3.org/2000/svg"
     width="{W}" height="{H}" viewBox="0 0 {W} {H}"
     role="img" aria-label="Migrivex architecture. SQL migrations feed six
     static engines, which feed a Python API, a CLI and an MCP server, each
     publishing versioned JSON contracts.">
  <style>
    text {{ font-family: Arial, Helvetica, sans-serif; fill: {ink}; }}
    .title {{ font-size: 26px; font-weight: 600; }}
    .capt {{ font-size: 13px; fill: {muted}; }}
    .sect {{ font-size: 12px; letter-spacing: 2px; fill: {accent}; }}
    .lbl {{ font-size: 15px; }}
    .sub {{ font-size: 12px; fill: {muted}; }}
    .mono {{ font-family: 'Cascadia Mono', Consolas, monospace; font-size: 12px; }}
    .node {{ fill: {panel}; stroke: {line}; }}
    .act {{ fill: {accent_fill}; stroke: {accent}; }}
    .flow {{ fill: none; stroke: {accent}; stroke-width: 1.6; }}
    .soft {{ fill: none; stroke: {line}; stroke-width: 1.4; }}
  </style>

  <rect width="{W}" height="{H}" rx="16" fill="{bg}"/>
  <rect x="1" y="1" width="{W2}" height="{H2}" rx="16"
        fill="none" stroke="{line}"/>

  <text x="40" y="52" class="title">Migrivex Architecture</text>
  <text x="40" y="78" class="capt">
    Six static engines · local PostgreSQL intelligence
  </text>
  <text x="1160" y="52" text-anchor="end" class="capt">
    MIGRIVEX / V0.2.0
  </text>
  <path d="M40 100H1160" stroke="{line}"/>

  <!-- inputs -->
  <rect x="40" y="128" width="300" height="70" rx="8" class="node"/>
  <text x="60" y="158" class="lbl">SQL Migrations</text>
  <text x="60" y="180" class="sub">historical source files</text>

  <rect x="860" y="128" width="300" height="70" rx="8" class="node"/>
  <text x="880" y="158" class="lbl">Reported error</text>
  <text x="880" y="180" class="sub">text or structured input</text>

  <!-- engines band -->
  <rect x="40" y="232" width="1120" height="300" rx="12"
        fill="none" stroke="{line}"/>
  <text x="60" y="260" class="sect">SIX STATIC ENGINES</text>
{ENGINE_BLOCKS}
  <text x="60" y="522" class="sub">
    Each request selects only the engines it needs; no request runs all six
    at once.
  </text>
  <path d="M190 198V232" class="flow"/>
  <path d="M1010 198V232" class="flow"/>

  <!-- interfaces band -->
  <rect x="40" y="566" width="1120" height="120" rx="12"
        fill="none" stroke="{line}"/>
  <text x="60" y="594" class="sect">INTERFACES</text>

  <rect x="60" y="606" width="330" height="60" rx="8" class="act"/>
  <text x="78" y="632" class="lbl">Python API</text>
  <text x="78" y="652" class="sub">ErrorIntelligenceV2 · engine classes</text>

  <rect x="415" y="606" width="330" height="60" rx="8" class="act"/>
  <text x="433" y="632" class="lbl">CLI · 13 commands</text>
  <text x="433" y="652" class="sub">migrivex diagnose-v2 · preflight-v2</text>

  <rect x="770" y="606" width="340" height="60" rx="8" class="act"/>
  <text x="788" y="632" class="lbl">MCP · 12 tools</text>
  <text x="788" y="652" class="sub">stdio transport · offline</text>

  <path d="M600 532V566" class="flow"/>

  <!-- footer -->
  <path d="M40 700H1160" stroke="{line}"/>
  <circle cx="48" cy="726" r="4" fill="{accent}"/>
  <text x="62" y="731" class="capt">
    Versioned JSON contracts · evidence preservation · no SQL executed
  </text>
  <text x="1160" y="731" text-anchor="end" class="capt">
    Static analysis · no live database
  </text>
</svg>
"""


def engine_block(index, number, name, detail):
    """One engine row: a two-column grid of wide cells.

    Cells are 540px wide so even the longest engine name ("Migration Preflight
    V2") fits without touching the cell edge.
    """

    row, col = divmod(index, 2)
    x = 60 + col * 550
    y = 272 + row * 64

    return f"""
  <rect x="{x}" y="{y}" width="530" height="54" rx="8" class="node"/>
  <rect x="{x}" y="{y}" width="4" height="54" rx="2" fill="{{accent}}"/>
  <text x="{x + 20}" y="{y + 23}" class="mono" fill="{{muted}}">{number}</text>
  <text x="{x + 46}" y="{y + 23}" class="lbl">{name}</text>
  <text x="{x + 46}" y="{y + 42}" class="sub">{detail}</text>
"""


def render(theme):
    values = THEMES[theme]

    blocks = "".join(
        engine_block(index, *engine)
        for index, engine in enumerate(ENGINES)
    )

    text = TEMPLATE.replace("{ENGINE_BLOCKS}", blocks)
    text = text.replace("{W2}", str(W - 2))
    text = text.replace("{H2}", str(H - 2))
    text = text.replace("{W}", str(W))
    text = text.replace("{H}", str(H))

    for token, value in values.items():
        text = text.replace("{" + token + "}", value)

    return text


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    written = []

    for theme in ("light", "dark"):
        path = OUT / f"system-{theme}.svg"
        path.write_text(render(theme), encoding="utf-8")
        written.append(path)

    return written


if __name__ == "__main__":
    for item in main():
        print(item.relative_to(ROOT))
