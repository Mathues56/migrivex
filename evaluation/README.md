# Migrivex Evaluation Framework

Reproducible, real-world evaluation of the six Migrivex engines. It measures
correctness against independent ground truth, coverage, evidence, performance
and reproducibility on pinned, licensed datasets.

It evaluates only. It never modifies an engine, adds a seventh, executes SQL or
contacts a database.

## Layout

```
evaluation/
  model.py        immutable records (manifest, label, metric, observation)
  registry.py     load manifests, ground truth, scenarios from JSON
  datasets/       materialize + hash-verify a pinned dataset checkout
  runners/        one runner per engine (ast, graph, security, preflight, context, error)
  evaluate.py     compare observations to ground truth
  metrics.py      precision/recall/F1/coverage/evidence/determinism
  ci_eval.py      local CI Action evaluation
  runner.py       orchestration + performance profiling
  report.py       JSON / Markdown / CSV
  run.py          command-line entrypoint
  manifests/      pinned dataset manifests (*.json)
  ground_truth/   independent labels (*.json)
  scenarios/      synthetic Tier D scenarios (*.json)
  reports/        generated output (json, md, csv)
```

## Run

```bash
python -m evaluation.run --checkout /path/to/pinned/checkout \
  --out evaluation/reports
```

Offline: the checkout is supplied locally; the framework never clones or
reaches the network. Dataset content is hash-verified before analysis.

## Read the docs first

- `docs/evaluation/METHODOLOGY.md` — how the pipeline works
- `docs/evaluation/DATASETS.md` — sources, licenses, pinned commits
- `docs/evaluation/GROUND_TRUTH.md` — how labels were built
- `docs/evaluation/METRICS.md` — formulas and not-applicable semantics
- `docs/evaluation/REPRODUCIBILITY.md` — hashes, environment, determinism
- `docs/evaluation/LIMITATIONS.md` — what is and is not claimed

## Principles

1. Real and synthetic results are separate populations.
2. Ground truth is independent, never the engine's own output.
3. `not applicable` is distinct from `0.0`; failed is distinct from clean.
4. Every metric carries its sample count.
5. A clean result is not a safety guarantee.
