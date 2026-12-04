"""Command-line entrypoint for the evaluation framework.

    python -m evaluation.run --checkout DIR --out evaluation/reports

Materializes the pinned real datasets from ``--checkout`` (a local clone at the
manifest's commit), verifies hashes, runs the engines and the synthetic
scenarios and the CI evaluation, evaluates against ground truth, and writes
JSON, Markdown and CSV reports. Offline: it never clones and never reaches the
network.
"""

import argparse
import json
import sys
from pathlib import Path


def _repository_root():
    return Path(__file__).resolve().parents[1]


def evaluate_all(checkout_root):
    """Run the full evaluation and return the canonical report document."""

    from . import __version__
    from .ci_eval import run_ci_evaluation
    from .evaluate import evaluate_dataset
    from .registry import load_dataset_manifests, load_ground_truth
    from .runner import environment, run_dataset, run_scenarios

    manifests = load_dataset_manifests()
    ground_truth = load_ground_truth()

    real = []

    for name in sorted(manifests):
        manifest = manifests[name]
        dataset_report = run_dataset(manifest, checkout_root)

        labels = [
            label
            for case, case_labels in ground_truth.items()
            if case.startswith(name + "/")
            for label in case_labels
        ]

        dataset_report["evaluation"] = evaluate_dataset(
            dataset_report, labels,
        )
        real.append(dataset_report)

    return {
        "tool": "migrivex-evaluation",
        "evaluation_version": __version__,
        "environment": environment(),
        "real_datasets": real,
        "synthetic_scenarios": run_scenarios(),
        "ci_action": run_ci_evaluation(),
        "population_note": (
            "real datasets and synthetic scenarios are separate populations; "
            "they are never aggregated into one score"
        ),
    }


def write_reports(document, out_dir):
    from .report import to_csv, to_json, to_markdown

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    (out_dir / "evaluation.json").write_text(
        to_json(document), encoding="utf-8",
    )
    (out_dir / "evaluation.md").write_text(
        to_markdown(document), encoding="utf-8",
    )
    (out_dir / "evaluation.csv").write_text(
        to_csv(document), encoding="utf-8",
    )

    return [
        out_dir / "evaluation.json",
        out_dir / "evaluation.md",
        out_dir / "evaluation.csv",
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="evaluation")
    parser.add_argument(
        "--checkout", required=True,
        help="Local checkout of the dataset repository at the pinned commit.",
    )
    parser.add_argument(
        "--out", default=str(_repository_root() / "evaluation" / "reports"),
    )
    parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    document = evaluate_all(args.checkout)
    paths = write_reports(document, args.out)

    if args.json:
        print(json.dumps({
            "reports": [str(path) for path in paths],
            "real_datasets": len(document["real_datasets"]),
            "synthetic_scenarios": len(document["synthetic_scenarios"]),
            "ci_cases": len(document["ci_action"]["cases"]),
        }, sort_keys=True))
    else:
        for path in paths:
            print(f"wrote {path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
