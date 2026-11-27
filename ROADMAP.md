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
- [x] Migration preflight
- [x] Unified CLI (`migrivex`)
- [x] MCP server over stdio (six tools)
- [x] Packaging: wheel and sdist, isolated install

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
