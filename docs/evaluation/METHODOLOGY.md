# Evaluation methodology

The Migrivex Evaluation Framework measures the six existing engines against
pinned, licensed real datasets and synthetic scenarios. It **evaluates**; it
does not change an engine, add a seventh, execute SQL or contact a database.

## Goals

1. Measure what each engine actually does on real PostgreSQL migration text.
2. Separate **real** results from **synthetic** results, always.
3. Distinguish *not applicable* from *zero* and *failed* from *clean*.
4. Be reproducible: pinned commits, content hashes, deterministic reports.

## Pipeline

```
manifests + ground_truth + scenarios   (versioned JSON)
        │
        ▼
materialize(dataset)  ── verify SHA-256 against manifest
        │
        ▼
runners/engines  ── run each engine, record facts + timing
        │
        ▼
evaluate  ── compare to ground truth (confirmed / partial / not-evaluable)
        │
        ▼
report  ── JSON (canonical) + Markdown + CSV
```

## Independent ground truth

Ground truth is **never** the engine's own output. It is derived from:

- manual reading of the SQL at the pinned commit (table names, references,
  RLS/policy declarations read directly);
- verifiable specifications (SQLSTATE catalog, PostgreSQL docs);
- the engines' *declared* coverage statements for limitation cases.

Each label carries a `status`:

| Status | Meaning | Scored? |
| --- | --- | --- |
| `confirmed` | checked against an independent anchor | precision/recall |
| `partial` | covers part of the fact, or a category not an id | recall only, reported separately |
| `unverified` | a documented expectation | no |
| `not-evaluable` | static analysis cannot decide, or the engine declared it could not examine | no |

Precision is scored only when the label list is a **complete** enumeration for
that kind (marked with a `complete` label). For sampled subsets only **recall**
is meaningful, because every extra true object the engine emits would
otherwise be miscounted as a false positive.

## Tiers

| Tier | Population | Example |
| --- | --- | --- |
| A | small real examples | `supabase_employees` |
| B | intermediate real complexity | `supabase_partitions`, `supabase_user_management` |
| C | broad SQL history / complex relations | `supabase_slack_clone`, `supabase_supachat` |
| D | synthetic stress / limitation / failure | `D-unsupported-domain`, `D-destructive-change` |

Real (A–C) and synthetic (D) results are kept in separate top-level report
sections and are **never** aggregated into one score.

## Running

```bash
# materialize from a local checkout pinned at the manifest commit
python -m evaluation.run --checkout /path/to/supabase --out evaluation/reports
```

This writes `evaluation/reports/evaluation.{json,md,csv}`. The run is offline:
it never clones and never reaches the network. Materialization copies the
`.sql` files into a temporary project and verifies the content hash before any
engine sees them.

## What the framework does not do

- It never claims a vulnerability is present in production.
- It never claims a clean result means a database is secure.
- It never infers live database state.
- It never executes migrations or SQL.
- It never turns an unverifiable case into a pass or a zero.
