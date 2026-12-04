"""Evaluation runner: orchestrates datasets, scenarios and engines.

It materializes each dataset from a local checkout, verifies the content hash,
runs the applicable engines, collects findings and performance samples, and
emits one report document. Synthetic scenarios are kept in a separate section
from real datasets and are never aggregated with them.

The runner is deterministic: it iterates datasets and engines in sorted order,
and the only non-deterministic fields (timings, memory) are recorded under
``performance`` so a canonical comparison can exclude them.
"""

import hashlib
import json
import platform
import statistics
import sys
import time
import tracemalloc

from . import metrics
from .datasets import cleanup, content_hash, materialize
from .model import (
    SourceKind,
)
from .registry import (
    load_dataset_manifests,
    load_scenarios,
)
from .runners import engines

#: Number of timed repetitions per engine.
REPETITIONS = 3

#: One warmup run is discarded before timing.
WARMUP = 1


def _package_version():
    import sql_toolkit

    return getattr(sql_toolkit, "__version__", "unknown")


def _parser_version():
    try:
        import pglast

        return getattr(pglast, "__version__", "unknown")
    except Exception:
        return "unknown"


def environment():
    """Record the environment so a run is reproducible and attributable."""


    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or "unknown",
        "migrivex_version": _package_version(),
        "parser": "pglast " + str(_parser_version()),
    }


def _canonical_digest(value):
    encoded = json.dumps(
        value, sort_keys=True, ensure_ascii=True, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _timed(call, repetitions=REPETITIONS, warmup=WARMUP):
    """Return ``(last_result, performance)`` for a repeated call.

    Timings use ``perf_counter``; peak memory uses ``tracemalloc`` for the
    last run only, and is labelled as Python-level allocation, never process
    RSS.
    """

    for _ in range(warmup):
        call()

    samples = []
    last = None

    for _ in range(repetitions):
        start = time.perf_counter()
        last = call()
        samples.append((time.perf_counter() - start) * 1000)

    samples.sort()
    median = statistics.median(samples)
    p95 = (
        samples[min(len(samples) - 1, round(0.95 * (len(samples) - 1)))]
    )

    tracemalloc.start()
    call()
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    return last, {
        "repetitions": repetitions,
        "warmup": warmup,
        "median_ms": round(median, 3),
        "p95_ms": round(p95, 3),
        "min_ms": round(samples[0], 3),
        "max_ms": round(samples[-1], 3),
        "peak_traced_bytes": peak,
        "memory_note": "tracemalloc peak (Python allocations), not process RSS",
    }


def _determinism(call, repetitions=REPETITIONS):
    """Return ``(determinism_metric, reference_result)``.

    Runs the call ``repetitions`` times and compares canonical digests of the
    outputs. The first result is returned so the caller can reuse it.
    """

    digests = []
    first = None

    for _ in range(repetitions):
        result = call()
        if first is None:
            first = result
        digests.append(_canonical_digest(result))

    identical = sum(1 for digest in digests if digest == digests[0])

    return metrics.determinism(identical, repetitions), first


def run_dataset(manifest, checkout_root, *, engines_to_run=None):
    """Evaluate one real dataset and return a report dictionary."""

    project_dir, pairs, verified = materialize(checkout_root, manifest)

    try:
        result = {
            "dataset": manifest.name,
            "source_kind": str(manifest.source_kind),
            "tier": str(manifest.tier),
            "verified": verified,
            "expected_sha256": manifest.sha256,
            "actual_sha256": content_hash(pairs),
            "files": len(pairs),
            "bytes": sum(len(text.encode("utf-8")) for _, text in pairs),
            "engines": {},
        }

        selected = engines_to_run or [
            "ast", "graph", "security", "preflight",
        ]

        for engine_name in selected:
            result["engines"][engine_name] = _run_engine(
                engine_name, project_dir, manifest.name,
            )

        return result
    finally:
        cleanup(project_dir)


def _run_engine(engine_name, project_dir, dataset_name):
    runner = {
        "ast": engines.run_ast,
        "graph": engines.run_graph,
        "security": engines.run_security,
        "preflight": engines.run_preflight,
    }[engine_name]

    observation, performance = _timed(
        lambda: runner(project_dir, dataset_name),
    )

    return {
        "observation": observation.as_report(),
        "performance": performance,
    }


def run_scenarios():
    """Evaluate the synthetic scenarios and return a report dictionary.

    Results are kept under a separate top-level key from real datasets.
    """

    scenarios = load_scenarios()
    results = []

    for name in sorted(scenarios):
        scenario = scenarios[name]
        results.append(_run_scenario(scenario))

    return results


def _run_scenario(scenario):
    import tempfile
    from pathlib import Path

    project = Path(tempfile.mkdtemp(prefix="migrivex-scenario-"))
    migrations = project / "db" / "migrations"
    migrations.mkdir(parents=True)

    try:
        for name, sql in scenario.migrations:
            (migrations / name).write_text(
                sql, encoding="utf-8", newline="\n",
            )

        ast = engines.run_ast(str(project), scenario.name)
        graph = engines.run_graph(str(project), scenario.name)

        return {
            "scenario": scenario.name,
            "description": scenario.description,
            "tags": list(scenario.tags),
            "expectations": [
                item.as_report() for item in scenario.expectations
            ],
            "engines": {
                "ast": ast.as_report(),
                "graph": graph.as_report(),
            },
        }
    finally:
        cleanup(project)


def run_all(checkout_root, *, engines_to_run=None):
    """Evaluate every real dataset plus the synthetic scenarios.

    Returns a top-level report document with ``real_datasets`` and
    ``synthetic_scenarios`` as separate populations.
    """

    manifests = load_dataset_manifests()

    real = []

    for name in sorted(manifests):
        manifest = manifests[name]

        if manifest.source_kind != SourceKind.REAL:
            continue

        real.append(
            run_dataset(manifest, checkout_root, engines_to_run=engines_to_run)
        )

    synthetic = run_scenarios()

    return {
        "tool": "migrivex-evaluation",
        "evaluation_version": "1.0",
        "environment": environment(),
        "real_datasets": real,
        "synthetic_scenarios": synthetic,
        "population_note": (
            "real and synthetic results are separate populations and are "
            "never aggregated into one score"
        ),
    }


__all__ = [
    "REPETITIONS",
    "WARMUP",
    "environment",
    "run_all",
    "run_dataset",
    "run_scenarios",
]
