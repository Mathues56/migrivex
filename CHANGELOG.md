# Changelog

All notable changes to this project are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This project uses [Semantic Versioning](https://semver.org/). Because 0.1.0
is the initial development release, the public API may still change.

## [Unreleased]

## [0.3.0] - 2026-12-16

### Added - Readable preflight output

- `migrivex preflight-v2 --format text` prints a terminal-friendly report:
  a verdict line, risks **grouped per statement** with the offending SQL,
  and analysis limits kept **separate** from real risks. `--format json`
  stays the default and the versioned JSON contract is unchanged.
- "Safer pattern" hints for common risky statements, shown under each
  one (`CREATE INDEX CONCURRENTLY`, `NOT VALID` + `VALIDATE CONSTRAINT`,
  nullable column + backfill + `SET NOT NULL`, expand / contract for
  `ALTER COLUMN TYPE`, `DROP INDEX CONCURRENTLY`, `lock_timeout`, and
  warnings for destructive `DROP ... CASCADE` and renames). Hints are
  advisory text only; they never change a finding or a severity.
- 28 new unit tests (2,499 in total).

### Changed - CLI

- `migrivex --help` lists every command with a one-line description;
  legacy `preflight` / `diagnose` are marked as such.
- Unknown commands suggest the closest match (`grph` -> "Did you mean
  'graph'?").
- `doctor` no longer appears twice in the command list.
- Piping to `head` (or any early-closing reader) no longer prints a
  `BrokenPipeError` traceback.
- Package version is now 0.3.0 (engine versions are unchanged at 0.2.0).
- Documentation validator: published release notes may state their own
  version; AGENTS.md now says twelve MCP tools.

### Changed — Apache-2.0 license and distribution compliance

- Adopted the **Apache License 2.0** (`LICENSE`, byte-identical to the official
  text). `pyproject.toml` now declares `license = "Apache-2.0"` and
  `license-files = ["LICENSE"]` (PEP 639); the classifier was added.
- Added `THIRD_PARTY_NOTICES.md` recording runtime and transitive dependency
  licenses. `pglast` is **GPL-3.0-or-later** and is a separately installed
  dependency, not vendored; the Supabase evaluation datasets are Apache-2.0 and
  not redistributed.
- READMEs, CONTRIBUTING and AGENTS updated to state the license and the
  third-party notices. Historical reports are unchanged.
- Distribution rights and pglast compatibility remain subject to confirmation
  by the copyright holder before publishing (see `docs/release/V030_READINESS.md`).

### Changed — Documentation consolidation (Developer Experience, Phase 06)

- New central documentation index `docs/README.md` organised into four areas:
  Getting Started, Integrations, Technical Reference, Trust & Engineering.
- New references derived from the real interfaces:
  `docs/reference/CLI.md`, `docs/reference/CONFIGURATION.md`,
  `docs/reference/MCP_TOOLS.md`, and `docs/engines/01..06` (one per engine,
  using plain engine names).
- New Getting Started guide (`docs/getting-started/FIRST_PROJECT.md`) and
  `docs/developer-experience/TROUBLESHOOTING.md`, both built from commands that
  were actually run.
- `INSTALLATION.md` now states plainly that Migrivex is not yet on PyPI and
  documents the wheel and source install paths; `CONTRIBUTING.md` reflects the
  real quality gate (2,313 tests) and project structure.
- `docs/evaluation/SUMMARY.md` (honest Phase 05 summary) and
  `docs/release/V030_READINESS.md` (v0.3.0 readiness).
- `scripts/check_docs.py`: a standard-library documentation validator (links,
  images, SVG XML, UTF-8, JSON examples, CLI coverage, version strings).
- No functionality added; version stays 0.2.0.

### Added — Real-world Evaluation Framework (Developer Experience, Phase 05)

- `evaluation/` package: a reproducible harness that measures the six engines
  and the CI Action against pinned, licensed datasets and synthetic scenarios.
  `python -m evaluation.run --checkout DIR` writes JSON, Markdown and CSV.
- Dataset registry with content-hash verification: five real Supabase examples
  (Apache-2.0) pinned to commit `9a27a15`, plus six synthetic Tier D scenarios.
  Real and synthetic results are separate populations, never aggregated.
- Independent ground truth with explicit statuses (`confirmed`, `partial`,
  `unverified`, `not-evaluable`); precision scored only against complete
  enumerations, `not applicable` distinct from `0.0`.
- Metrics (precision/recall/F1/coverage/evidence/determinism), a performance
  profiler (median/P95, `tracemalloc` peak, labelled as Python allocation),
  and a reproducibility validator.
- Per-engine runners (`ast`, `graph`, `security`, `preflight`, `context`,
  `error`) and a local CI Action evaluation (`remote: not-executed`).
- Result: 11/11 confirmed precision/recall evaluations at 1.0 on the real
  datasets; all five hash-verified; every engine ran without error.
- 30 tests in `tests/test_evaluation.py`; phases combine to 2,313 unit tests,
  103 selftests, 12 MCP tools unchanged.

### Added — GitHub Action (Developer Experience, Phase 04)

- `migrivex ci --base REV --head REV [--policy MODE] [--json]`: review the
  PostgreSQL migrations changed between two Git revisions. Static and offline;
  never executes SQL, never contacts a database, never runs the analyzed
  project's code.
- Change detection over added, modified, removed and renamed migrations, with
  controlled Git access (validated revisions, `shell=False`, no shell
  interpolation, bounded time and output) and explicit handling of incomplete
  (shallow) history.
- Policies `report-only` (default, conservative), `fail-on-high` and
  `fail-on-critical`, plus `--fail-on-incomplete`. Stable exit codes: `0`
  passed, `1` setup error, `2` policy violation, `3` partial, `4` usage error.
- `--format summary|sarif`, `--output FILE`, `--json-report FILE`,
  `--sarif FILE`, `--annotations` (workflow-command escaped, on stderr) and
  `--write-step-summary` (`$GITHUB_STEP_SUMMARY`).
- SARIF 2.1.0 export: real locations only, deterministic, provenance recorded;
  upload to Code Scanning is the workflow's optional choice.
- Composite `action.yml` (installs Migrivex from its own revision, never the
  analyzed project) with `analysis-status`, `policy-status`, `changed-files`,
  `finding-count`, `report-path` and `sarif-path` outputs.
- `.github/workflows/action-validation.yml` and the `src/sql_toolkit/ci/`
  package; 58 tests across `tests/test_ci_*.py`. Phases combine to 2,283 unit
  tests, 103 selftests, 12 MCP tools unchanged.

### Added — MCP Setup Intelligence (Developer Experience, Phase 03)

- `migrivex mcp setup --client <claude_code|codex|vscode>`: emit one client's
  STDIO config. A preview by default; `--write FILE` saves it only inside
  `--project`, never overwriting an existing file. `--executable absolute`
  resolves the real launch path for virtualenvs.
- `migrivex mcp status`: server availability, transport, protocol version,
  tool count and known config files. Server availability and client
  connection are reported separately; a config file is never taken as proof
  of a connection.
- `migrivex mcp doctor`: a bounded, controlled STDIO handshake
  (`initialize` + `tools/list`) with subprocess launch, thread-read stdout,
  line/capture caps, timeout and guaranteed shutdown. No shell, no SQL, no
  network, no config-derived commands.
- `migrivex mcp tools`: the tool catalog read from the live server registry
  (name, description, input schema, required arguments), never a parallel
  list.
- `developer/mcp_runtime.py` (registry + probe), `developer/mcp_commands.py`
  (handlers); `mcp_setup.py` gained client aliases, project target detection
  and executable resolution.
- 44 tests in `tests/test_developer_mcp.py`.
- Phases combine to 2,221 unit tests, 103 selftests, 12 MCP tools unchanged.

### Fixed — Phase 01/02/03 audit

- `mcp status` no longer raises a traceback when the project is missing, is not
  a directory, or has no resolvable migration directory; it reports
  `server_available: false` with a `reason` and a clean JSON document.
- `mcp setup --write` refuses a destination outside `--project` **before**
  creating any directory, so a refused traversal no longer leaves stray
  directories outside the project; containment is re-checked after creation.
- The `mcp` subcommands now refuse an invalid `migrivex.json` in the current
  directory (`{"reason": "invalid_config"}`), matching the engine commands,
  instead of silently ignoring it.
- 4 regression tests added (`tests/test_developer_mcp.py`); phases combine to
  2,225 unit tests.

### Added — Developer CLI (Phase 02)

- `migrivex config [--project DIR] [--json]`: shows and validates a
  project's `migrivex.json` — project kind, schema version, and whether each
  recorded migration directory still exists. Read-only: the file is never
  repaired or rewritten. Exit codes: `0` valid, `2` missing, `1` invalid.
- The CLI now **consumes** `migrivex.json`: engine commands (`project`,
  `ast`, `graph`, `index`, `inspect`, `diagnose`, `security`, `preflight`,
  `preflight-v2`, `context-v3`, `memory`) and `mcp` fill in `--project` from a
  config in the current directory, and a single recorded migration directory
  as `--migrations`. An explicit flag always wins; a present-but-invalid
  config stops the command. Injected values are announced on stderr so JSON on
  stdout stays clean.
- `developer/config_resolution.py`: config inspection, defaulting and a note
  builder; `ConfigReport` contract and `render_config`.
- 30 tests in `tests/test_developer_config.py`.
- Phases combined: 2,177 unit tests, 103 selftests, 12 MCP tools unchanged.

## [0.2.0] - 2026-12-02
Release notes: `docs/releases/v0.2.0.md`.

Migrivex 0.2.0 completes six integrated static engines. Everything below was
previously under `Unreleased` and is now part of this release.

Highlights:

- Six engines: PostgreSQL AST V2, Dependency Graph V2, Security Intelligence
  V2, Migration Preflight V2, Context Optimizer V3 and Error Intelligence V2.
- Error Intelligence V2 is complete (Cores 01–08): error parsing, a 261-
  condition PostgreSQL 17 SQLSTATE catalog, root-cause hypotheses, context
  correlation, resolution intelligence, evidence validation, diagnostic
  assembly, a versioned JSON contract (`1.0`), the `migrivex diagnose-v2`
  CLI and the `diagnose_error_v2` MCP tool.
- Twelve MCP tools, thirteen CLI commands, fully offline.
- 2,226 automated checks: 2,060 unit tests, 103 selftests and 63 MCP
  protocol checks.
- No new production dependencies.

### Added — Error Intelligence V2 (Engine 06, Cores 07–08) — Engine 06 complete

- `error_v2/diagnostic_model.py`, `diagnostic_catalog.py`: immutable
  diagnostic contracts and deterministic ordering data. No confidence
  percentage; hypotheses ordered by how much the engine could establish.
- `error_v2/diagnostic_assembly.py`: consolidates the six cores into one
  diagnosis. Enforces three invariants — every cited evidence id resolves, a
  dropped hypothesis takes its recommendations with it, and a support claim
  whose evidence was omitted is downgraded.
- `error_v2/diagnostic_contract.py`: versioned JSON contract (`1.0`) validated
  after serialization, with duplicate-key rejection, non-finite rejection and
  three bounded tiers (full / reduced / minimal).
- `error_v2/error_intelligence_engine.py`: `ErrorIntelligenceV2`, the unified
  pipeline over `EvidenceEngine().run(...)`. One bounded root-cause
  re-analysis when correlation admits facts; never a fixed-point loop.
- `error_v2/cli.py`, `error_v2/mcp_adapter.py`: `migrivex diagnose-v2` and the
  `diagnose_error_v2` MCP tool (twelfth tool). No path parameter; the error
  message is untrusted data.
- 84 `unittest` tests in `tests/test_error_v2_batch03.py` and 13 cross-engine
  tests in `tests/test_v2_cross_engine_integration.py`.
- `scripts/benchmark_error_intelligence_v2_integrated.py`: 22 declared
  scenarios through the unified pipeline.
- `scripts/benchmark_migrivex_v2.py`: consolidated six-engine benchmark.
- Docs: `docs/error-v2/{DIAGNOSTIC_ASSEMBLY_CORE,JSON_CONTRACT,CLI_AND_MCP,
  INTEGRATED_BENCHMARK,INVENTORY}.md`,
  `docs/V2_ENGINE_06_FINAL_REPORT.md`, and the consolidated
  `docs/V2_{FINAL_ENGINEERING_REPORT,ARCHITECTURE_OVERVIEW,INTEGRATION_REPORT,
  RELEASE_READINESS,ENGINE_INVENTORY}.*`.

### Fixed — Error Intelligence V2 (Engine 06, Cores 07–08)

- Diagnostic assembly lost every evidence link: membership was checked against
  evidence objects instead of delivered ids, so supported hypotheses were
  downgraded. Now checked by id, and specific evidence kinds
  (`sqlstate`, `object_identity`, …) are bound to delivered ids.
- The structural identity (schema, name, subobject, generation) was dropped
  from the JSON contract because it sat outside `error`. It is now nested in
  `error.identity` and validated.
- Correlation facts were not applied when the identity came from structured
  fields rather than message text. Re-analysis now reads the qualified
  correlation targets.
- A syntactically invalid SQLSTATE crashed the pipeline at the resolution
  stage; it now stops after parsing and reports an honest gap.
- `statistics.output_bytes` was always 0; it now equals the emitted byte size.
- The `classification` section promised by `DIAGNOSTIC_SECTIONS` was never
  emitted; it now is.
- Structured error input was not byte-bounded; it now is.
- `diagnose_error_v2` accepted a malformed SQLSTATE; it now requires exactly
  five uppercase alphanumerics.
- Duplicate-key value minimization now applies to message, detail, hint and
  context, not only detail.
- `scripts/check_bandit.py`: the reviewed `B603` line in `cli.py` moved with
  the new CLI commands; the pinned line was updated (the finding is unchanged
  and remains reviewed).

### Added — Error Intelligence V2 (Engine 06, Cores 01–03)

- `error_v2/error_model.py`: immutable contracts for error fields with
  per-field provenance (explicit / recognized / inferred / ambiguous /
  unknown / invalid), severity, source, validated location, record, parse
  limits, coverage and report.
- `error_v2/error_parser.py`: structured-object and text parsing. A SQLSTATE
  is recognized only from a structured field or a `SQLSTATE:` marker; a bare
  five-character token in prose is not a code. Positions are validated as
  1-based character indices. Text is data — no command in it is executed.
- `error_v2/sqlstate_catalog.py`: a verified offline catalog of 109
  conditions across 42 classes, transcribed from PostgreSQL 17
  `errcodes.txt` (`REL_17_STABLE`). 26 codes carry specialized root-cause
  support.
- `error_v2/sqlstate_classifier.py`: code → condition / class / unknown /
  extension / user-defined, with no invented classifications.
- `error_v2/root_cause_model.py`, `root_cause_catalog.py`,
  `root_cause_engine.py`: bounded hypotheses keyed by SQLSTATE, with
  evidence, contradictions, limitations and needed context. No percentage
  confidence; no confirmed root cause; no disabling of security controls.
- 60 `unittest` tests in `tests/test_error_v2.py`.
- `scripts/benchmark_error_intelligence_v2.py`: 12 scenarios with declared
  expectations, medians and traced memory.
- Docs: `docs/error-v2/{ARCHITECTURE,REFERENCE_RESEARCH,VERSION_COMPARISON,
  ERROR_PARSING_CORE,SQLSTATE_INTELLIGENCE_CORE,SQLSTATE_CATALOG,
  ROOT_CAUSE_CORE,BENCHMARK_METHODOLOGY,LIMITATIONS,ROADMAP,
  V2_ENGINE_06_BATCH_01_REPORT}.md`.

### Added - Error Intelligence V2 (Engine 06, Cores 04-06)

- Directed Batch 01 audit: the SQLSTATE catalog was completed from 109 to the
  full official PostgreSQL 17 set (261 conditions, 42 classes) from the same
  REL_17_STABLE source; specialized root-cause rules were not inflated (26
  codes). Identity resolution no longer matches by name similarity, and
  duplicate-key DETAIL values are minimized (opt-out flag).
- `error_v2/correlation_model.py`, `correlation_policy.py`,
  `correlation_adapter.py`, `correlation_engine.py`: correlate a reported
  error with optional AST V2, Dependency Graph V2, Security V2, Preflight V2
  and Context V3 reports, per dimension, with honest gap reporting.
- `error_v2/resolution_model.py`, `resolution_catalog.py`,
  `resolution_engine.py`: 25 conditional rules across 8 families; deterministic
  ordering; least privilege preserved; no executable fix and no automatic
  application.
- `error_v2/evidence_model.py`, `evidence_validator.py`, `evidence_engine.py`:
  per-dimension consistency validation and an internal six-core flow. No CLI
  or MCP tool in this batch.
- 39 tests in `tests/test_error_v2_batch02.py` (105 Error V2 tests total).
- `scripts/benchmark_error_correlation_v2.py`: 16 scenarios with declared
  expectations.
- Docs: `docs/error-v2/CONTEXT_CORRELATION_CORE.md`,
  `CORRELATION_POLICIES.md`, `RESOLUTION_INTELLIGENCE_CORE.md`,
  `RESOLUTION_CATALOG.md`, `EVIDENCE_VALIDATION_CORE.md`,
  `EVIDENCE_CONTRACT.md`, `V2_ENGINE_06_BATCH_02_REPORT.md`.

### Added — Context Optimizer V3 (Engine 05, Core 08) — Motor 05 complete

- `context_v3/assembly_model.py`: immutable contracts for request, options,
  limits, section, reference, metadata, coverage, statistics, decision,
  result and status.
- `context_v3/assembly_engine.py`: builds ordered sections from the core
  reports, verifies the assembly against them, and derives coverage judged
  by unmet mandatory requirements rather than a misleading boolean.
- `context_v3/context_contract.py`: versioned JSON contract (schema 1.0),
  validated after serialization; bounded serialization with structural
  reduction and a minimal valid document; an estimate is never labelled
  exact; a non-exact run cannot claim a verified token limit.
- `context_v3/context_engine.py`: `ContextOptimizerV3` orchestrating all
  eight cores over one shared budget, with optional cache warm-up, bounded
  recovery summary and `TOKENIZER_UNAVAILABLE` reported honestly.
- `context_v3/cli.py` and `context_v3_cli.py`: `migrivex context-v3` command
  (project, query, token budget, output bytes, count mode, cache, optional
  Security/Preflight sections).
- `inspect_context_v3` MCP tool added to the ten existing tools (eleven
  total); the returned context is treated as data, never instructions.
- 29 `unittest` tests in `tests/test_context_v3_assembly.py` and 7 new MCP
  stdio checks (54 total).
- `scripts/benchmark_context_optimizer_v3.py`: integrated benchmark across
  six declared-ground-truth fixtures, cold/warm equivalence, medians and
  spread, honest baseline-vs-assembled byte reporting.
- Docs: `CONTEXT_ASSEMBLY_CORE.md`, `JSON_CONTRACT.md`, `CLI_AND_MCP.md`,
  `INTEGRATED_BENCHMARK.md`, `INVENTORY.json`,
  `V2_ENGINE_05_FINAL_REPORT.md`; updates to ARCHITECTURE, ROADMAP,
  VERSION_COMPARISON, BENCHMARK_METHODOLOGY and LIMITATIONS.

### Added — Context Optimizer V3 (Engine 05, Core 07)

- `context_v3/cache_model.py`: immutable contracts for cache key, namespace,
  entry, fingerprint, dependency, status, decision, limits, statistics,
  coverage and report. A write decision carries `operation="write"` so it is
  never counted as a lookup hit.
- `context_v3/cache_identity.py`: canonical sha256 fingerprinting with
  migration order preserved and content digests, never timestamps; key
  builder with a 32-level depth guard and a byte ceiling.
- `context_v3/cache_store.py`: one JSON record per key, temp-file atomic
  write with `os.replace`, defensive structural validation on read
  (corrupted / incompatible / unavailable), and bounded, deterministic
  eviction.
- `context_v3/cache_invalidation.py`: a declared upstream graph for each
  layer; `HIT` / `INVALIDATED` / `STALE` dependency validation that never
  treats "cannot prove" as "valid".
- `context_v3/retrieval_model.py`, `retrieval_index.py`, `retrieval_engine.py`:
  exact-identity retrieval over an admitted snapshot, deterministic order,
  ambiguity detection, pagination and stale-cursor refusal.
- `context_v3/cache_engine.py`: layer lookups, `cached_structural`
  integration that reuses Motor 01 without rebuilding it, and statistics
  aggregation where only lookups count toward the hit rate.
- 59 `unittest` tests in `tests/test_context_v3_cache_retrieval.py`, including
  cold/warm semantic equivalence and real ranking equality.
- `scripts/benchmark_cache_retrieval_v3.py`: 13 scenarios, medians and
  spreads, hit rate with its denominator, reconstructions avoided, and a
  cold/warm equivalence assertion.
- `docs/context-v3/CACHE_RETRIEVAL_CORE.md`, `CACHE_CONTRACT.md`,
  `INVALIDATION_POLICIES.md`, `RETRIEVAL_CONTRACT.md`,
  `V2_ENGINE_05_CORE_07_REPORT.md`, plus updates to ARCHITECTURE, ROADMAP,
  REFERENCE_RESEARCH, BENCHMARK_METHODOLOGY and LIMITATIONS.

### Added — Context Optimizer V3 (Engine 05, Core 06)

- `context_v3/evidence_model.py`: immutable contracts for evidence knowledge,
  requirement status, coverage state, pipeline stage and twelve loss kinds,
  each mapped to exactly one stage, plus record, source, requirement, loss,
  conflict, validation, coverage, limits and report.
- `context_v3/evidence_registry.py`: builds records from Core 04 units and
  deduplicates on the full evidence key including the engine. A record with
  no usable position is never created.
- `context_v3/provenance_tracker.py`: observes which identities reached each
  stage and reports the stage one disappeared after.
- `context_v3/evidence_validator.py`: verifies a requirement against the
  `(kind, attribute)` fact it is about. A category link alone is
  `UNSATISFIED`; a category the model cannot verify is `UNSUPPORTED`.
- `context_v3/loss_analyzer.py`: per-stage loss attribution, mandatory
  evidence losses and source losses.
- `context_v3/evidence_engine.py`: `EvidenceEngine.audit` with twelve
  coverage dimensions reported separately, conflict detection,
  reference validation and pooled-safe metrics.
- Directed Core 05 audit fixes: group atomicity is now actually wired in
  (`build_groups` includes the parent table, selection and verification both
  honour the group); requirement satisfaction is verified against facts
  rather than category links; and post-recount decisions never count an
  omitted unit as selected.
- Defect corrected in conflict detection: set-valued attributes (several
  roles on one policy, several foreign keys on one table) are no longer
  reported as conflicts — a multi-role policy previously raised one and
  crashed the audit. Conflicts are now restricted to single-valued
  attributes, and an `EvidenceConflict` requires two values, not two origins,
  so a single-engine conflict is representable without inventing provenance.
- 43 `unittest` tests in `tests/test_context_v3_evidence.py`, plus the
  set-valued regression in `tests/test_context_v3_compression.py`.
- `scripts/benchmark_evidence_preservation_v3.py`: twelve scenarios, each
  declaring its introduced omission and checking detection of it, with
  invariant checks and pooled retention metrics kept separate from detection.
- `docs/context-v3/EVIDENCE_PRESERVATION_CORE.md`, `PROVENANCE_CONTRACT.md`,
  `REQUIREMENT_VERIFICATION.md`, `V2_ENGINE_05_CORE_06_REPORT.md`, plus
  updates to ARCHITECTURE, ROADMAP, BENCHMARK_METHODOLOGY and LIMITATIONS.

### Added — Context Optimizer V3 (Engine 05, Core 05)

- `context_v3/token_model.py`: immutable contracts for token counts,
  tokenizer capabilities and profiles, context budget and reservations,
  allocations, decisions, coverage and the report.
- `context_v3/token_counter.py`: a consumer-supplied exact counter, a
  dependency-free local estimator with a documented spread, and an optional
  `tiktoken` adapter that is never required and never downloads inside the
  count path. A failure is `UNAVAILABLE`, never zero.
- `context_v3/budget_allocator.py`: priority-first reservation and
  intent-weighted category allocation.
- `context_v3/budget_selector.py`: greedy, group-aware, adaptive selection;
  mandatory units are never downgraded.
- `context_v3/budget_verifier.py`: final re-measurement against bytes and
  tokens, dropping whole optional units within a bounded recount loop.
- `context_v3/token_budget_engine.py`: `TokenBudgetEngine.budget` with three
  policies (`STRICT_EXACT`, `ESTIMATED_WITH_MARGIN`, `BYTE_LIMIT_ONLY`), full
  decision and omission reporting.
- Directed Core 04 audit fix: the UTF-8 output truncation no longer cuts a
  fact, identifier or evidence line. The engine admits whole units atomically
  (`compression_rules.admit_by_bytes`) and records each omitted unit as a
  `truncated_by_limit` loss. AST records are also attached only when unique on
  both the graph and the AST side, so two schemas sharing a name are never
  guessed.
- 58 `unittest` tests in `tests/test_context_v3_token_budget.py` and the
  directed-audit regressions in `tests/test_context_v3_compression.py`.
- `scripts/benchmark_token_budget_v3.py`: six scenarios across six window
  sizes, estimated and exact-test counting.
- `docs/context-v3/TOKEN_BUDGET_CORE.md`, `TOKEN_COUNTING_CONTRACT.md`,
  `BUDGET_POLICIES.md`, `V2_ENGINE_05_CORE_05_REPORT.md`, plus updates to
  ARCHITECTURE, ROADMAP, BENCHMARK_METHODOLOGY, REFERENCE_RESEARCH and
  LIMITATIONS.

### Added — Context Optimizer V3 (Engine 05, Core 04)

- `context_v3/compression_model.py`: immutable contracts for semantic facts,
  compression identities, evidence, units, decisions, losses, limits,
  coverage and the report.
- `context_v3/structural_normalizer.py`: turns AST V2 records, Motor 02 edge
  evidence and Preflight's declared column state into facts, without
  deriving any new fact.
- `context_v3/semantic_deduplicator.py`: cross-engine deduplication by
  structural identity, fact key and origin, preserving every provenance.
- `context_v3/representation_catalog.py`: the four representation modes and
  the full-rendering byte baseline.
- `context_v3/compression_rules.py`: protection, mode selection, dedup
  outcomes and byte-bounded truncation.
- `context_v3/compression_engine.py`: `CompressionEngine.compress` with one
  shared budget, loss accounting, coverage and metrics.
- Fixed the Core 03 RLS evidence gap: `build_corpus` now feeds each migration
  file through one shared Motor 02 collector, so edge evidence names the real
  file, and merges an unqualified AST record's evidence into the qualified
  graph record instead of discarding it. A policy now carries evidence.
- Graph coverage is propagated: undescribable graph nodes are reported as
  `undescribed_relation_omitted` and a partial graph as `graph_partial:<file>`.
- 61 `unittest` tests in `tests/test_context_v3_compression.py`.
- `scripts/benchmark_semantic_compression_v3.py`: twelve scenarios, four
  strategies, bytes, recall and cost.
- `docs/context-v3/SEMANTIC_COMPRESSION_CORE.md`,
  `COMPRESSION_CONTRACT.md`, `V2_ENGINE_05_CORE_04_REPORT.md`, plus updates to
  ARCHITECTURE, ROADMAP, BENCHMARK_METHODOLOGY and LIMITATIONS.

### Added — Context Optimizer V3 (Engine 05, Core 03)

- `context_v3/context_graph_model.py`: immutable contracts for seeds,
  expansion direction and policy, relationships, paths, expanded units,
  limits, coverage and the report.
- `context_v3/context_graph_adapter.py`: the only Motor 02 touchpoint —
  explicit identity mapping, relation catalogue, `bounded_walk` and
  `reconstruct_path` reuse, edge-to-relationship conversion.
- `context_v3/expansion_policy.py`: data-only expansion policies per intent,
  merged conservatively (union of relations and directions, smallest depth).
- `context_v3/context_graph_engine.py`: `ContextGraphEngine.expand` with
  intent-aware seeding, one shared budget, cycle and diamond handling,
  mandatory-context preservation and honest truncation reporting.
- `RelevanceReport.graph`: Core 02 keeps the graph it ranked, so Core 03
  reuses it instead of rebuilding.
- Core 02 directed-audit fixes: mandatory units can no longer exceed
  `max_results` (the excess is reported as
  `resources.mandatory_context_unfulfilled` and the requirement stays unmet);
  an implicit-schema graph node no longer crashes corpus construction;
  PageRank charges every physical edge and reports inspected nodes separately
  from aggregated relations; the edge budget no longer turns an uninspected
  node into a false dangling one.
- 67 `unittest` tests across `tests/test_context_v3_context_graph.py` and the
  directed-audit regressions in `tests/test_context_v3_relevance.py`.
- `scripts/benchmark_context_graph_v3.py`: five strategies, Precision@K,
  Recall@K, MRR, NDCG@K, evidence recall and cost on four synthetic datasets.
- `docs/context-v3/CONTEXT_GRAPH_CORE.md`, `EXPANSION_POLICIES.md`,
  `V2_ENGINE_05_CORE_03_REPORT.md`, plus updates to ARCHITECTURE, ROADMAP,
  BENCHMARK_METHODOLOGY and LIMITATIONS.

### Added — Context Optimizer V3 (Engine 05, Core 02)

- `context_v3/relevance_model.py`: immutable contracts for context units,
  ranking signals, ranked units, limits, coverage and the report.
- `context_v3/relevance_corpus.py`: candidate construction from Motor 01
  (`postgres_ast.extract`) and Motor 02 (`dependency_graph_v2`), with
  requirement links by category and generation-aware deduplication.
- `context_v3/exact_ranker.py`: structural identity matching (schema, quoted
  spelling, column identity; ambiguous names kept as alternatives).
- `context_v3/lexical_ranker.py`: BM25 with Robertson/Sparck-Jones IDF,
  `k1 = 1.2`, `b = 0.75`, validated parameters and a bounded inverted index.
- `context_v3/graph_ranker.py`: personalized PageRank by power iteration over
  the existing Dependency Graph V2 (no NetworkX), with explicit direction,
  folded parallel edges, dangling-node redistribution and honest convergence
  reporting.
- `context_v3/rank_fusion.py`: reciprocal rank fusion (k = 60) over positions
  only, with duplicate, count and work validation.
- `context_v3/relevance_engine.py`: `RelevanceEngine.rank(task, migrations)`
  running exact -> BM25 -> PageRank -> RRF under one shared budget, with
  mandatory-context preservation, unmet-requirement reporting and a full
  explanation per ranked unit.
- 73 `unittest` tests in `tests/test_context_v3_relevance.py`, including
  hand-computed BM25 and RRF values and hand-derived PageRank properties.
- `scripts/benchmark_relevance_v3.py`: four synthetic datasets with
  pre-declared relevant sets; Precision@K, Recall@K, MRR and NDCG@K per
  strategy, plus time, memory, edges, iterations, convergence and truncations.
- `docs/context-v3/RELEVANCE_RANKING_CORE.md` and `RANKING_ALGORITHMS.md`;
  updated ARCHITECTURE, REFERENCE_RESEARCH, BENCHMARK_METHODOLOGY,
  LIMITATIONS and ROADMAP.
- The Context Optimizer V2 contract is untouched; `optimize` and its consumers
  still work, and a test asserts both.

### Added — Context Optimizer V3 (Engine 05, Core 01)

- `context_v3/` package with seven modules: `limits.py`, `task_model.py`,
  `task_catalog.py`, `task_parser.py`, `task_classifier.py`, `task_engine.py`
  and `__init__.py`.
- `TaskIntelligenceEngine.analyze(request, *, context=None, limits=None)`
  classifies a free-text or structured request into intents, targets,
  required context categories, ambiguities and a coverage statement, without
  an AI API, embeddings or a language model.
- 14 declared intents (12 catalogue-reachable plus `GENERAL_QUERY` and
  `UNKNOWN`), English and Portuguese phrase catalogues, quoted/case-sensitive
  identifier handling, explicit schema tracking (never assumed), stable
  requirement identifiers with `MANDATORY`/`SUPPORTING`/`OPTIONAL`/`UNKNOWN`
  priorities, and explicit ambiguity reporting.
- Input security: bounded tokenizer (16 384 characters / 65 536 bytes),
  control-character rejection, embedded SQL confirmed by `pglast` and treated
  as data, instruction-like text reported and unable to change the result.
- The existing Context Optimizer V2 (`context_optimizer.optimize`) is
  unchanged; its CLI command, MCP tool and `error_engine` consumer still work.
- 84 `unittest` tests in `tests/test_context_v3_task_intelligence.py`.
- `scripts/benchmark_task_intelligence_v3.py`: ten classification scenarios
  with measured intent/target/requirement counts, truncation reasons and
  determinism.
- `docs/context-v3/`: `ARCHITECTURE.md`, `REFERENCE_RESEARCH.md`,
  `VERSION_COMPARISON.md`, `TASK_INTELLIGENCE_CORE.md`,
  `BENCHMARK_METHODOLOGY.md`, `ROADMAP.md`, `LIMITATIONS.md`.

### Added — Migration Preflight V2 (Engine 04, Core 08)

- `preflight_v2/risk_model.py`: consolidated diagnostic contracts
  (`RiskSeverity`, `RiskConfidence`, `RiskDimension`, `RiskEvidence`,
  `RiskFinding`, `RiskRecommendation`, `DiagnosticSource`,
  `DiagnosticCoverage`, `DiagnosticLimits`, `PreflightResult`). Severity is
  independent of confidence; the aggregate is the highest observed severity,
  never a sum or a score.
- `preflight_v2/risk_catalog.py`: 37 deterministic `PREFLIGHT-*` rules in
  ten families, each naming the upstream rules it consolidates.
- `preflight_v2/risk_classifier.py`: deterministic consolidation of the
  seven core reports into catalogued findings. CRITICAL is reserved for a
  data-destroying rule with direct evidence about a declared object.
- `preflight_v2/diagnostic_collector.py`: structural-identity deduplication
  that never merges different objects, and an explicit per-domain coverage
  contract.
- `preflight_v2/diagnostic_contract.py`: validator for the serialized
  response (envelope, enumerations, identifiers, evidence, counts, coverage
  consistency, mandatory false flags).
- `preflight_v2/diagnostic_serialization.py`: bounded deterministic JSON
  with explicit truncation, a metadata-only error path, and a determinism
  signature.
- `preflight_v2/preflight_engine.py`: `MigrationPreflightEngine.analyze`
  runs the eight cores in order over one historical snapshot and one
  isolated candidate, with one shared admission ledger that clamps each
  core's limits and charges repeated work explicitly.
- CLI: `migrivex preflight-v2 --project . --candidate migration.sql`
  (the V1 `migrivex preflight` is unchanged), with documented exit codes.
- MCP: one new tool, `inspect_preflight_v2`, bound to the authorized
  project, with symlink/traversal/out-of-directory rejection. Ten tools
  total.
- 128 new `unittest` tests: `test_preflight_v2_diagnostics.py`,
  `test_preflight_v2_orchestration.py`, `test_preflight_v2_limits.py` and
  `test_preflight_v2_cli_mcp.py`.
- `scripts/benchmark_preflight_v2.py`: ten measured scenarios (small and
  medium projects, many migrations, dependencies, constraints, policies,
  candidate operations, incomplete history, budget pressure and large
  responses).
- `docs/preflight-v2/RISK_DIAGNOSTIC_CORE.md`, `JSON_CONTRACT.md`,
  `CLI_AND_MCP.md`, `LIMITATIONS.md` and `INVENTORY.json`.

### Added — Dependency Graph V2
- `dependency_graph_v2.py`: structural identity, conservative resolution,
  typed relationships (including `foreign_key_column`), multi-relationship
  graph with forward/reverse adjacency, bounded BFS, bidirectional shortest
  paths, iterative Kosaraju SCCs, condensation, dependency-first
  topological ordering and impact analysis.
- 10 new structural engine selftests (`migrivex selftest` is now 103).
- 71 `unittest` tests in `tests/test_dependency_graph_v2.py`.
- Two MCP tools: `inspect_impact` and `inspect_cycles` (the original six
  are unchanged).
- CLI subcommands: `structure`, `topology`, `cycles`, `impact`, `path`.
- `docs/architecture/dependency-graph-v2.md` and a reproducible benchmark
  script (`scripts/benchmark_graph_v2.py`).
- Cache signature now includes `dependency_graph_v2.py`, invalidating
  stale analysis.

### Hardening — independent audit remediation
- C01 Isolated declared objects are preserved: `DependencyGraph` accepts a
  `declared` node set and tracks `isolated_nodes`.
- C02 No automatic `resolved_static`: cross-object references stay
  `ambiguous`/`unresolved`/`external_candidate` unless the resolver
  proves them; only intrinsic relations auto-resolve.
- C03 CTE names are never treated as persistent tables; recorded as
  `unsupported: cte_reference`.
- C04 Overloaded routines get distinct identities via
  `ObjectIdentity.signature` (`()` for zero-arg, `None` for unknown).
- C05 `impact_analysis` filters by category/status and reports structural,
  potential, unresolved and state associations separately, with
  direct/indirect/path limits.
- C06 `RENAME`, `SET SCHEMA`, `ATTACH/DETACH PARTITION` and typed `DROP`
  (never `DROP VIEW` as `DROP TABLE`) are recorded.
- C07 Collector uses a hash index (linear insertion) and freezes evidence
  at snapshot; Resolver is cached.
- C08 Resource limits (files, bytes, edges, evidence, declarations) are
  enforced during collection and truncation reasons propagate to callers.
- C09 MCP tools are exercised with real stdio calls (24 checks);
  condensation and groups are bounded; `coverage_complete` is propagated.
- 60 regression tests in `tests/test_graph_hardening.py`.

### Hardening — second independent audit (H01-H09)
- H01 View/matview references resolve across table/view/matview and use the
  resolved identity's real kind.
- H02 CTE visibility is scope-aware; an inner CTE never hides an outer
  persistent relation.
- H03 Declaration/edge/evidence/byte/file limits are checked before
  mutation, bounding the registry itself.
- H04 Edges and evidence are added atomically; no edge exists with empty
  evidence (`all(edge.evidence ...)` holds).
- H05 Impact projections are restricted to the reachable set; a
  disconnected component can never leak into any bucket.
- H06 Historical identities track generations; a reference to a
  drop-then-recreate name is downgraded to `ambiguous`.
- H07 Completeness is explicit in three dimensions (construction,
  investigation, presentation) and `complete` never coexists with
  `truncated`.
- H08 Query identity matching honours quoted identifiers and no longer
  auto-picks a table on ambiguity.
- H09 Impact traversal filters edges on demand (no whole-graph rebuild per
  query): ~80x faster repeated queries at depth 3.
- 29 additional regression tests (89 hardening tests total).

### Hardening — release blockers (F01-F08)
- F01 Byte budget checks the remaining allowance before reading each file.
- F02 `limit_edges` is folded into the collector's edge budget before
  extraction; surplus edges are never materialized.
- F03 Category buckets report `potential_limit`/`unresolved_limit`/
  `state_limit` explicitly (no silent cap).
- F04 Direct-dependents scanning shares the investigation's edge budget.
- F05 MCP responses are bounded by serialized UTF-8 size, with a checked
  fallback.
- F06 Condensation reports component/edge totals and omits edges whose
  endpoints are not represented.
- F07 File accounting separates attempted/scanned/failed/skipped; the file
  budget counts attempts.
- F08 `resolve_query` returns resolved/ambiguous/unknown_target/unsupported/
  invalid with candidates; `_match_identity` remains as a wrapper.
- 24 additional regression tests (113 hardening tests total).

### Added — Engine 04, Migration State Core
- `preflight_v2/` package: immutable historical structural state
  reconstruction from migration text only.
- `model.py`: frozen `ObjectIdentity` (with generations and quoted names),
  `SchemaState`, `TableState`, `ColumnState`, `TypeReference`,
  `StructuralTransition`, `StructuralEvidence`, `CoverageState`,
  `MigrationStateReport`.
- `transitions.py`: append-only registry; each operation reserves resources
  atomically and returns a new immutable state; dropped objects stay in
  history with `active=False`.
- `ast_adapter.py`: conservative pglast interpreter for `CREATE SCHEMA`,
  `CREATE TABLE`, `DROP TABLE`, `ADD/DROP COLUMN`, `RENAME COLUMN`,
  `ALTER COLUMN TYPE`, `SET/DROP NOT NULL`, `SET/DROP DEFAULT`, and a
  multi-action `ALTER` subset. Everything else is unsupported and marks the
  affected domain unknown.
- `migration_state.py`: orchestrator that folds a history and replays a
  candidate on an isolated copy; `candidate_isolated` is reported only after
  the historical snapshot is verified untouched.
- `schema_state.py`: read-only inspection helpers.
- 31 tests in `tests/test_preflight_v2_migration_state.py`.
- `docs/preflight-v2/ARCHITECTURE.md` and `MIGRATION_STATE_CORE.md`.

### Added — Engine 04, Operation Intelligence Core
- `preflight_v2/operation_model.py`: immutable operation contracts with
  non-exclusive categories, knowledge level, declared transaction context,
  version context, and explicit separation of declared changes, potential
  effects, unknowns and unrecognized operations.
- `preflight_v2/operation_catalog.py`: centralized, immutable catalog of
  structural, data-manipulation, constraint, index, security, transaction
  and maintenance operations, with PostgreSQL-version notes.
- `preflight_v2/operation_classifier.py`: conservative AST classifier for
  the registered families; `CONCURRENTLY` and `NOT VALID` are recognized
  through their flags; unqualified targets are preserved, never resolved.
- `preflight_v2/operation_rules.py`: initial semantic signals (removal,
  UPDATE/DELETE without WHERE, TRUNCATE, type change, rename, nullability,
  defaults, constraints, indexes, security, transaction incompatibility,
  conditional operations) with **no** severity.
- `preflight_v2/operation_engine.py`: orchestrates classification across an
  ordered migration set, tracks declared transaction context, applies
  version-gated notes only when the server version is known, and enriches
  `ALTER COLUMN TYPE` with the Core 01 previous declared type without
  inventing one; `annotation_for_type_change` exposes the structured view.
- 53 tests in `tests/test_preflight_v2_operations.py`.
- `docs/preflight-v2/OPERATION_INTELLIGENCE_CORE.md`.

### Added — Engine 04, Impact Analysis Core
- `preflight_v2/impact_model.py`: immutable `ImpactKind`,
  `ImpactKnowledge`, `ImpactLevel`, `ImpactEvidence`, `ImpactRelationship`,
  `ImpactPath`, `ImpactCoverage`, `ImpactLimits`, `OperationImpact`,
  `ImpactReport`. Declared dependency is never presented as proven failure.
- `preflight_v2/impact_adapter.py`: thin adapter using only the public
  Dependency Graph V2 surface (`nodes`, `edges`, `adjacency`,
  `bounded_walk`, `reconstruct_path`). Intrinsic structure (a table's own
  columns/indexes) is excluded from external dependents.
- `preflight_v2/impact_rules.py`: operation -> investigation intent;
  target parsing that never assumes a schema.
- `preflight_v2/impact_engine.py`: correlates candidate operations with the
  graph; direct and transitive dependents, paths, CASCADE/RESTRICT intent,
  one shared budget across all operations, propagated truncation reasons.
- Column-level precision only for genuine column edges (`index_column`,
  `foreign_key_column`); views and `SELECT *` stay table-level.
- 31 tests in `tests/test_preflight_v2_impact.py` (real graph fixtures).
- `scripts/benchmark_impact_v2.py`; `docs/preflight-v2/IMPACT_ANALYSIS_CORE.md`.

### Added — Engine 04, Compatibility Core
- `preflight_v2/compatibility_model.py`: immutable multi-dimensional
  contracts (`CompatibilityDimension`, `CompatibilityStatus`,
  `CompatibilityKnowledge`, `TypeCompatibility`, `CompatibilityFinding`,
  `CompatibilityLimits`, `CompatibilityCoverage`, `CompatibilityReport`).
  No single global boolean; no severity.
- `preflight_v2/type_compatibility.py`: conservative declared-type
  comparison for integers, numerics, text, uuid, temporal, boolean, json,
  jsonb, bytea; modifiers and arrays; user-defined types are `UNSUPPORTED`.
  Alias resolution from a documented table only; a missing modifier is
  `UNKNOWN`, not unlimited.
- `preflight_v2/compatibility_catalog.py`: 20 deterministic rules with stable
  `COMP-*` identifiers, dimension, conditions, limitations and reference.
- `preflight_v2/compatibility_rules.py`: type, structural, nullability,
  default, object, dependency and external-contract findings; USING clause
  recorded but never evaluated.
- `preflight_v2/compatibility_engine.py`: sequential per-operation state
  (working copy, snapshot preserved), Core 01/02/03 reuse, shared budget.
- `OperationRecord` gains `declared_type` and `explicit_conversion`
  (minimal, documented Core 02 extension) to expose the target type and the
  presence of a `USING` clause.
- 47 tests in `tests/test_preflight_v2_compatibility.py`.
- `docs/preflight-v2/COMPATIBILITY_CORE.md`.

### Added — Engine 04, Lock & Execution Risk Core
- `preflight_v2/lock_model.py`: immutable `LockMode`, `LockScope`,
  `LockKnowledge`, `LockRequirement`, `LockConflict`, `RewriteRequirement`,
  `ScanRequirement`, `ExecutionRiskSignal`, `LockLimits`, `LockCoverage`,
  `OperationLockAnalysis`, `LockReport`. No observed locks, no durations,
  no severity.
- `preflight_v2/lock_matrix.py`: the documented 8x8 PostgreSQL table-lock
  conflict matrix, validated for symmetry and per-mode counts
  (1/3/5/6/5/7/7/8). Row/advisory locks are rejected by the table matrix.
- `preflight_v2/lock_catalog.py`: 27 deterministic `LOCK-*`/`REWRITE-*`/
  `SCAN-*`/`TIMEOUT-*`/`EXECUTION-*` rules with version gates and official
  references.
- `preflight_v2/lock_rules.py`: operation → documented table lock modes,
  including the referenced table of a foreign key and explicit `LOCK TABLE`.
- `preflight_v2/rewrite_analysis.py`: rewrite (VACUUM FULL, ADD COLUMN with
  default by version, ALTER TYPE possible, DROP COLUMN no) and scan status
  (SET NOT NULL by version, ADD/VALIDATE CONSTRAINT, NOT VALID, CREATE INDEX).
- `preflight_v2/execution_risk.py`: declared timeout recognition with unit
  parsing; CONCURRENTLY transaction incompatibility.
- `preflight_v2/lock_engine.py`: orchestration with a single shared budget.
- Core 02 minimal extension: new `LOCK_TABLE` and `SET_CONFIG` kinds, plus
  `related_targets` and `flags` on `OperationRecord` (referenced FK table,
  CONCURRENTLY, NOT VALID, VACUUM FULL, declared lock mode, session/local).
- 41 tests in `tests/test_preflight_v2_lock.py`.
- `scripts/benchmark_lock_v2.py`,
  `docs/preflight-v2/LOCK_EXECUTION_RISK_CORE.md` and `LOCK_MATRIX.md`.

### Added — Engine 04, Integrity Core (Core 05)
- `preflight_v2/integrity_model.py`: immutable `ConstraintKind`,
  `ValidationState`, `IntegrityEvidence`, `ConstraintState` (identity, kind,
  schema, table, columns, referenced schema/table/columns, validation,
  deferrability, match type, ON DELETE/UPDATE, generation), `IndexState`,
  `IntegrityFinding`, `IntegrityLimits`, `IntegrityCoverage`,
  `IntegrityReport`. Declared state only; no live catalog, no row data.
- `preflight_v2/constraint_registry.py`: append-only constraint and index
  registries with atomic reservations and generations; unnamed
  constraints/indexes never invent a PostgreSQL-generated name.
- `preflight_v2/integrity_catalog.py`: 26 deterministic `INT-*` rules with
  conditions, dimension, limitations and reference; no severity.
- `preflight_v2/integrity_engine.py`: declared constraint/index ingestion
  (CREATE TABLE inline and table-level, ADD/DROP/VALIDATE CONSTRAINT,
  CREATE [UNIQUE] INDEX [CONCURRENTLY], DROP INDEX/TABLE), foreign-key
  target resolution (omitted referenced columns only via an unambiguous
  primary key; never assumes `public`; never asserts orphan rows) and
  declared-type compatibility through Core 04's parser.
- 45 tests in `tests/test_preflight_v2_integrity.py`.
- `docs/preflight-v2/INTEGRITY_CORE.md`.

### Added — Engine 04, Security Impact Core (Core 07)
- `preflight_v2/security_impact_model.py`: immutable
  `SecurityImpactDirection` (`POTENTIAL_WEAKENING`,
  `POTENTIAL_STRENGTHENING`, `SECURITY_CONTRACT_CHANGED`,
  `REVIEW_REQUIRED`, `UNKNOWN`), `SecurityImpactComparison` (the five
  documented categories), `SecurityImpactKnowledge`,
  `SecurityImpactEvidence` (origin, Motor 03 rule/source, generation),
  `SecurityImpactFinding` (no consolidated severity; Motor 03 severity as
  metadata only), `SecurityImpactLimits`, `SecuritySnapshotSummary`,
  `SecurityImpactCoverage` and `SecurityImpactReport` (its payload always
  reports SQL/database/effective-permission/tenant-isolation flags as
  `False`).
- `preflight_v2/security_impact_adapter.py`: bounded, isolated Motor 03
  snapshots (the historical history and the history plus the candidate)
  through `SecurityValidationEngine`, with Motor 03's reported work charged
  into one shared Core 07 budget instead of a silent second budget.
- `preflight_v2/security_impact_catalog.py`: stable
  `SECIMPACT-<FAMILY>-NNN` catalog across RLS, POLICY, AUTH, FUNCTION,
  VIEW, SUPABASE, STRUCTURAL, INTEGRITY, TRANSACTION and COVERAGE; numbers
  `001`–`099` are comparison categories and `101`+ are correlations. No
  Motor 03 rule is duplicated under a new name.
- `preflight_v2/security_impact_rules.py`: per-operation correlations for
  RLS enable/disable/force, policy lifecycle, PUBLIC and named grants,
  revocations, memberships, role attribute elevation, SECURITY DEFINER and
  `search_path`, views/materialized views, Supabase exposure, structural
  and integrity removals and transaction context.
- `preflight_v2/security_impact_engine.py`: orchestration, the
  five-category diagnostic comparison, per-diagnostic evidence and the
  shared budget.
- `SecurityImpactEngine.analyze(migrations, candidate, ...)` optionally
  consumes Core 03 (`impact=`) and Core 06 (`lock=`) reports and is joined
  with Core 05 (`integrity=`); each only adds declared correlation facts,
  never a proven vulnerability.
- 76 tests in `tests/test_preflight_v2_security_impact.py` covering the 21
  mandatory categories, including real Motor 03 and real
  Cores 01/02/03/05/06 integration.
- `docs/preflight-v2/SECURITY_IMPACT_CORE.md` and
  `scripts/benchmark_security_impact_v2.py`.

### Changed — Engine 04, Lock & Execution Risk (Core 06)
- Directed semantic review fixes:
  - The foreign-key referenced table now takes `SHARE ROW EXCLUSIVE` (the
    documented mode), not `ROW SHARE`, on the source `ALTER TABLE ADD
    CONSTRAINT` path.
  - `VALIDATE CONSTRAINT` now reports `SHARE UPDATE EXCLUSIVE` (it was
    missing a requirement entirely).
  - `CREATE TABLE` no longer suppresses blocking analysis for *related*
    objects: a new table's own lock cannot block, but an inline foreign
    key's referenced table (which is not new) is evaluated normally.
  - `ADD COLUMN ... DEFAULT` rewrite is refined: a *constant* default is
    metadata-only on PostgreSQL 11+, a non-constant default is
    `rewrite_possible` (volatility not evaluated); below 11 any default
    rewrites.
  - Scans are classified by actual constraint kind (foreign key → both
    tables; PRIMARY KEY/UNIQUE → index build; CHECK → table scan;
    NOT VALID → deferred).
- `OperationRecord.flags` now carries `constraint:<kind>` and
  `default_expression`; `CREATE TABLE` reports inline foreign-key related
  targets. Core 02 remains the only parser.
- `LockEngine.analyze(..., integrity=report)` optionally consumes Core 05:
  it enriches FK locks, classifies scans by declared constraint, and
  records cross-core disagreement (`fk_flag_disagreement`,
  `fk_state_disagreement`) as an explicit unknown instead of silently
  resolving it.

### Note — Engine 04, Core 05 now implemented
- Core 05 (Integrity Intelligence) is implemented, tested and integrated
  with Core 06; the previous "Core 05 absent" note is removed now that the
  implementation is proven. ARCHITECTURE, LOCK_EXECUTION_RISK_CORE and this
  changelog are updated accordingly.

### Fixed — Engine 04, Migration State Core
- The per-statement reservation now reports `declaration_limit` and
  `work_limit` distinctly instead of using the declaration label for both;
  two regression tests in `tests/test_preflight_v2_migration_state.py`.

### Hardening — final audit remediation (R01-R04)
- R01 `project.py` reads migrations and `config.toml` through a live
  descriptor (`os.open` with `O_NOFOLLOW`, `fstat` regular-file check,
  `limit + 1` probe), rejects symlinks via `lstat` before reading, and no
  longer relies on a TOCTOU-prone `is_file()`/`stat()` pair.
- R02 `build_structured_graph` separates the per-file limit from the global
  byte allowance, reports an oversized file as `file_too_large` (failed, not
  silently skipped), and detects growth during read without materializing an
  unbounded file.
- R03 edge accounting counts inspected edges, not destination nodes; parallel
  edges are counted individually; `impact_analysis` shares one edge budget
  across the walk, direct scan, path reconstruction and adjacent-category
  scan, and never reports `complete` for a capped investigation. The direct
  scan is canonically ordered.
- R04 removed the shadowed duplicate `_collect_cte_names` (no consumers); the
  active CTE scope logic is `_scope_relation_refs`.
- Fixed: Security V2 `project_loader` decodes with `utf-8-sig`, so a
  BOM-prefixed migration no longer fails to parse.
- `scripts/check_bandit.py` reliably parses Bandit output and pins the
  reviewed `B105` false positive; the CI gate runs again.
- 18 new tests in `tests/test_final_hardening_r01_r04.py` plus a BOM
  regression in `tests/test_security_v2_file_safety.py`.
- `docs/V2_ENGINES_01_03_FINAL_REPORT.md` records the closure of engines
  01-03. Version remains 0.1.1; nothing is published.

### Changed
- Engine selftests total 103 (was 93); `dependency_graph.py` reports 18
  checks (was 8), all original checks preserved.
- `unittest` suite total 920; MCP checks 38 (nine tools).

## [0.1.1] - 2026-11-27

### Added
- Installable Python package.
- Migrivex and Migrivex MCP entry points.
- Seven packaging and isolation tests.
- GitHub Actions validation matrix.
- Security and contribution documentation.
- Adaptive light and dark visual identity.

### Improved
- PostgreSQL AST analysis.
- Package-relative imports.
- Local cache and memory isolation.
- Dependency reproducibility.
- Technical documentation.

### Validation
- 93 core engine checks.
- 52 unit tests.
- 11 MCP integration checks.
- Wheel and source distribution validated.

### Known limitations
- Static analysis only.
- Limited SQL semantic coverage.
- Token and latency benchmarks pending.
- Residual security risks documented in SECURITY.md.

## [Unreleased]

## [0.1.0] - 2026-11-27

Initial development release.

### Added

- **PostgreSQL AST V2** (`postgres_ast.py`): structural extraction for
  tables, columns, primary keys, foreign keys, unique and check
  constraints, indexes (including expression indexes), views, materialized
  views, functions, procedures, triggers, sequences, enums, extensions,
  policies, schemas, ALTER TABLE and DROP.
- **Source Location Intelligence** (`source_location.py`): statement
  line/column/offset resolved from `pglast.parser.scan` tokens, with an
  explicit fallback to `stmt_location` when the lexer cannot locate a
  token.
- Evidence block on every extracted object (`line`, `column`, `offset`,
  `statement_type`, `evidence.location_source`, `evidence.reported_offset`).
- Per-user data directory for cache and investigation memory
  (`paths.py`), overridable with `MIGRIVEX_DATA_DIR`.
- Package metadata (`pyproject.toml`, setuptools, `src` layout).
- Console scripts `migrivex` and `migrivex-mcp`; `python -m sql_toolkit`.
- Reproducible Ruff configuration in `pyproject.toml`.
- Project documents: `SECURITY.md`, `CONTRIBUTING.md`, `ROADMAP.md`,
  `AGENTS.md`, `CHANGELOG.md`, issue and pull-request templates, CI.

### Changed

- Internal imports use the `sql_toolkit` package; the modules still run as
  scripts through a compatibility shim.
- Cache records carry `schema_version = 2`; incompatible records are
  treated as cache misses. `engine_signature` now includes
  `source_location.py` and the schema version.
- Dependency graph, security engine and migration preflight consume the
  shared locator and emit `column`, `offset` and `location_source`.

### Fixed

- Statement line numbers were reported one or more lines early because
  `stmt_location` points at preceding whitespace or comments.
- Ruff findings from the prior pass (B023 loop binding, SIM102, RUF059,
  PLW1510, ISC004, PIE810) are resolved without suppressing rules.

### Security

- Reviewed Bandit `B404`/`B603` findings in `cli.py` and
  `docker_doctor.py`; both use fixed executables, `shell=False`, explicit
  timeouts and inspected exit codes. Residual `PATH` risk for Docker is
  documented in `SECURITY.md`.
