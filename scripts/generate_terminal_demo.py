"""Generate the v0.2.0 terminal demonstration GIF.

Six scenes, one per engine. Each scene shows the real CLI command and the
real captured output from `migrivex` 0.2.0 over the synthetic Demo Shop
fixture. Nothing here executes SQL or contacts a database; the output lines
are the verbatim summaries produced by the commands in this repository.

Requires Pillow (development only — not a project dependency):

    python scripts/generate_terminal_demo.py

The animation is deterministic: the same source produces the same bytes.
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "demos" / "terminal.gif"

W, H = 1000, 440
PAD = 28
LINE = 24

#: Terminal palette (dark), matching the rest of the visual identity.
BG = "#0D1117"
PANEL = "#161B22"
BORDER = "#30363D"
INK = "#E6EDF3"
MUTED = "#8B949E"
GREEN = "#39DA91"
AMBER = "#D29922"
RED = "#F85149"
BLUE = "#58A6FF"

SCENES = (
    {
        "engine": "ENGINE 01 / 06",
        "name": "PostgreSQL AST Intelligence",
        "command": "migrivex ast --project examples/demo-shop",
        "lines": (
            ("status", "ok"),
            ("version", "0.2.0 · historical_migrations"),
            ("files_discovered", "1 · clean 1"),
            ("statements", "5"),
            ("object_types", "table 3 · index 1 · alter_table 1"),
        ),
    },
    {
        "engine": "ENGINE 02 / 06",
        "name": "Dependency Graph Analysis",
        "command": "migrivex graph structure --project examples/demo-shop",
        "lines": (
            ("nodes", "14 · edges 21"),
            ("construction_complete", "true"),
            ("relation_types", "foreign_key · index_on · rls_enabled"),
            ("dependencies_verified", "false"),
            ("sql_executed", "false"),
        ),
    },
    {
        "engine": "ENGINE 03 / 06",
        "name": "Security Intelligence",
        "command": "migrivex security audit --project examples/demo-shop",
        "lines": (
            ("status", "review_required · historical_migrations"),
            ("total_events", "4"),
            ("event_types", "table_created 3 · rls_enabled 1"),
            ("tenant_columns", "organization_id"),
        ),
    },
    {
        "engine": "ENGINE 04 / 06",
        "name": "Migration Preflight",
        "command": "migrivex preflight-v2 --project examples/demo-shop",
        "lines": (
            ("status", "partial"),
            ("findings", "0 · domains_reported 10"),
            ("severity", "critical 0 · high 0 · medium 0 · low 0"),
            ("coverage", "dependencies UNKNOWN · 4 cores NOT_RUN"),
            ("live_database_verified", "false"),
        ),
    },
    {
        "engine": "ENGINE 05 / 06",
        "name": "Context Optimization",
        "command": "migrivex context-v3 --project examples/demo-shop --query orders",
        "lines": (
            ("status", "partial"),
            ("count_mode", "estimated · tokens 352"),
            ("output_bytes", "5188"),
            ("token_limit_verified", "false"),
            ("cache_used", "false"),
        ),
    },
    {
        "engine": "ENGINE 06 / 06",
        "name": "Evidence-Based Error Diagnostics",
        "command": "migrivex diagnose-v2 --sqlstate 42P01 --target public.orders",
        "lines": (
            ("status", "partial"),
            ("condition", "42P01 undefined_table · catalog PG17"),
            ("hypotheses", "3 · all inferred"),
            ("evidence", "3 · every reference resolves"),
            ("root_cause_verified", "false · sql_executed false"),
        ),
    },
)

#: Frame timing in milliseconds.
TYPING_MS = 22
HOLD_MS = 3800
INTRO_MS = 1400


def load_fonts():
    mono = Path("C:/Windows/Fonts/consola.ttf")
    mono_bold = Path("C:/Windows/Fonts/consolab.ttf")

    if not mono.exists():
        return (
            ImageFont.load_default(),
            ImageFont.load_default(),
        )

    return (
        ImageFont.truetype(str(mono), 17),
        ImageFont.truetype(str(mono_bold), 17),
    )


FONT, FONT_BOLD = load_fonts()


def base_frame():
    image = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(image)

    draw.rounded_rectangle(
        (PAD, PAD, W - PAD, H - PAD), radius=12,
        fill=PANEL, outline=BORDER,
    )

    # window controls
    for offset, color in ((0, RED), (22, AMBER), (44, GREEN)):
        x = PAD + 24 + offset
        draw.ellipse((x, PAD + 18, x + 11, PAD + 29), fill=color)

    return image, draw


def draw_scene_header(draw, scene, index, total):
    draw.text(
        (PAD + 90, PAD + 16), f"{scene['engine']}",
        font=FONT_BOLD, fill=MUTED,
    )
    draw.text(
        (W - PAD - 24, PAD + 16),
        f"{index + 1} / {total}",
        font=FONT, fill=MUTED, anchor="ra",
    )

    draw.text(
        (PAD + 24, PAD + 52), scene["name"],
        font=FONT_BOLD, fill=INK,
    )

    prompt = f"$ {scene['command']}"
    draw.text(
        (PAD + 24, PAD + 88), prompt,
        font=FONT, fill=GREEN,
    )

    draw.line(
        (PAD + 24, PAD + 118, W - PAD - 24, PAD + 118),
        fill=BORDER,
    )


def draw_output(draw, scene, visible_lines, progress):
    top = PAD + 132

    for row, (key, value) in enumerate(scene["lines"][:visible_lines]):
        y = top + row * LINE
        draw.text(
            (PAD + 24, y), f"{key}:",
            font=FONT, fill=BLUE,
        )
        draw.text(
            (PAD + 250, y), value,
            font=FONT, fill=INK,
        )

    # progress bar
    bar_y = H - PAD - 30
    bar_x0 = PAD + 24
    bar_x1 = W - PAD - 24
    draw.rounded_rectangle(
        (bar_x0, bar_y, bar_x1, bar_y + 4),
        radius=2, fill=BORDER,
    )
    filled = bar_x0 + int((bar_x1 - bar_x0) * progress)
    draw.rounded_rectangle(
        (bar_x0, bar_y, filled, bar_y + 4),
        radius=2, fill=GREEN,
    )


def draw_cursor(draw, scene, visible_lines):
    """Block cursor on the line currently being written, at end of its value."""

    if visible_lines <= 0:
        return

    row = visible_lines - 1
    _key, value = scene["lines"][row]
    y = PAD + 132 + row * LINE

    width = draw.textlength(value, font=FONT)
    x = PAD + 250 + width + 4

    draw.rectangle((x, y + 1, x + 9, y + 18), fill=GREEN)


def scene_frames(scene, index, total):
    frames = []
    total_lines = len(scene["lines"])

    # typing the command (three characters per frame keeps the file small
    # while still reading as progressive typing)
    command = scene["command"]
    for step in range(3, len(command) + 3, 3):
        image, draw = base_frame()
        draw_scene_header(draw, scene, index, total)
        partial = command[:step]
        draw.rectangle(
            (PAD + 24, PAD + 86, W - PAD - 24, PAD + 108), fill=PANEL,
        )
        draw.text(
            (PAD + 24, PAD + 88), f"$ {partial}",
            font=FONT, fill=GREEN,
        )
        draw_output(draw, scene, 0, 0)
        frames.append((image, TYPING_MS * 3))

    # progressively revealing output, one line at a time; each line rests long
    # enough to read before the next appears
    for visible in range(1, total_lines + 1):
        image, draw = base_frame()
        draw_scene_header(draw, scene, index, total)
        draw_output(
            draw, scene, visible,
            (index + visible / total_lines) / total,
        )
        frames.append((image, HOLD_MS // 3))

    # settled frame with a blinking cursor
    for blink in (0, 1):
        image, draw = base_frame()
        draw_scene_header(draw, scene, index, total)
        draw_output(draw, scene, total_lines, (index + 1) / total)
        if blink:
            draw_cursor(draw, scene, total_lines)
        frames.append((image, 700))

    return frames


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--dry-run":
        for scene in SCENES:
            print(scene["engine"], "|", scene["command"])
        return 0

    frames = []

    # intro frame
    image, draw = base_frame()
    draw.text(
        (W // 2, H // 2 - 20), "migrivex 0.2.0",
        font=FONT_BOLD, fill=INK, anchor="mm",
    )
    draw.text(
        (W // 2, H // 2 + 14), "six static engines · offline",
        font=FONT, fill=MUTED, anchor="mm",
    )
    frames.append((image, INTRO_MS))

    for index, scene in enumerate(SCENES):
        frames.extend(scene_frames(scene, index, len(SCENES)))

    images = [frame for frame, _ in frames]
    durations = [duration for _, duration in frames]

    # Quantize to a small palette: the terminal is a handful of flat colors,
    # so 64 colors is visually lossless here and roughly halves the file.
    images = [
        frame.quantize(colors=64, method=Image.Quantize.MEDIANCUT,
                       dither=Image.Dither.NONE)
        for frame in images
    ]

    OUT.parent.mkdir(parents=True, exist_ok=True)

    images[0].save(
        OUT,
        save_all=True,
        append_images=images[1:],
        duration=durations,
        loop=0,
        optimize=True,
        disposal=1,
    )

    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size} bytes, "
          f"{len(images)} frames)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
