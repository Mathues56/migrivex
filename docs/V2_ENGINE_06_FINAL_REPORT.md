# MIGRIVEX V2 | ENGINE 06 | FINAL REPORT

Error Intelligence V2 — Cores 01-08 — Engine closed.

## Cores

```text
Core 01: Error Parsing          COMPLETE
Core 02: SQLSTATE Intelligence  COMPLETE
Core 03: Root Cause Analysis    COMPLETE
Core 04: Context Correlation    COMPLETE
Core 05: Resolution Intelligence COMPLETE
Core 06: Evidence Validation    COMPLETE
Core 07: Diagnostic Assembly    COMPLETE (this batch)
Core 08: Unified Integration    COMPLETE (this batch)
```

## Overall Engine 06 status: COMPLETE

## Directed audit (Batch 02 follow-up)

| Area | Result |
| --- | --- |
| SQLSTATE catalog | 261 conditions, 42 classes, unique codes, PostgreSQL 17 `errcodes.txt@REL_17_STABLE`. 26 specialized codes preserved. |
| Unique-bare fallback | Remains limited: only a bare identity, or a bare name that is unique in the fact map. Never assumes `public`; ambiguous keys do not resolve. |
| Sensitive minimization | A narrow duplicate-key redaction (`Key (c)=(v)` → `Key (c)=(<redacted>)`), now applied to **message, detail, hint and context** (previously DETAIL only). On by default. Not universal secret detection. |
| Real integration | `EvidenceEngine().run(...)` executes the six cores in order over real reports. Correlation admits facts that re-trigger a **single** bounded root-cause re-analysis. |
| Shared budget | Diagnostic budget is the outer envelope; each stage derives its own limit from it. No stage restarts the budget. |

### Defects found and fixed in this batch

1. **P1 — evidence lost in assembly.** `kept_evidence` was a set of
   `DiagnosticEvidence` objects while hypotheses cite id strings, so every
   hypothesis arrived with empty `evidence_ids` and any `supported_*` state was
   downgraded. Fixed: membership is checked against delivered ids, and a
   recommendation's symbolic evidence kinds (`"sqlstate"`,
   `"object_identity"`) are bound to the delivered ids of that kind.
2. **P1 — structural identity dropped from JSON.** `build_document` put
   `identity` at the top level (not a contract key), so schema, name, subobject
   and generation never reached the reader. Fixed: identity is nested in
   `error.identity` and validated.
3. **P1 — correlation facts never applied for structured input.** A structured
   `table`/`schema` has no identity in the message text, so the single
   re-analysis extracted no identity and the admitted AST fact was ignored.
   Fixed: re-analysis reads the qualified correlation targets.
4. **P1 — invalid SQLSTATE crashed the pipeline.** A 4-character code reached
   `ResolutionEngine` and raised. Fixed: an unresolved/invalid code stops after
   parsing and reports an honest gap.
5. **P2 — `output_bytes` always 0.** The contract advertised a field it never
   filled. Fixed: stamped to the real emitted size by fixed-point iteration.
6. **P2 — missing classification section.** `DIAGNOSTIC_SECTIONS` listed a
   `classification` section that was never emitted. Fixed.
7. **P2 — structured input not byte-bounded.** Fixed: structured payloads are
   bounded against `max_input_bytes`.
8. **P2 — MCP accepted malformed SQLSTATE.** `"!!!"` passed through. Fixed:
   the tool requires exactly five uppercase alphanumerics.

## Numbers (verified in this environment)

| Metric | Value |
| --- | --- |
| SQLSTATE coded conditions | 261 |
| SQLSTATE classes | 42 |
| Specialized conditions | 26 |
| Root cause rules | 30 |
| Resolution rules | 25 |
| Error V2 modules (excl. `__init__`) | 26 |
| JSON schema version | 1.0 |
| MCP tools registered | 12 (11 preserved + `diagnose_error_v2`) |
| New Batch 03 tests | 84 + 13 cross-engine = 97 |
| Total unit tests | 2060 |
| Selftests | 103 / 103 |
| MCP checks | 63 |
| Bandit | 0 High, 0 Medium, 8 Low (8 reviewed) |
| Ruff | clean |
| pip check | clean |

## Backward compatibility

`error_engine.py`, `classify`, `diagnose`, `migrivex diagnose`,
`diagnose_error`, `context_optimizer.optimize`, `inspect_context`,
`inspect_context_v3`, `inspect_security_v2`, `inspect_preflight_v2` and all
prior public contracts are unchanged. V1 and V2 coexist; nothing was silently
rerouted.

## Offline operation

No production dependencies added. No external AI API. No telemetry. Runs
without `tiktoken`.

## Verdict

Engine 06 is **COMPLETE**: eight cores implemented, integrated against real
reports, contract validated, CLI and MCP functional, evidence preserved, limits
applied, compatibility preserved, isolated install validated, no P0/P1 open.

This report does not claim a live-database root cause, a verified active
database state, or a resolution. It does not claim release publication.
