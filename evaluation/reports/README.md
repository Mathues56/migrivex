# Generated reports

These files are produced by:

```bash
python -m evaluation.run --checkout /path/to/pinned/checkout
```

- `evaluation.json` — canonical machine record (facts, metrics, environment,
  performance). Timing fields vary per run; everything else is deterministic.
- `evaluation.md` — human summary.
- `evaluation.csv` — flat per-dataset/per-engine table.

The environment recorded in these reports:

- Migrivex release 0.2.0, pglast v7.24, Python 3.13.3, Windows 10 (AMD64).

Datasets: five real Supabase examples (Apache-2.0) at commit
`9a27a1542c690287bc31d00e608e6609fc1a120a`, plus six synthetic Tier D
scenarios. See `docs/evaluation/` for methodology and limitations.

Do not edit these files by hand. Regenerate them from a pinned checkout.
