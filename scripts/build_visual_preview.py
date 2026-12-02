"""Assemble a standalone preview page from the generated SVG assets.

Reads the SVGs and inlines them so the page has no external references. The
preview is a review aid only; it is not shipped in the package or the README.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "_preview_v020.html"


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8").strip()


def block(title, note, rel_light, rel_dark):
    light = read(rel_light)
    dark = read(rel_dark) if rel_dark else light

    return f"""
  <figure class="item">
    <figcaption>
      <span class="cap-title">{title}</span>
      <span class="cap-note">{note}</span>
    </figcaption>
    <div class="theme light">{light}</div>
    <div class="theme dark">{dark}</div>
  </figure>
"""


HTML = """<title>Migrivex v0.2.0 Visuals</title>
<style>
  :root {
    --bg: #ffffff;
    --fg: #172019;
    --muted: #636c76;
    --line: #d0d7de;
    --panel: #f6f8fa;
    --accent: #15803d;
    --dark-bg: #0d1117;
  }

  * { box-sizing: border-box; }

  body {
    margin: 0;
    background: var(--bg);
    color: var(--fg);
    font-family: -apple-system, "Segoe UI", Arial, sans-serif;
    padding-left: max(16px, env(safe-area-inset-left, 0px));
    padding-right: max(16px, env(safe-area-inset-right, 0px));
    padding-block: 32px 64px;
  }

  header {
    max-width: 1100px;
    margin: 0 auto 28px;
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 8px 16px;
    border-bottom: 1px solid var(--line);
    padding-bottom: 16px;
  }

  header h1 {
    font-size: 22px;
    margin: 0;
    letter-spacing: -0.01em;
  }

  header p {
    margin: 0;
    color: var(--muted);
    font-size: 14px;
  }

  .legend {
    margin-left: auto;
    display: flex;
    gap: 14px;
    font-size: 12px;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.08em;
  }

  .legend span::before {
    content: "";
    display: inline-block;
    width: 10px;
    height: 10px;
    border-radius: 2px;
    margin-right: 6px;
    vertical-align: -1px;
    border: 1px solid var(--line);
  }

  .legend .l-light::before { background: #ffffff; }
  .legend .l-dark::before { background: #0d1117; }

  main {
    max-width: 1100px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: 32px;
  }

  .item { margin: 0; }

  figcaption {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 4px 12px;
    margin-bottom: 12px;
  }

  .cap-title {
    font-weight: 600;
    font-size: 15px;
  }

  .cap-note {
    font-size: 13px;
    color: var(--muted);
  }

  .themes {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 16px;
  }

  @media (max-width: 780px) {
    .themes { grid-template-columns: 1fr; }
  }

  .theme {
    border: 1px solid var(--line);
    border-radius: 10px;
    overflow: hidden;
    min-width: 0;
  }

  .theme.light { background: #ffffff; }
  .theme.dark { background: var(--dark-bg); }

  .theme svg { display: block; width: 100%; height: auto; }

  .hint {
    max-width: 1100px;
    margin: 0 auto 24px;
    padding: 12px 14px;
    border: 1px solid var(--line);
    border-radius: 8px;
    background: var(--panel);
    color: var(--muted);
    font-size: 13px;
  }
</style>

<header>
  <h1>Migrivex v0.2.0 — visual assets</h1>
  <p>Every component in light and dark, at GitHub README width.</p>
  <div class="legend">
    <span class="l-light">Light</span>
    <span class="l-dark">Dark</span>
  </div>
</header>

<div class="hint">
  Review aid only. These are the exact SVGs referenced by README.md and
  README.pt-BR.md. The terminal animation is a separate GIF and is not
  inlined here.
</div>

<main>
{ITEMS}
</main>
"""

ITEMS = (
    ("Hero", "SQL migrations → six engines → interfaces",
     "assets/brand/v2/hero-light.svg", "assets/brand/v2/hero-dark.svg"),
    ("Metrics", "the real 2,226 / 6 / 12 · 2,060 / 261 / 0 figures",
     "assets/brand/v2/metrics-light.svg", "assets/brand/v2/metrics-dark.svg"),
    ("Architecture", "six engines, three interfaces, one request path",
     "assets/architecture/system-light.svg", "assets/architecture/system-dark.svg"),
    ("Engine 01 — PostgreSQL AST V2", "structural tree with location evidence",
     "assets/engines/engine-01-ast-light.svg", "assets/engines/engine-01-ast-dark.svg"),
    ("Engine 02 — Dependency Graph V2", "nodes and typed edges",
     "assets/engines/engine-02-graph-light.svg", "assets/engines/engine-02-graph-dark.svg"),
    ("Engine 03 — Security Intelligence V2", "declared events and policies",
     "assets/engines/engine-03-security-light.svg", "assets/engines/engine-03-security-dark.svg"),
    ("Engine 04 — Migration Preflight V2", "candidate operation and impact",
     "assets/engines/engine-04-preflight-light.svg", "assets/engines/engine-04-preflight-dark.svg"),
    ("Engine 05 — Context Optimizer V3", "selection, compression, budget",
     "assets/engines/engine-05-context-light.svg", "assets/engines/engine-05-context-dark.svg"),
    ("Engine 06 — Error Intelligence V2", "condition, hypotheses, evidence",
     "assets/engines/engine-06-error-light.svg", "assets/engines/engine-06-error-dark.svg"),
)


def item_html(title, note, light_rel, dark_rel):
    light = read(light_rel)
    dark = read(dark_rel)

    return f"""
  <figure class="item">
    <figcaption>
      <span class="cap-title">{title}</span>
      <span class="cap-note">{note}</span>
    </figcaption>
    <div class="themes">
      <div class="theme light">{light}</div>
      <div class="theme dark">{dark}</div>
    </div>
  </figure>
"""


def main():
    body = "".join(
        item_html(*item) for item in ITEMS
    )
    page = HTML.replace("{ITEMS}", body)
    OUT.write_text(page, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
