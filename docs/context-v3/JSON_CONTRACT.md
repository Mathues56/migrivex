# JSON Contract (Context Optimizer V3, schema 1.0)

Every V3 result is serialized as a versioned JSON document and validated
**after** serialization, against the bytes actually emitted.

## Shape

```json
{
  "schema_version": "1.0",
  "engine": "context_optimizer_v3",
  "status": "partial",
  "task": {"intents": [], "targets": [], "source": "text"},
  "context": {
    "format": "structured",
    "sections": [
      {"kind": "task", "title": "Task", "items": [], "references": []}
    ]
  },
  "budget": {
    "count_mode": "estimated",
    "token_limit_verified": false,
    "provider_equivalent": false,
    "estimated_tokens": 234,
    "exact_tokens": null,
    "output_bytes": 2639
  },
  "requirements": {"satisfied": [], "partial": [], "unmet": []},
  "coverage": {"complete": false, "reasons": [], "dimensions": {}},
  "evidence": [],
  "cache": {"used": false},
  "resource_usage": {},
  "limitations": [],
  "decisions": [],
  "recovery": [],
  "sql_executed": false,
  "database_modified": false,
  "live_database_verified": false
}
```

The example shows format, not real data.

## Validation rules

A document is valid only when **all** hold (see `validate_document`):

- every required top-level key is present;
- `schema_version == "1.0"` and `engine == "context_optimizer_v3"`;
- `status` is one of the defined statuses;
- `sql_executed`, `database_modified`, `live_database_verified` are exactly
  `false`;
- `task.intents` and `task.targets` are lists;
- every section has a known `kind` and a list of `items`;
- `budget.count_mode` is `estimated`, `exact` or `byte_only`;
- a non-`exact` run does **not** claim `token_limit_verified: true`;
- an `estimated` run does **not** carry `exact_tokens`;
- `coverage.complete` and `coverage.reasons` are consistent (a complete run
  carries no reason; an incomplete run carries at least one);
- `requirements.satisfied/partial/unmet` are lists;
- `limitations` is a list and `resource_usage` is a mapping.

## Estimates are never exact

`budget.count_mode` names the method. `estimated_tokens` is populated only
for an estimate and `exact_tokens` only for an exact count; the two are never
both set. `provider_equivalent` is `false` unless the caller supplied a
tokenizer the provider actually bills with — which this project cannot do
itself.

## Serialization and reduction

`serialize(result, query=..., max_bytes=...)` produces compact, deterministic
JSON (`sort_keys=True`). If the document exceeds `max_bytes`:

1. a **reduced** document is produced — optional sections, the decision
   trail, recovery records and the bulk resource map are dropped, while the
   mandatory sections (`task`, `coverage`, `limitations`, `unmet`) are kept;
   it is marked `partial` with `response_reduced_to_fit`;
2. if even that does not fit, a **minimal** valid document is produced;
3. if the minimal document still does not fit, `ContractError` is raised —
   an invalid or oversized payload is never emitted.

Every stage re-validates the document it is about to return.
