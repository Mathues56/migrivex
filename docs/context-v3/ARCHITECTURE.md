# Context Optimizer V3 — Architecture

Status: Engine 05, **Cores 01–05 implemented** (Task Intelligence,
Relevance & Ranking, Context Graph, Semantic Compression, Token Budget).
Cores 06–08 are planned and not implemented.

Scope: deterministic reading of a *request* for context. No SQL is executed,
no database is contacted, no language model or external AI API is used, and no
numeric confidence score is produced.

## The eight cores

| Core | Name | Status |
| --- | --- | --- |
| 01 | Task Intelligence | **implemented** |
| 02 | Relevance & Ranking | **implemented** |
| 03 | Context Graph | **implemented** |
| 04 | Semantic Compression | **implemented** |
| 05 | Token Budget | **implemented** |
| 06 | Evidence Preservation | **implemented** |
| 07 | Cache & Retrieval | **implemented** |
| 08 | Context Assembly | **implemented** |

Core 01 classifies; it selects no context. The payload says
`context_selected: false` on every response, and that field must stay false
until Core 08 exists.

## Package layout

    src/sql_toolkit/context_v3/
        __init__.py          public exports
        limits.py            TaskLimits + atomic TaskBudget
        task_model.py        immutable contracts and the report envelope
        task_catalog.py      intent phrases, kind words, requirement templates
        task_parser.py       bounded tokenizer + text/structured request parsing
        task_classifier.py   deterministic intent, target, requirement logic
        task_engine.py       TaskIntelligenceEngine.analyze
        relevance_model.py   Core 02 contracts (unit, signal, report)
        relevance_corpus.py  candidates from Motor 01 + Motor 02
        exact_ranker.py      structural identity matching
        lexical_ranker.py    BM25
        graph_ranker.py      personalized PageRank (power iteration)
        rank_fusion.py       reciprocal rank fusion
        relevance_engine.py  pipeline, budget, coverage
        context_graph_model.py    Core 03 contracts
        context_graph_adapter.py  Motor 02 adapter (walk, paths, relations)
        expansion_policy.py       task-aware policies
        context_graph_engine.py   selective expansion + report
        compression_model.py      Core 04 contracts
        structural_normalizer.py  engine records -> semantic facts
        semantic_deduplicator.py  cross-engine deduplication
        representation_catalog.py the four renderings + byte baseline
        compression_rules.py      protection, mode choice, truncation
        compression_engine.py     pipeline, losses, metrics
        token_model.py            Core 05 contracts
        token_counter.py          exact / estimated / unavailable counting
        budget_allocator.py       priority-first allocation
        budget_selector.py        greedy, group-aware, adaptive selection
        budget_verifier.py        final measure and trim
        token_budget_engine.py    pipeline, coverage, report
        cache_model.py            Core 07 contracts
        cache_identity.py         canonical fingerprints + key builder
        cache_store.py            atomic JSON store, validated reads, eviction
        cache_invalidation.py     declared upstream graph, dependency checks
        retrieval_model.py        Core 07 retrieval contracts
        retrieval_index.py        exact-match identity indices
        retrieval_engine.py       retrieval pipeline, cursors, ambiguity
        cache_engine.py           layer lookups, structural integration
        assembly_model.py         Core 08 contracts
        assembly_engine.py        section building + fidelity verification
        context_contract.py       versioned JSON contract + serialization
        context_engine.py         ContextOptimizerV3 orchestrator
        cli.py                    migrivex context-v3 command
        evidence_model.py         Core 06 contracts
        evidence_registry.py      identity-keyed evidence records
        provenance_tracker.py     per-stage membership observation
        evidence_validator.py     requirement verification against facts
        loss_analyzer.py          per-stage loss attribution
        evidence_engine.py        pipeline, coverage, metrics

Forty-nine modules, each with a distinct responsibility. There is no
package-level framework, no plugin loader and no unused abstraction.

## Data flow (Core 01)

    request (text or mapping)
        -> parse_text / parse_structured     validate, bound, tokenize
        -> ParsedRequest                     tokens, identifiers, SQLSTATE,
                                             embedded SQL, untrusted markers
        -> TaskClassifier.classify
             -> _intent_matches              catalog phrase scan
             -> _targets_from_text           identifier grouping + kind words
             -> _resolve_targets             optional Core 01 state lookup
             -> _requirements                catalog templates -> stable ids
             -> _ambiguities                 explicit unresolved questions
             -> _coverage                    what was and was not established
        -> TaskReport                        classification + resources + time

An optional `TaskContext.migrations` lets the engine reconstruct the declared
historical state with the existing Preflight Migration State core, so a named
object can be marked `resolved_in_history`. Without it, every target stays
`explicit_reference`: the classifier never claims an object exists.

## Why the budget is local

`context_v3.limits` implements its own `TaskBudget` instead of importing
`preflight_v2.limits`. Importing the Preflight package costs about 900 ms at
first use because it pulls every engine; Task Intelligence is meant to run on
every request. The reservation semantics are identical (atomic `reserve_many`,
`<resource>_limit` reasons, `snapshot()`), so the two budgets behave the same
way without coupling the light path to the heavy one.

## Determinism

Ordering, requirement identifiers and finding identity are all derived from
positions in the request and from catalog order. There is no randomness, no
clock dependency beyond the reported `duration_ms`, no network call and no
score. Two runs over identical input produce identical payloads apart from the
measured duration.

## Reuse of the earlier engines

| Engine | Relation to Core 01 |
| --- | --- |
| Motor 01 — AST V2 | Reused indirectly: embedded SQL is confirmed by `pglast.parse_sql` and the request may reuse Core 01 of Preflight's state reconstruction. Core 01 writes no parser. |
| Motor 02 — Dependency Graph V2 | Requirements *name* the dependency categories; no graph is built. `TaskIntelligenceEngine.extract_structured_sql` exposes the existing extractor for callers. |
| Motor 03 — Security Intelligence V2 | Requirements name security/authorization/RLS categories; no security review runs during classification. |
| Motor 04 — Migration Preflight V2 | Requirement templates mirror the eight preflight domains; no preflight core runs during classification except the optional state reconstruction used to mark a target as declared. |

## Core 02 — Relevance & Ranking

See `RELEVANCE_RANKING_CORE.md` and `RANKING_ALGORITHMS.md`. Core 02 ranks the
candidate units for one Core 01 task:

    TaskReport -> corpus -> exact -> BM25 -> PageRank -> RRF -> RelevanceReport

It reuses Motor 01 (`postgres_ast.extract`) for declared objects and evidence
and Motor 02 (`dependency_graph_v2.extract_structured`) for the typed graph;
it builds no parser and no graph of its own. One shared budget covers every
stage. The exact matcher works on structural identity only; BM25 works on
words; PageRank works on relationships; RRF fuses positions, never scores of
different units. The report sets `context_selected: false`.

## Core 03 — Context Graph

See `CONTEXT_GRAPH_CORE.md` and `EXPANSION_POLICIES.md`. Core 03 expands a
task's candidates along the relationships the migrations declare:

    TaskReport + RelevanceReport -> policy -> seeds -> bounded walk
        -> ContextGraphReport

It reuses the graph Core 02 built (kept on the relevance report), Motor 02's
`bounded_walk` and `reconstruct_path`, and adds no traversal engine of its
own. Directions are explicit (`dependencies` / `dependents` / `bidirectional`)
and are never flipped silently. One shared budget covers the whole run.

## Core 04 — Semantic Compression

See `SEMANTIC_COMPRESSION_CORE.md` and `COMPRESSION_CONTRACT.md`. Core 04
re-renders facts rather than deriving them:

    task + relevance + graph + optional SchemaState
        -> facts (AST, Motor 02 edges, Preflight state)
        -> dedup by identity + fact key + origin
        -> task-aware mode -> rendering + losses -> CompressionReport

Column types come from Preflight's reconstructed state; without it a type is
`unknown`, never guessed. Protected units render at `STRUCTURED_FULL`. The
reduction baseline is the full rendering of the same units, so no metadata is
excluded to inflate the ratio.

## Core 05 — Token Budget

See `TOKEN_BUDGET_CORE.md`, `TOKEN_COUNTING_CONTRACT.md` and
`BUDGET_POLICIES.md`. Core 05 chooses what fits a window and states what the
fit was measured with:

    task + relevance + graph + compression + ContextBudget
        -> counting method -> allocation -> selection -> verification

It re-runs no earlier engine. A count is `exact` only with a caller-supplied
tokenizer; otherwise it is `estimated` (documented spread) or `unavailable`
(never zero). The absolute byte limit is always enforced. Mandatory units are
reserved first and never downgraded; if they do not fit, the report says
`mandatory_budget_insufficient`.

## Core 06 — Evidence Preservation

See `EVIDENCE_PRESERVATION_CORE.md`, `PROVENANCE_CONTRACT.md` and
`REQUIREMENT_VERIFICATION.md`. Core 06 audits what earlier cores kept:

    task + relevance + graph + compression + budget
      + optional Security V2 / Preflight V2
        -> registry -> requirement verification -> reference validation
        -> conflict detection -> loss attribution -> coverage

A requirement is satisfied only by the **fact** it is about, never by a
category link. Twelve loss kinds each name one stage. Coverage is reported as
eleven separate dimensions, never merged into one percentage.

## Core 07 — Cache & Retrieval

See `CACHE_RETRIEVAL_CORE.md`, `CACHE_CONTRACT.md`,
`INVALIDATION_POLICIES.md` and `RETRIEVAL_CONTRACT.md`. Core 07 reuses what is
provably valid and answers identity queries without re-running the pipeline:

    migration history
      -> STRUCTURAL layer (AST objects, per file)
      -> TASK / TOKENS / EVIDENCE layers
      -> retrieval over admitted units (exact identity, deterministic order)

A write is not a hit; only lookups count toward the hit rate, and it is
`None` when nothing was looked up. Invalidation compares stored dependencies
with what can be proved now: `HIT`, `INVALIDATED` or `STALE`, never assumed.
A cursor is bound to the snapshot it was issued for and refused if stale.

## Core 08 — Context Assembly

See `CONTEXT_ASSEMBLY_CORE.md`, `JSON_CONTRACT.md`, `CLI_AND_MCP.md` and
`INTEGRATED_BENCHMARK.md`. Core 08 is the unified entry point:

    ContextOptimizerV3().optimize(project, request, options=...)
      -> task -> ranking -> expansion -> compression -> budget
      -> evidence -> recovery summary -> assembly -> verification
      -> versioned JSON contract (serialized, validated)

It runs the eight cores over one shared `ContextLimits`, admits optional
Motor 03/04 reports only when supplied, and reports `TOKENIZER_UNAVAILABLE`
rather than fabricating an exact count. A result is `COMPLETE_WITHIN_MODEL`
only when every required section fit and verified; it never claims live
database state.

## Motor 05 is complete

All eight cores are implemented. Remaining work for the project (Error
Intelligence V2 and beyond) belongs to a later engine, not to Motor 05.
