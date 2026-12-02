# Migrivex V2 Engine Inventory

Generated from source inspection on the current working tree. Counts are real, not estimated.

## Engines

| # | Engine | Modules | CLI | MCP tool(s) |
| --- | --- | --- | --- | --- |
| 1 | PostgreSQL AST V2 | 1 | `ast` | — |
| 2 | Dependency Graph V2 | 1 | `graph` | search_dependencies, inspect_impact, inspect_cycles |
| 3 | Security Intelligence V2 | 36 | `security` | inspect_security_v2 |
| 4 | Migration Preflight V2 | 45 | `preflight-v2` | inspect_preflight_v2 |
| 5 | Context Optimizer V3 | 48 | `context-v3` | inspect_context_v3 |
| 6 | Error Intelligence V2 | 26 | `diagnose-v2` | diagnose_error_v2 |

## Counts

- MCP tools registered: **12**
- CLI commands: **13**
- Unit tests: **2060**
- Selftests: **103**
- MCP checks: **63**
- Bandit: 0 High, 0 Medium, 8 Low (reviewed)
- New production dependencies: **0**

## Public APIs

- **PostgreSQL AST V2**: `extract`, `analyze`
- **Dependency Graph V2**: `build_structured_graph`, `impact_analysis`, `condensation`
- **Security Intelligence V2**: `security_review_v2`
- **Migration Preflight V2**: `MigrationPreflightEngine.analyze`, `preflight_v2`
- **Context Optimizer V3**: `ContextOptimizerV3.optimize_document`
- **Error Intelligence V2**: `ErrorIntelligenceV2.diagnose`, `diagnose`, `diagnose_document`

## Cross-engine tests

- `tests/test_v2_cross_engine_integration.py`

## Benchmarks

- `scripts/benchmark_error_intelligence_v2_integrated.py`
- `scripts/benchmark_migrivex_v2.py`

## Limitations

- static analysis only; no SQL executed
- no live-database verification
- no confirmed root cause or resolution
- no token savings claimed without a tokenizer
- 8 Low Bandit findings reviewed, not suppressed
