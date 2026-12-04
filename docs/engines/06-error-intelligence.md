# Engine 06 — Error Intelligence

Diagnoses a reported PostgreSQL error using the SQLSTATE catalogue and static
evidence. Root causes are **hypotheses with a confidence**, never verified
causes.

- **Python:** `sql_toolkit.error_v2.ErrorIntelligenceV2().diagnose_document(error)`
- **CLI:** `migrivex diagnose-v2 [--sqlstate CODE] [--message TEXT]`
- **MCP:** `diagnose_error`, `diagnose_error_v2`
- **Deep docs:** [error-v2 architecture](../error-v2/ARCHITECTURE.md),
  [SQLSTATE catalogue](../error-v2/SQLSTATE_CATALOG.md),
  [JSON contract](../error-v2/JSON_CONTRACT.md)

## Responsibility

Parse the error, classify it (SQLSTATE), extract object identity, correlate
with context, form root-cause hypotheses, validate evidence, and assemble a
versioned diagnostic with conditional recommendations.

## Input

- `error` — text **or** a structured mapping (e.g. `{"sqlstate": "42P01",
  "message": "..."}`).
- Optional reports (`ast`, `graph`, `security`, `preflight`, `context`) the
  caller already holds.

## Output

`(text, document)` with keys `status`, `error`, `classification`,
`hypotheses`, `recommendations`, `evidence`, `contradictions`,
`required_information`, `coverage`, `limitations`, and
`root_cause_verified` (false — causes are hypotheses).

## Capabilities

- SQLSTATE recognition against a 261-condition catalogue.
- Error classification and object-identity extraction.
- Context correlation and root-cause hypothesis relevance.
- Evidence validation and contradiction handling; explicit unknown state.
- Conditional recommendations (each with rationale and verification).

## Contracts and evidence

Every hypothesis carries evidence or is marked `UNKNOWN`. The engine never
converts insufficient evidence into a confirmed cause; `root_cause_verified`
stays false. Unknown SQLSTATEs are reported with `specialized_support: false`,
not treated as failures.

## Limitations

- Without a SQLSTATE, a plain prose message may not classify.
- Root causes are hypotheses; the engine never claims a verified cause and
  never executes SQL to confirm one.
- Correlation quality depends on the reports the caller supplies; a missing
  source becomes a coverage gap (`not_run`/`unknown`), never "complete".
