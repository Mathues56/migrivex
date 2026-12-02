"""Generate the six engine-showcase SVGs for the v0.2.0 README.

Each card is a distinct diagram of that engine's actual capability, not a
generic card with a swapped title. Values shown are verified facts: engine
names match the release, and the example identifiers come from the synthetic
Demo Shop fixture (`examples/demo-shop/supabase/migrations/0001_initial.sql`).

Writes light and dark variants. Deterministic: no timestamps, sorted output.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "engines"

W, H = 900, 300

#: Palette per theme: ink, muted, line, panel, accent, accent_fill.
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


def header(title, subtitle, number):
    return f"""
  <text x="40" y="48" font-size="12" letter-spacing="2"
        fill="{{accent}}">ENGINE {number} / 06</text>
  <text x="40" y="86" font-size="26" font-weight="600"
        fill="{{ink}}">{esc(title)}</text>
  <text x="40" y="112" font-size="14" fill="{{muted}}">{esc(subtitle)}</text>
  <path d="M40 132H860" stroke="{{line}}"/>
"""


def card(title, subtitle, number, body):
    return f"""<svg xmlns="http://www.w3.org/2000/svg"
     width="{W}" height="{H}" viewBox="0 0 {W} {H}"
     role="img" aria-label="{esc(title)}: {esc(subtitle)}">
  <style>
    text {{ font-family: Arial, Helvetica, sans-serif; }}
    .mono {{ font-family: 'Cascadia Mono', Consolas, monospace; }}
    .lbl {{ font-size: 15px; fill: {{ink}}; }}
    .sm {{ font-size: 13px; fill: {{muted}}; }}
    .node {{ fill: {{panel}}; stroke: {{line}}; }}
    .act {{ fill: {{accent_fill}}; stroke: {{accent}}; }}
  </style>
  <rect width="{W}" height="{H}" fill="{{bg}}"/>
  <rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="12"
        fill="none" stroke="{{line}}"/>
{header(title, subtitle, number)}
{body}
  <text x="860" y="276" text-anchor="end" font-size="11"
        fill="{{muted}}">Static analysis · no SQL executed</text>
</svg>
"""


# -- Engine 01: AST tree ----------------------------------------------------

BODY_AST = """
  <g class="mono">
    <text x="80" y="168" class="lbl">CREATE TABLE</text>
    <path d="M116 176V196H180" stroke="{line}" fill="none"/>
    <path d="M116 176V236H180" stroke="{line}" fill="none"/>
    <path d="M116 176V276H180" stroke="{line}" fill="none"/>
    <rect x="60" y="150" width="112" height="26" rx="6" class="act"/>
    <text x="70" y="168" class="lbl">organizations</text>
    <rect x="180" y="184" width="120" height="24" rx="6" class="node"/>
    <text x="190" y="201" class="lbl">id · PK</text>
    <rect x="180" y="224" width="120" height="24" rx="6" class="node"/>
    <text x="190" y="241" class="lbl">name · NOT NULL</text>
    <rect x="180" y="264" width="120" height="24" rx="6" class="node"/>
    <text x="190" y="281" class="lbl">3 tables · 5 stmts</text>
  </g>
  <text x="360" y="170" class="lbl">Structural facts</text>
  <text x="360" y="192" class="sm">file · line · column · offset</text>
  <text x="360" y="210" class="sm">location_source: lexer_token</text>
  <text x="360" y="228" class="sm">coverage: full / limited</text>
"""

# -- Engine 02: graph nodes -------------------------------------------------

BODY_GRAPH = """
  <g>
    <rect x="70" y="170" width="120" height="30" rx="6" class="node"/>
    <text x="86" y="190" class="lbl">organizations</text>
    <rect x="330" y="150" width="120" height="30" rx="6" class="node"/>
    <text x="348" y="170" class="lbl">customers</text>
    <rect x="330" y="210" width="120" height="30" rx="6" class="node"/>
    <text x="356" y="230" class="lbl">orders</text>
    <rect x="600" y="190" width="130" height="30" rx="6" class="act"/>
    <text x="612" y="210" class="lbl">orders_customer_idx</text>

    <path d="M190 185H330" stroke="{accent}" fill="none"/>
    <path d="M450 165V210" stroke="{accent}" fill="none"/>
    <path d="M450 225H600" stroke="{accent}" fill="none"/>
    <path d="M190 185C260 185 260 225 330 225"
          stroke="{line}" fill="none" stroke-dasharray="3 4"/>
  </g>
  <text x="70" y="150" class="sm">14 nodes · 21 edges</text>
  <text x="600" y="160" class="sm">foreign_key · index_on · rls</text>
  <text x="600" y="246" class="sm">dependencies_verified: false</text>
"""

# -- Engine 03: security declarations --------------------------------------

BODY_SECURITY = """
  <g class="mono">
    <rect x="60" y="150" width="300" height="26" rx="5" class="node"/>
    <text x="72" y="168" class="lbl">ALTER TABLE public.orders</text>
    <rect x="60" y="190" width="300" height="26" rx="5" class="act"/>
    <text x="72" y="208" class="lbl">ENABLE ROW LEVEL SECURITY</text>
    <rect x="60" y="230" width="300" height="26" rx="5" class="node"/>
    <text x="72" y="248" class="lbl">CREATE POLICY ...</text>
  </g>
  <text x="420" y="168" class="lbl">Declared events</text>
  <text x="420" y="190" class="sm">table_created: 3</text>
  <text x="420" y="208" class="sm">rls_enabled: 1</text>
  <text x="420" y="226" class="sm">tenant column: organization_id</text>
  <text x="420" y="252" class="sm">status: review_required</text>
"""

# -- Engine 04: candidate operation and impact ------------------------------

BODY_PREFLIGHT = """
  <g class="mono">
    <rect x="60" y="152" width="270" height="90" rx="8" class="node"/>
    <text x="76" y="176" class="sm">candidate operation</text>
    <text x="76" y="200" class="lbl">0001_initial.sql</text>
    <text x="76" y="222" class="sm">declared history + candidate</text>
  </g>
  <path d="M330 197H420" stroke="{accent}" fill="none"/>
  <path d="M414 192L420 197L414 202" stroke="{accent}" fill="none"/>
  <g class="mono">
    <rect x="430" y="152" width="380" height="120" rx="8" class="act"/>
    <text x="446" y="176" class="lbl">preflight-v2</text>
    <text x="446" y="200" class="sm">findings: 0 · domains: 10</text>
    <text x="446" y="220" class="sm">ast · structural · operations</text>
    <text x="446" y="240" class="sm">compatibility · integrity · locks</text>
    <text x="446" y="260" class="sm">coverage_complete: false</text>
  </g>
"""

# -- Engine 05: selection, compression, budget ------------------------------

BODY_CONTEXT = """
  <g>
    <rect x="60" y="150" width="210" height="120" rx="8" class="node"/>
    <text x="76" y="174" class="sm">candidate facts</text>
    <text x="76" y="196" class="lbl">91 units ranked</text>
    <text x="76" y="216" class="sm">BM25 · PageRank · RRF</text>
    <text x="76" y="236" class="sm">dedup · compress</text>
    <text x="76" y="256" class="sm">budget 4096</text>
  </g>
  <path d="M270 197H350" stroke="{accent}" fill="none"/>
  <path d="M344 192L350 197L344 202" stroke="{accent}" fill="none"/>
  <g>
    <rect x="360" y="160" width="430" height="16" rx="4" fill="{line}"/>
    <rect x="360" y="160" width="150" height="16" rx="4" fill="{accent}"/>
    <text x="360" y="200" class="sm">selected within budget</text>
    <text x="360" y="220" class="sm">estimated_tokens: 352</text>
    <text x="360" y="238" class="sm">output_bytes: 5188</text>
    <text x="360" y="262" class="sm">tokenizer: unavailable</text>
  </g>
"""

# -- Engine 06: condition, hypotheses, evidence -----------------------------

BODY_ERROR = """
  <g class="mono">
    <rect x="60" y="150" width="230" height="26" rx="5" class="act"/>
    <text x="72" y="168" class="lbl">42P01 undefined_table</text>
    <text x="60" y="196" class="sm">reported condition</text>
    <path d="M175 176V208" stroke="{line}" fill="none"/>

    <rect x="60" y="212" width="230" height="22" rx="5" class="node"/>
    <text x="72" y="228" class="sm">NOT-DECLARED · inferred</text>
    <rect x="60" y="240" width="230" height="22" rx="5" class="node"/>
    <text x="72" y="256" class="sm">DROPPED · inferred</text>
    <rect x="60" y="268" width="230" height="22" rx="5" class="node"/>
    <text x="72" y="284" class="sm">ORDER · inferred</text>
  </g>
  <text x="340" y="168" class="lbl">Hypotheses</text>
  <text x="340" y="190" class="sm">no percentage confidence</text>
  <text x="340" y="210" class="sm">state: inferred / supported / contradicted</text>
  <text x="340" y="240" class="lbl">Evidence</text>
  <text x="340" y="262" class="sm">3 items · every reference resolves</text>
  <text x="340" y="284" class="sm">root_cause_verified: false</text>
"""


CARDS = {
    "engine-01-ast": (
        "PostgreSQL AST V2",
        "Structural facts with file, line and offset evidence",
        1,
        BODY_AST,
    ),
    "engine-02-graph": (
        "Dependency Graph V2",
        "Typed edges, generations and impact across objects",
        2,
        BODY_GRAPH,
    ),
    "engine-03-security": (
        "Security Intelligence V2",
        "Declared roles, RLS policies and privilege events",
        3,
        BODY_SECURITY,
    ),
    "engine-04-preflight": (
        "Migration Preflight V2",
        "One candidate operation and its declared impact",
        4,
        BODY_PREFLIGHT,
    ),
    "engine-05-context": (
        "Context Optimizer V3",
        "Selection, compression and a verified token budget",
        5,
        BODY_CONTEXT,
    ),
    "engine-06-error": (
        "Error Intelligence V2",
        "Reported condition, bounded hypotheses, validated evidence",
        6,
        BODY_ERROR,
    ),
}


def render(name, theme):
    """Substitute only the known palette tokens.

    ``str.format`` cannot be used because the card contains CSS rule braces;
    a targeted replace avoids that collision and cannot mangle the stylesheet.
    """

    title, subtitle, number, body = CARDS[name]
    text = card(title, subtitle, number, body)

    for token, value in THEMES[theme].items():
        text = text.replace("{" + token + "}", value)

    return text


def main():
    OUT.mkdir(parents=True, exist_ok=True)

    written = []

    for name in sorted(CARDS):
        for theme in ("light", "dark"):
            path = OUT / f"{name}-{theme}.svg"
            path.write_text(render(name, theme), encoding="utf-8")
            written.append(path)

    return written


if __name__ == "__main__":
    for item in main():
        print(item.relative_to(ROOT))
