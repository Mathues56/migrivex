# Reproducibility

A run is reproducible when the same inputs produce the same non-timing results.
This framework enforces that with pinned commits, content hashes, deterministic
serialization and explicit environment capture.

## Pinned inputs

- **Commit:** every real dataset manifest records the full commit SHA
  (`9a27a1542c690287bc31d00e608e6609fc1a120a` for the Supabase datasets). No
  run depends on a moving `HEAD`.
- **Content hash:** each manifest records a SHA-256 over the sorted,
  length-delimited `(name, text)` pairs (`evaluation.datasets.content_hash`).
  Materialization recomputes the hash and sets `verified: true|false`; an
  unverified dataset's results are not trusted.
- **Ground truth and scenarios** are versioned JSON in the repository,
  reviewed like code.

## Deterministic output

- JSON is serialized with `sort_keys=True`, `ensure_ascii=True`,
  `allow_nan=False` — byte-stable for identical input.
- Engines are iterated in sorted name order; datasets in sorted name order.
- The canonical digest used for determinism excludes timing and memory fields.

## Environment capture

Every report records:

```json
{
  "python": "3.13.3",
  "platform": "Windows-10-10.0.19045-SP0",
  "machine": "AMD64",
  "migrivex_version": "0.2.0",
  "parser": "pglast v7.24"
}
```

A different environment is a different measurement condition; the report makes
that visible rather than hiding it.

## Reproducing a report

```bash
# 1. Fetch the dataset at the pinned commit (once)
git clone --depth 1 --filter=blob:none --sparse \
  https://github.com/supabase/supabase checkout
cd checkout && git sparse-checkout set examples
git checkout 9a27a1542c690287bc31d00e608e6609fc1a120a

# 2. Run the evaluation offline
python -m evaluation.run --checkout /abs/path/checkout \
  --out evaluation/reports
```

Compare the new `evaluation.json` with a prior one. Non-timing sections
(`verified`, counts, `facts`, `evaluation`) must match; timing sections
(`performance`) vary by machine and load and are excluded from equality checks.

## Integrity

- A hash mismatch is surfaced as `verified: false`, never silently accepted.
- The manifest is the source of truth for the commit; the framework never
  re-resolves a branch.
- No network access happens during evaluation; the checkout is supplied by the
  operator.

## Seeds

No random sampling is performed. There are no seeds to fix because selection is
deterministic (sorted manifests, sorted files, fixed scenarios). If a future
version samples, it must record the seed in the manifest.
