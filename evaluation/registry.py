"""Registry: load manifests, ground truth and scenarios from disk.

This module never invents data. Manifests, ground-truth labels and scenarios
are read from versioned JSON files under ``evaluation/``. A missing file is an
error, not an empty success.

The dataset *files themselves* are not vendored. A manifest records the pinned
commit and a content hash; the runner materializes the files from a local
checkout (see ``datasets/materialize.py``) and verifies the hash before any
engine sees them.
"""

import json
from pathlib import Path

from .model import (
    DatasetManifest,
    GroundTruthLabel,
    Scenario,
    SourceKind,
    Tier,
    TruthStatus,
)

ROOT = Path(__file__).resolve().parent


def _read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def load_dataset_manifests(directory=None):
    """Return ``{name: DatasetManifest}`` from ``manifests/*.json``."""

    directory = Path(directory) if directory else ROOT / "manifests"

    if not directory.is_dir():
        raise FileNotFoundError(f"No manifests directory: {directory}")

    manifests = {}

    for path in sorted(directory.glob("*.json")):
        document = _read_json(path)
        manifest = _manifest_from(document)
        manifests[manifest.name] = manifest

    if not manifests:
        raise FileNotFoundError(f"No manifests in {directory}")

    return manifests


def _manifest_from(document):
    return DatasetManifest(
        name=document["name"],
        source_kind=SourceKind(document["source_kind"]),
        tier=Tier(document["tier"]),
        url=document.get("url", ""),
        license=document.get("license", ""),
        commit=document.get("commit", ""),
        directories=tuple(document.get("directories", [])),
        ordering=document.get("ordering", "lexicographic"),
        sql_characteristics=tuple(
            document.get("sql_characteristics", [])
        ),
        limitations=tuple(document.get("limitations", [])),
        files=int(document.get("files", 0)),
        bytes=int(document.get("bytes", 0)),
        sha256=document["sha256"],
        notes=document.get("notes", ""),
    )


def load_ground_truth(directory=None):
    """Return ``{case: [GroundTruthLabel, ...]}`` from ``ground_truth/*.json``.

    Each file is ``{"cases": [{"case": id, "labels": [...]}]}``.
    """

    directory = Path(directory) if directory else ROOT / "ground_truth"

    if not directory.is_dir():
        raise FileNotFoundError(f"No ground_truth directory: {directory}")

    cases = {}

    for path in sorted(directory.glob("*.json")):
        document = _read_json(path)

        for entry in document.get("cases", []):
            labels = [
                GroundTruthLabel(
                    case=entry["case"],
                    kind=item["kind"],
                    expected=item["expected"],
                    status=TruthStatus(item["status"]),
                    note=item.get("note", ""),
                )
                for item in entry.get("labels", [])
            ]
            cases.setdefault(entry["case"], []).extend(labels)

    if not cases:
        raise FileNotFoundError(f"No ground truth in {directory}")

    return cases


def load_scenarios(directory=None):
    """Return ``{name: Scenario}`` from ``scenarios/*.json``."""

    directory = Path(directory) if directory else ROOT / "scenarios"

    if not directory.is_dir():
        raise FileNotFoundError(f"No scenarios directory: {directory}")

    scenarios = {}

    for path in sorted(directory.glob("*.json")):
        document = _read_json(path)

        for entry in document.get("scenarios", []):
            scenarios[entry["name"]] = _scenario_from(entry)

    if not scenarios:
        raise FileNotFoundError(f"No scenarios in {directory}")

    return scenarios


def _scenario_from(entry):
    expectations = tuple(
        GroundTruthLabel(
            case=f"{entry['name']}/{item['kind']}",
            kind=item["kind"],
            expected=item["expected"],
            status=TruthStatus(item["status"]),
            note=item.get("note", ""),
        )
        for item in entry.get("expectations", [])
    )

    migrations = tuple(
        (item["name"], item["sql"]) for item in entry.get("migrations", [])
    )

    return Scenario(
        name=entry["name"],
        description=entry.get("description", ""),
        migrations=migrations,
        expectations=expectations,
        tags=tuple(entry.get("tags", [])),
    )


__all__ = [
    "ROOT",
    "load_dataset_manifests",
    "load_ground_truth",
    "load_scenarios",
]
