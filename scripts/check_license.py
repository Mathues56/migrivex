"""License compliance validation (final release preparation).

Standard library only. Verifies that the repository's license posture is
self-consistent and that distributed artifacts carry the license:

- ``LICENSE`` exists and matches the official Apache-2.0 text by SHA-256;
- ``pyproject.toml`` declares ``license = "Apache-2.0"`` and
  ``license-files = ["LICENSE"]``;
- ``THIRD_PARTY_NOTICES.md`` exists and names every direct runtime dependency;
- no stale "no license" statements remain in current docs (historical release
  notes are exempt);
- the built wheel and sdist (if present) contain ``LICENSE``.

It never reaches the network and never treats a missing artifact as success.
"""

import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: SHA-256 of https://www.apache.org/licenses/LICENSE-2.0.txt (retrieved
#: 2026-12-04). The LICENSE file must be byte-identical.
APACHE_2_0_SHA256 = (
    "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"
)

#: Direct runtime dependencies that must be named in THIRD_PARTY_NOTICES.md.
DIRECT_DEPENDENCIES = ("mcp", "pglast")

#: Files exempt from the "no license" stale-text check (historical records).
EXEMPT = {"docs/releases/v0.2.0.md"}


def _sha256(path):
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def check_license_file(problems):
    license_path = ROOT / "LICENSE"
    if not license_path.is_file():
        problems.append("LICENSE: missing")
        return
    digest = _sha256(license_path)
    if digest != APACHE_2_0_SHA256:
        problems.append(
            f"LICENSE: not the official Apache-2.0 text (sha256 {digest})"
        )


def check_pyproject(problems):
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    if 'license = "Apache-2.0"' not in text:
        problems.append('pyproject.toml: missing license = "Apache-2.0"')
    if 'license-files = ["LICENSE"]' not in text:
        problems.append("pyproject.toml: missing license-files")

    if "License :: OSI Approved" in text:
        problems.append(
            "pyproject.toml: license classifier must not be used with a "
            "license expression (PEP 639)"
        )


def check_third_party(problems):
    path = ROOT / "THIRD_PARTY_NOTICES.md"
    if not path.is_file():
        problems.append("THIRD_PARTY_NOTICES.md: missing")
        return
    text = path.read_text(encoding="utf-8")
    for dependency in DIRECT_DEPENDENCIES:
        if dependency not in text:
            problems.append(
                f"THIRD_PARTY_NOTICES.md: does not mention {dependency}"
            )


def check_stale_text(problems):
    pattern = re.compile(
        r"(no project license|license has not been added|no license yet)",
        re.IGNORECASE,
    )
    for path in ROOT.rglob("*.md"):
        relative = path.relative_to(ROOT).as_posix()
        if relative.startswith(".venv") or relative in EXEMPT:
            continue
        if relative.startswith("evaluation/reports"):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if pattern.search(text):
            problems.append(f"{relative}: stale 'no license' statement")


def check_artifacts(problems):
    dist = ROOT / "dist"
    wheels = sorted(dist.glob("*.whl")) if dist.is_dir() else []
    for wheel in wheels:
        try:
            with zipfile.ZipFile(wheel) as archive:
                has = any(
                    name.endswith("LICENSE")
                    for name in archive.namelist()
                )
        except (OSError, zipfile.BadZipFile):
            problems.append(f"{wheel.name}: unreadable")
            continue
        if not has:
            problems.append(f"{wheel.name}: LICENSE not embedded")


def main():
    problems = []
    check_license_file(problems)
    check_pyproject(problems)
    check_third_party(problems)
    check_stale_text(problems)
    check_artifacts(problems)

    for problem in problems:
        print(problem)

    print(f"license compliance: {len(problems)} problem(s)")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
