# Error Intelligence V1 vs V2 (code-based)

| Capability | V1 (`error_engine`) | V2 (Batch 01) |
| --- | --- | --- |
| Input | a SQLSTATE string | text, log line or structured object |
| SQLSTATE catalog | 20 hardcoded rules | 109 conditions, 42 classes (PostgreSQL 17) |
| Field parsing | none | 13 fields with per-field provenance |
| Position handling | none | validated, 1-based, character-counted |
| Identity extraction | none | quoted/qualified preserved |
| Root cause | one category + one investigation string | bounded hypotheses with evidence, contradiction, needs |
| Contradiction | none | contradicted_by_available_evidence |
| Confidence | "exact_code"/"class_only" | capability-only, no percentages |
| Unverified-cause guard | `root_cause_verified: false` | same, plus `hypotheses[].state` |

V1 is preserved unchanged and still serves `diagnose_error` / `migrivex
diagnose`. V2 does not modify V1's contract. V2 does not yet offer a CLI or MCP
tool; those belong to Core 08.
