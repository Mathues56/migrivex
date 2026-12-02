# Core 02 — Relevance & Ranking

Ranks the context units of a project for one classified task. It selects no
context, compresses nothing, counts no output tokens and returns nothing to an
agent; it produces an explained, budgeted ranking that a later core will use.

## Contract

```python
RelevanceEngine(limits=None).rank(
    task,             # Core 01 TaskReport (or its TaskClassification)
    migrations,       # ordered (filename, source) history
    *,
    limits=None,
    k=60.0,           # RRF constant
) -> RelevanceReport
```

The report always sets `context_selected`, `compression_applied`,
`sql_executed`, `database_modified` and `live_database_verified` to `false`.

## Pipeline

    TaskReport
      -> corpus            Motor 01 AST + Motor 02 graph (both reused)
      -> exact matcher     structural identity only
      -> BM25              lexical relevance
      -> Personalized PageRank   structural relevance
      -> Reciprocal Rank Fusion  positions only
      -> RelevanceReport

One shared budget spans every stage: units and bytes before ranking, postings
and edges per algorithm, comparisons during fusion, results at the end.

## Context units

A unit carries an identity (`kind`, `schema`, `name`, `subobject`,
`signature`, `generation`, `quoted`), a knowledge state
(`declared`/`referenced`/`task`/`unknown`), an origin
(`dependency_graph`/`structural_state`/`task`/`reason`), evidence sites and
the requirement identifiers it can satisfy. A `search_text` field exists for
the lexical ranker and is never emitted in a report.

A schema is `None` when the analyzed text did not state one. A generation is
present when Motor 02's registry knows it, which is how a dropped-and-recreated
object stays distinguishable from its predecessor.

## Exact matching

`public.orders` matches only the table `public.orders`. `billing.orders`,
`public.order_items` and `public.orders_archive` are different identities.
A schema-less target that matches exactly one object is reported as
`schema_not_stated`; one that matches objects in several schemas is reported
as `ambiguous` and every candidate is kept — the engine never picks one.
Quoted identifiers are case-sensitive.

## BM25

    IDF(t) = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))
    BM25(D,Q) = Σ IDF(t) · f(t,D)(k1+1) / (f(t,D) + k1(1 - b + b·|D|/avgdl))

`k1 = 1.2`, `b = 0.75` — experimental defaults, not proven optima. Parameter
validation requires finite numbers, `k1 >= 0`, `0 <= b <= 1`. Labels and the
lexical tokenizer are separate concerns: the tokenizer folds case and splits
identifiers for matching, while identity resolution keeps the exact spelling.

A BM25 score is a relevance score. It is never reported as a probability.

## Personalized PageRank

    r_next = α · M r + (1 - α) · personalization

`α = 0.85`, algorithm defaults `max_iterations = 30` and `tolerance = 1e-8`.
The engine's budget grants 200 iterations because a cycle needs about
`ln(tolerance)/ln(α) ≈ 113` iterations to converge; a run that stops early is
reported as `converged: false` and never described as converged.

The transition matrix is built from the graph's own adjacency: forward
(`source -> target`) or reverse (`target -> source`). The direction is chosen
by the task and recorded in the signal notes — reverse for dependency
questions ("what depends on this object"), forward for security questions
("which policies, roles and grants touch this table"). Parallel edges are
summed into one arc per ordered pair so `M` stays stochastic, and dangling
nodes redistribute their mass over the personalization distribution so scores
sum to approximately 1.

## Reciprocal Rank Fusion

    RRF(d) = Σ 1 / (k + rank(d)),  k = 60

Only positions are used. BM25 scores and PageRank scores are never added to
each other. A duplicate identity inside one ranking is an error, an identity
missing from a ranking contributes nothing from it, and the final order breaks
ties on the identity key, so two runs always agree.

## Mandatory context

A unit satisfying a `MANDATORY` requirement is marked `mandatory` and is
sorted ahead of non-mandatory units; if fusion dropped it, it is re-appended.
A mandatory requirement that no unit can satisfy appears in
`unmet_requirements`; no unit is invented to fill it.

Requirement links are by category, not by proof: `TASK-RLS-POLICIES` points at
every policy unit. The link is recorded as a limitation on the ranked unit.

## Explainability

Each ranked unit carries its reasons, every signal score, every signal
position and its fusion score. Reasons are:
`exact_target_match`, `lexical_match`, `structural_relationship`,
`task_requirement`, `mandatory_context`, `historical_reference`.

No percentage confidence is produced, and the report does not claim the
top-ranked object is universally the most important.

## Coverage

`complete` only when nothing truncated, PageRank converged, no target was
ambiguous and a unit set existed. Otherwise `partial` with the reason
(`no_candidate_units`, `truncated`, `pagerank_not_converged`,
`ambiguous_target`) plus the truncation list. A partial ranking is returned
with its valid results and its stated limitation.
