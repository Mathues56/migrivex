# Error Intelligence V2 — Architecture (Engine 06)

Status: Batch 02 complete - Cores 01-06. Cores 07-08 pending.

Engine 06 turns a PostgreSQL error (text, log line or structured object) into
a classified SQLSTATE and a bounded set of evidence-bound hypotheses. It never
executes SQL, never contacts a database, and never claims a confirmed root
cause.

```
error input (untrusted)
  -> Core 01 Error Parsing     -> ErrorRecord (typed fields, location, source)
  -> Core 02 SQLSTATE Intel    -> SQLStateReport (catalog condition/class)
  -> Core 03 Root Cause        -> RootCauseReport (bounded hypotheses)
  -> Core 04 Context Correlation -> CorrelationReport (labelled matches)
  -> Core 05 Resolution          -> ResolutionReport (conditional advice)
  -> Core 06 Evidence Validation -> EvidenceReport (per-dimension states)
```

Cores 04-06 are internal in this batch. No CLI, no MCP tool: public
integration belongs to Core 08.

## Module layout

| Module | Responsibility |
| --- | --- |
| `limits.py` | `ErrorV2Error`, the shared error type. |
| `error_model.py` | Core 01 contracts: field, knowledge, severity, source, location, record, parse limits/coverage/report. |
| `error_parser.py` | Structured + text parsing, identity-preserving, limit-bounded. |
| `sqlstate_model.py` | Core 02 contracts: code, class, condition, knowledge, classification, report. |
| `sqlstate_catalog.py` | Verified offline catalog (PostgreSQL 17 errcodes). |
| `sqlstate_classifier.py` | Code -> condition/class/unknown. |
| `root_cause_model.py` | Core 03 contracts: hypothesis, evidence, state, limits, coverage, report. |
| `root_cause_catalog.py` | Rule data keyed by SQLSTATE. |
| `root_cause_engine.py` | Hypothesis construction, identity extraction, contradiction handling. |
| `correlation_model.py` | Core 04 contracts: target, fact, match, status, coverage, report. |
| `correlation_policy.py` | Code -> dimensions worth consulting; skip vs gap accounting. |
| `correlation_adapter.py` | Read facts from AST, graph, security, preflight, context reports. |
| `correlation_engine.py` | Correlate targets against supplied reports, per dimension. |
| `resolution_model.py` | Core 05 contracts: recommendation, prerequisite, risk, coverage, report. |
| `resolution_catalog.py` | 25 conditional rules across 8 families. |
| `resolution_engine.py` | Deterministic ordering, hypothesis linkage, no execution. |
| `evidence_model.py` | Core 06 contracts: dimension result, finding, coverage, report. |
| `evidence_validator.py` | Per-dimension consistency checks (pure functions). |
| `evidence_engine.py` | Validate evidence; run the six cores as one internal flow. |

## Shared budget

Every core charges one budget. Parsing is bounded by bytes, characters, lines
and fields; classification examines one code; root cause is bounded by rules,
hypotheses and evidence. No core restarts a budget the previous one used.

## Determinism

Sorted iteration, stable hypothesis identifiers (`rule#occurrence`), no
randomness, no clock in the output, no external calls. Identical input and
facts produce identical reports.

## What this engine refuses to do

- Execute SQL or a command found in an error's text.
- Connect to a database or claim its effective state.
- Invent a SQLSTATE, a field, an identity or a cause.
- Present a hypothesis as a confirmed root cause.
- Disable RLS, grant indiscriminate privileges, use SUPERUSER or expose
  service_role. Core 05's recommendations preserve least privilege.
- Emit an executable fix or claim a resolution. Core 05 recommends review.
- Merge per-dimension evidence into a single valid/invalid verdict.
