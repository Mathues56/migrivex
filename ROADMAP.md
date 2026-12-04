# Roadmap

Migrivex is an early-stage static analysis tool. This roadmap states intent,
not commitment. Items are added only when they can be validated.

## 0.1.0 — initial development release (current)

- [x] PostgreSQL AST engine
- [x] PostgreSQL AST V2: source location intelligence and structural coverage
- [x] Dependency graph
- [x] Context optimizer with character budget
- [x] SQLSTATE error intelligence
- [x] Security declaration review
- [x] Local investigation memory
- [x] Incremental cache with explicit schema versioning
- [x] Migration preflight (V1)
- [x] Migration preflight V2 (Engine 04, Cores 01–08): declared structural
      state, operation intelligence, impact, compatibility, integrity,
      lock/execution risk, security impact and consolidated risk &
      diagnostic intelligence with a shared analysis budget
- [x] Dependency Graph V2 (structural identity, impact, cycles)
- [x] Context Optimizer V3 (Engine 05, Cores 01–08): full static context
      pipeline, versioned JSON contract, CLI and MCP integration
- [x] Security Intelligence V2 (declared security review)
- [x] Error Intelligence V2 (Engine 06, Cores 01–08): error parsing, SQLSTATE
      catalog (261 conditions), root-cause hypotheses, context correlation,
      resolution intelligence, evidence validation, diagnostic assembly and
      the unified `diagnose` pipeline with a versioned JSON contract
- [x] Unified CLI (`migrivex`), including `preflight-v2`, `context-v3` and
      `diagnose-v2`
- [x] MCP server over stdio (twelve tools, including `inspect_preflight_v2`,
      `inspect_context_v3` and `diagnose_error_v2`)
- [x] Packaging: wheel and sdist, isolated install

## 0.2.0 — next

- [x] Developer Experience Phase 01 (installation intelligence):
      `doctor`, `info`, `init`, `cache`, `mcp-setup`
- [x] Developer CLI Phase 02: `migrivex config` and consumption of
      `migrivex.json` for `--project`/`--migrations`
- [x] Developer Experience Phase 03 (MCP Setup Intelligence):
      `mcp setup|status|doctor|tools`
- [x] Developer Experience Phase 04 (GitHub Action): `migrivex ci`,
      composite action, annotations, Job Summary and SARIF 2.1.0
- [x] Developer Experience Phase 05 (Real-world Evaluation): reproducible
      framework over pinned real datasets and synthetic scenarios
- [x] Developer Experience Phase 06 (Developer Documentation): four-area docs,
      documentation validator, v0.3.0 readiness review
- [ ] Release 0.2.0 preparation (version bump, release notes, publication)
- [ ] Independent external audit

## Next

- [ ] Codex integration validation (MCP client parity with Claude Code)
- [ ] Reproducible benchmark harness (tokens and latency) with published
      methodology and raw data
- [ ] Expanded construct coverage: domains, composite/range types, rules,
      publications, foreign tables, partitions.
- [ ] Column-level type and nullability model
- [ ] Migration ordering analysis (dependency-aware)

## Later

- [ ] Read-only schema diff between two migration states
- [ ] Optional pinned binary verification for the Docker executable
- [ ] Structured plugin surface for custom rules

## Explicitly out of scope

- Executing SQL or applying fixes to a database
- Storing credentials or connection strings
- Network access of any kind during analysis
