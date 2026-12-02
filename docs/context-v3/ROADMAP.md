# Context Optimizer V3 — Roadmap

Intent, not commitment. An item is listed only when it can be validated.

## Engine 05 — cores

- [x] **Core 01 — Task Intelligence**: deterministic intents, targets,
      requirements, ambiguities and coverage from a text or structured
      request.
- [x] **Core 02 — Relevance & Ranking**: exact identity matching, BM25,
      personalized PageRank over the existing Dependency Graph V2 (no
      NetworkX) and reciprocal rank fusion, with mandatory-context handling
      and an explainable, budgeted report.
- [x] **Core 03 — Context Graph**: selective expansion through Motor 02,
      bounded by task-aware direction, depth and one shared budget, with
      explicit paths, relationship records and mandatory-context handling.
- [x] **Core 04 — Semantic Compression**: PostgreSQL-aware structural
      rendering that preserves identities, evidence, declared state and
      every origin, with an explicit loss record and no invented facts.
- [x] **Core 05 — Token Budget**: exact/estimated/unavailable token counting,
      priority-first budget distribution, adaptive selection and final
      verification. A tokenization failure never reports zero tokens.
- [x] **Core 06 — Evidence Preservation**: per-stage provenance, requirement
      verification against facts rather than category links, reference
      validation, conflict preservation on single-valued attributes, and
      twelve loss kinds each attributed to the stage that caused them. A
      requirement linked by category but lacking its fact is `UNSATISFIED`,
      never satisfied.
- [x] **Core 07 — Cache & Retrieval**: validated reuse of structural
      extraction, task classification, token counts and evidence validation;
      conservative dependency-aware invalidation; exact-identity retrieval
      over an admitted snapshot with stale-cursor refusal. Final reports are
      deliberately not persisted.
- [x] **Core 08 — Context Assembly**: `ContextOptimizerV3` orchestrating all
      eight cores over one shared budget, a versioned JSON contract validated
      after serialization with structural reduction, a `migrivex context-v3`
      CLI command, and the `inspect_context_v3` MCP tool (eleven total).

Motor 05 is complete.

## Evaluation goals (not yet measured)

- Context reduction on localized tasks against a reproducible baseline. The
  experimental 70–90 % goal from the specification is a hypothesis to be
  evaluated, never a claimed result.
- Evidence recall and preservation rate.
- Precision@K and Recall@K for ranked objects.
- Task success on a fixed task set.
- Classification and retrieval latency, kept separate.
- Cache hit rate.
- Determinism across repeated runs.
- Coverage of declared objects.
- Security of the information carried: no credentials, no unnecessary
  absolute paths, no raw sensitive values.

## Explicitly out of scope

- Executing SQL or connecting to a database.
- External AI APIs, embeddings or language models inside the engine.
- Telemetry.
- A second PostgreSQL parser or a second dependency graph.
