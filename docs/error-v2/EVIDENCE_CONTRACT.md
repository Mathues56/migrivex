# Evidence Contract

The evidence payload is the sum of the per-core payloads plus the validation
envelope. Each core keeps its own `to_payload()`; Core 06 adds the validation
report. Nothing merges them into a single verdict.

## Payload flags

Every Error V2 payload carries, and every value is `false`:

| Flag | Meaning |
|---|---|
| `sql_executed` | no SQL was run |
| `database_modified` | no database changed |
| `live_database_verified` | no live state was observed (Core 04, 06) |
| `recommendations_executed` | no recommendation was applied (Core 05) |
| `automatic_fix` | nothing was fixed automatically (Core 05) |
| `root_cause_verified` | no cause was confirmed (Core 03) |

## Evidence report

```
{
  "core": "evidence_validation",
  "sqlstate": "...",
  "dimensions": [
    {"dimension": "...", "state": "...", "findings": [...],
     "limitations": [...]}
  ],
  "coverage": {
    "complete": false,
    "reasons": ["dimension_not_complete:context_correlation"],
    "dimensions_complete": 5,
    "dimensions_total": 6
  },
  "limitations": [...],
  "resources": {"dimensions": 6, "findings": 0},
  "evidence_validated": true,
  "live_database_verified": false,
  "sql_executed": false,
  "database_modified": false
}
```

## Invariants

- `coverage.complete` is true only when every dimension is
  `complete_within_model` or `not_applicable`, and no finding limit was hit.
- `coverage.complete` cannot be true while `reasons` is non-empty (enforced).
- A dimension at `complete_within_model` carries no findings (enforced).
- `dimensions` is always in fixed pipeline order:
  `error_parsing`, `sqlstate_classification`, `structural_identity`,
  `root_cause_hypotheses`, `context_correlation`, `resolution`.

## Determinism

Findings are produced by sorted iteration; the payload has no timestamp, no
duration and no random identifier, so the same input yields the same bytes.
