# Diagnostic JSON Contract (Engine 06)

The public contract is versioned (`schema_version: "1.0"`,
`engine: "error_intelligence_v2"`) and validated **after serialization**, on
the bytes that will actually be emitted. Reduction changes shape — dropping a
hypothesis can orphan a recommendation — so a reduced document is re-validated.

## Shape

```json
{
  "schema_version": "1.0",
  "engine": "error_intelligence_v2",
  "status": "partial",
  "error": {
    "sqlstate": "42P01",
    "condition": "undefined_table",
    "severity": "ERROR",
    "source": "structured",
    "identity": {
      "text": "public.orders",
      "kind": null,
      "schema": "public",
      "name": "orders",
      "subobject": null,
      "generation": null
    }
  },
  "classification": {
    "catalog_version": "17",
    "catalog_match": true,
    "specialized_support": true
  },
  "hypotheses": [],
  "recommendations": [],
  "evidence": [],
  "contradictions": [],
  "required_information": [],
  "coverage": {},
  "statistics": {},
  "resource_usage": {},
  "limitations": [],
  "sections": [],
  "reason": null,
  "root_cause_verified": false,
  "sql_executed": false,
  "database_modified": false,
  "live_database_verified": false,
  "recommendations_executed": false,
  "automatic_fix": false
}
```

This is the shape, not a real result.

The structural identity lives **inside** `error.identity`, so schema, name,
subobject and generation survive to the reader. `classification` is `null`
only when the code could not be classified at all; an unknown code that is
still a syntactically valid SQLSTATE reports `catalog_match: false`.

## Validation

`validate_document` returns a sorted list of violations (empty means valid):

- Required keys present, by name.
- `schema_version` and `engine` exact.
- `status` one of the six `DiagnosticStatus` values.
- Six flags must be **exactly** `false` (a truthy `1` is rejected).
- `error.identity`, when present, is an object with a non-empty `text` and an
  integer `generation >= 1` when supplied.
- Evidence ids unique; `supports` a bool; `detail` a string.
- Hypothesis ids unique; every `evidence` / `contra_evidence` reference
  resolves to a delivered evidence id.
- A `supported_by_static_evidence` hypothesis with no evidence is rejected.
- Recommendation ids unique; every evidence reference resolves.
- A recommendation statement must not look like runnable SQL (no trailing
  `;`).
- Statistics counts match the delivered collections.
- Coverage: `complete` is a bool; complete coverage carries no reason,
  incomplete coverage carries one.
- Section kinds are known; items are lists.

## Determinism

Identical input and options produce byte-identical JSON. Keys are sorted,
separators compact, `ensure_ascii=True`. No timestamps or random ids appear.
`statistics.output_bytes` is stamped by iterating to a fixed point so the
number equals the emitted size exactly.

## Duplicate keys and non-finite values

A serialized payload is re-parsed with an `object_pairs_hook` that rejects
duplicate JSON object keys: two producers writing one field would otherwise
resolve arbitrarily. A non-finite float (`nan`, `inf`) raises rather than
emitting invalid JSON.

## Serialization tiers

Serialization has three tiers, tried in order, each re-validated:

1. **Full** — the complete document.
2. **Reduced** — sections and prose dropped, facts and their links kept;
   status becomes `partial`, `reason` becomes `response_reduced_to_fit`, and
   the limitation `response_reduced_to_fit` is added.
3. **Minimal** — status, error block, flags and empty collections; reason
   `minimal_diagnostic`.

If not even the minimal document fits the byte limit, a
`DiagnosticResponseLimitError` is raised. A truly-truncated invalid payload is
never emitted.

Three separate limits exist and must not be conflated:

- **Diagnostic limit** (`max_diagnostic_bytes`) — the assembled document.
- **Transport limit** (`max_response_bytes`) — must be `>=` the diagnostic
  limit, enforced in `DiagnosticLimits`.
- **MCP tool limit** (`MAX_RESPONSE_BYTES = 190000`) — the tool envelope.
