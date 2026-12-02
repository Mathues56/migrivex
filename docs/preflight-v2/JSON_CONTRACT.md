# Preflight V2 — JSON contract

Engine: `migration_preflight_v2`. Schema version: `1.0`.

The response is one compact JSON document: ASCII-safe, sorted keys, no
NaN/Infinity, no duplicate keys and no SQL text. It is validated by
`preflight_v2/diagnostic_contract.py` before it is returned; a response that
violates the contract is rejected rather than trimmed silently.

## Top-level envelope

| Field | Type | Meaning |
| --- | --- | --- |
| `schema_version` | `"1.0"` | Contract version |
| `engine` | `"migration_preflight_v2"` | Engine identifier |
| `scope` | `"historical_migrations"` | What was analyzed |
| `status` | `"ok"` / `"partial"` | `ok` only when every coverage domain is complete within the model |
| `highest_observed_severity` | severity or `null` | Maximum severity among findings |
| `highest_observed_severity_is_upper_bound` | `false` | Always false: an observed classification is not a bound on risk |
| `coverage_complete` | boolean | True only when every domain is `COMPLETE_WITHIN_MODEL`/`NOT_APPLICABLE` |
| `coverage` | array | One entry per coverage domain, in fixed order |
| `sources` | array | One entry per core, in execution order |
| `summary` | object | Counts and coverage flags |
| `findings` | array | Consolidated findings, deterministically ordered |
| `resource_usage` | object | Shared ledger usage and analysis counters |
| `limitations` | array | Statements that bound what the analysis establishes |
| `sql_executed` | `false` | Mandatory |
| `database_modified` | `false` | Mandatory |
| `live_database_verified` | `false` | Mandatory |
| `independent_audit_performed` | `false` | Mandatory |

The four mandatory flags are checked with `is False`; any other value is a
contract violation.

## `summary`

`findings`, `critical`, `high`, `medium`, `low`, `info`, `coverage_complete`,
`domains_reported`.

- `summary.findings` equals the length of `findings`.
- Each severity count equals the number of findings with that severity.
- `summary.coverage_complete` equals `coverage_complete`.
- `domains_reported` equals the length of `coverage`.

Any inconsistency is a contract violation.

## `coverage`

Domains, in this order: `ast`, `structural_state`, `operations`,
`dependencies`, `compatibility`, `integrity`, `locks`, `security`,
`diagnostics`, `serialization`.

Each entry is `{domain, state, reasons, findings}` where `state` is one of:

| State | Meaning | `reasons` |
| --- | --- | --- |
| `COMPLETE_WITHIN_MODEL` | Everything this model can establish was established | must be empty |
| `PARTIAL` | The component ran but its own budget truncated it | must be non-empty |
| `UNKNOWN` | The component ran but could not establish the answer | must be non-empty |
| `UNSUPPORTED` | The construct is outside what the model supports | must be non-empty |
| `NOT_APPLICABLE` | The domain does not apply to this analysis | must be empty |
| `NOT_RUN` | The component did not run | must be non-empty |

Two rules always hold:

1. An incomplete domain is never reported as complete, and a truncated
   domain never claims completeness.
2. The absence of findings in a domain is never evidence that the
   corresponding risk is absent.

`findings` in a coverage entry counts the findings mapped to that domain
(for example `locks` counts `AVAILABILITY` and `TRANSACTION` findings).
Domains without a mapped dimension report `0`.

## `sources`

One entry per core, in execution order: `migration_state`,
`operation_intelligence`, `dependency_graph`, `impact`, `compatibility`,
`integrity`, `lock`, `security_impact`.

Each entry is `{core, ran, complete, reasons, duration_ms, resources}`.

- `ran: true` and `complete: false` requires a non-empty `reasons`.
- `ran: false` must report `complete: false` and empty `reasons`.
- `duration_ms` is wall-clock instrumentation and is excluded from the
  determinism signature.

## `findings`

Each finding:

| Field | Type |
| --- | --- |
| `finding_id` | `PF-<16 hex>` — deterministic hash of the identity |
| `rule_id` | `PREFLIGHT-*` catalog identifier |
| `dimension` | one of the ten `RiskDimension` values |
| `severity` | `CRITICAL` / `HIGH` / `MEDIUM` / `LOW` / `INFO` |
| `confidence` | `STATIC_EVIDENCE` / `INFERRED` / `UNKNOWN` |
| `subject` | non-empty object description |
| `statement_index` | integer |
| `message` | non-empty |
| `consequence` | stable consequence token |
| `origin_rules` | upstream rule identifiers |
| `origin_cores` | upstream core names |
| `conditions` | conditions under which the rule fired |
| `unknowns` | unverified information |
| `limitations` | what the finding does not establish |
| `recommendations` | array of `{action, rationale, verification}` |
| `evidence` | non-empty array of evidence objects |

A finding whose dimension differs from the dimension of its catalog rule is
a contract violation. An unknown `rule_id` is a contract violation.

## `evidence`

`{file, line, column, offset, statement_kind, origin, origin_rule,
origin_core, generation, target}`.

- `file` non-empty, `line >= 1`, `column >= 1`.
- `origin_rule` non-empty, `origin_core` one of the eight core names,
  `origin` either `historical` or `candidate`.
- `generation`, when present, is an integer `>= 1`.
- `target`, when present, is non-empty.

## `resource_usage`

Contains the shared ledger (`limits`, `used`, `refused`), the counters
(`findings_returned`, `findings_omitted`, `dimension_counts`,
`dimensions_with_findings`, `correlated_subjects`), the analyzed
`candidate_file` and `cores_completed`/`cores_expected`.

A `refused` entry means the ledger declined work: the analysis is truncated
and the `diagnostics` domain is `PARTIAL`.

## Truncation

When the byte budget cannot carry every finding:

- `resource_usage.findings_omitted` is greater than zero,
- `status` is `partial`,
- `coverage.diagnostics` is `PARTIAL` with reason `response_truncated`,
- `coverage.serialization` is `PARTIAL` with reason
  `findings_omitted_from_response`,
- `limitations` includes `response_truncated_to_fit_byte_budget`.

Omission is never hidden. If even the metadata-only response cannot fit the
budget, the serializer raises instead of returning a partial envelope.

## Determinism

Two runs over identical input produce identical findings, ordering,
coverage and source states. `diagnostic_serialization.determinism_signature`
hashes the payload with measured durations normalized to zero; the test
suite and the benchmark both assert equality.
