"""Documentation validation (Developer Experience, Phase 06).

Standard library only. Checks the repository's Markdown for:

- relative links that point at missing files;
- image references that point at missing files;
- SVG XML well-formedness for every referenced local SVG;
- UTF-8 decodability of every checked file;
- JSON examples in fenced ```json blocks that actually parse;
- a set of documented commands that must appear in the CLI reference;
- version references that must match ``pyproject.toml``.

It never executes a code block found in documentation and never reaches the
network. Exit code 0 means every check passed; 1 means at least one problem.
"""

import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Directories scanned for Markdown.
SCAN_DIRS = ("docs", "evaluation")

#: Markdown image/link pattern.
_LINK = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")

#: Fenced json block.
_JSON_BLOCK = re.compile(r"```json\s*\n(.*?)```", re.DOTALL)

#: External schemes to ignore.
_EXTERNAL = ("http://", "https://", "mailto:", "#", "data:")


def _iter_markdown():
    files = [ROOT / "README.md", ROOT / "README.pt-BR.md", ROOT / "CONTRIBUTING.md",
             ROOT / "AGENTS.md"]
    for directory in SCAN_DIRS:
        base = ROOT / directory
        if base.is_dir():
            files.extend(sorted(base.rglob("*.md")))
    return [path for path in files if path.is_file()]


def _read(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return None, f"{path}: not readable as UTF-8 ({error})"


def _check_links(path, text):
    problems = []
    for match in _LINK.finditer(text):
        target = match.group(1).strip()
        if target.startswith(_EXTERNAL):
            continue
        # Strip a trailing anchor and title.
        target = target.split("#", 1)[0].split('"', 1)[0].strip()
        if not target:
            continue
        resolved = (path.parent / target).resolve()
        if not resolved.exists():
            problems.append(f"{path}: broken link -> {target}")
    return problems


def _check_svgs(paths):
    problems = []
    for path in paths:
        try:
            ET.parse(path)
        except (OSError, ET.ParseError) as error:
            problems.append(f"{path}: invalid SVG XML ({error})")
    return problems


def _referenced_svgs(markdown_paths):
    svgs = set()
    for path in markdown_paths:
        text = _read(path)
        if not isinstance(text, str):
            continue
        for match in _LINK.finditer(text):
            target = match.group(1).strip().split("#", 1)[0]
            if target.lower().endswith(".svg") and not target.startswith(
                _EXTERNAL
            ):
                resolved = (path.parent / target).resolve()
                if resolved.exists():
                    svgs.add(resolved)
    return svgs


def _check_json_blocks(path, text):
    problems = []
    for match in _JSON_BLOCK.finditer(text):
        body = match.group(1)
        try:
            json.loads(body)
        except ValueError as error:
            problems.append(f"{path}: invalid JSON example ({error})")
    return problems


def _check_versions(markdown_paths):
    """Every stated ``migrivex 0.2.0``-style version must match pyproject."""

    problems = []
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.MULTILINE)
    if not match:
        return ["pyproject.toml: version not found"]
    version = match.group(1)
    pattern = re.compile(r"migrivex\s+(v?\d+\.\d+\.\d+)", re.IGNORECASE)

    # Planned release notes describe a future version on purpose; they are not
    # a claim about the current package version.
    planned = {
        f"docs/releases/v{version_major_minor_next(version)}.md"
    }

    for path in markdown_paths:
        relative = path.relative_to(ROOT).as_posix()
        if relative in planned:
            continue
        # A published release note describes its own version by design.
        own = re.fullmatch(r"docs/releases/v(\d+\.\d+\.\d+)\.md", relative)
        text = _read(path)
        if not isinstance(text, str):
            continue
        for found in pattern.finditer(text):
            stated = found.group(1).lstrip("v")
            if own and stated == own.group(1):
                continue
            if stated != version:
                problems.append(
                    f"{path}: states migrivex {stated}, package is {version}"
                )
    return problems


def version_major_minor_next(version):
    """Return the next minor version ``MAJOR.MINOR.0`` after ``version``."""

    parts = version.split(".")
    major = int(parts[0])
    minor = int(parts[1]) + 1 if len(parts) > 1 else 0
    return f"{major}.{minor}.0"


def _check_cli_reference():
    """The CLI reference must document each real command."""

    reference = ROOT / "docs" / "reference" / "CLI.md"
    if not reference.is_file():
        return [f"{reference}: missing CLI reference"]
    text = reference.read_text(encoding="utf-8")
    required = [
        "migrivex doctor", "migrivex info", "migrivex init", "migrivex config",
        "migrivex project", "migrivex ast", "migrivex graph",
        "migrivex security", "migrivex preflight-v2", "migrivex context-v3",
        "migrivex diagnose-v2", "migrivex mcp", "migrivex ci",
    ]
    return [
        f"{reference}: missing command {command}"
        for command in required if command not in text
    ]


def main():
    problems = []
    markdown = _iter_markdown()

    for path in markdown:
        text = _read(path)
        if not isinstance(text, str):
            problems.append(text)
            continue
        problems.extend(_check_links(path, text))
        problems.extend(_check_json_blocks(path, text))

    problems.extend(_check_svgs(_referenced_svgs(markdown)))
    problems.extend(_check_versions(markdown))
    problems.extend(_check_cli_reference())

    for problem in problems:
        print(problem)

    print(
        f"checked {len(markdown)} markdown files, "
        f"{len(problems)} problem(s)"
    )

    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
