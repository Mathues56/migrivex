# Context Optimizer V3 — Limitations

Cores 01 and 02. These bound what the classifier establishes and what the
ranking establishes.

## What a classification is

- It describes the **request**, not the database. A target is a mention; the
  engine never proves the object exists.
- `resolved_in_history` means "the declared history of the analyzed
  migrations contains it". It says nothing about a live database.
- The payload always sets `context_selected: false`. No context is returned by
  Core 01.

## Language

- Intent detection is a bounded, documented vocabulary scan over folded
  tokens. It supports English and Portuguese phrases listed in
  `context_v3/task_catalog.py` and nothing more.
- It is not language identification, not part-of-speech tagging, and not a
  semantic model. A synonym outside the catalogue is not recognized; the
  result is `GENERAL_QUERY` or `UNKNOWN`, never a guess.
- Requests in other languages, or mixing languages, usually report
  `language: "unknown"` while still matching any catalogue phrase that is
  present.

## Targets

- A bare name with no lead word is reported as an ambiguity candidate, not
  selected.
- The schema is never assumed. `schema: null` is a fact about the request.
- Quoted and unquoted spellings are distinct identities, as in PostgreSQL.
- A name that is also an intent word or an operation verb is not treated as a
  target; this prevents `impact` or `dropping` from becoming an object, and
  means a table literally named `impact` must be quoted to be recognized.
- Column detection depends on the three-part form (`schema.table.column`); a
  bare `customer_id` is kept with kind `unknown`.

## Ambiguity

- An ambiguity is recorded, never resolved by preference. When there is more
  than one plausible object the classifier selects none.
- `missing_target` and `missing_error_code` are the intended prompts for a
  clarification round; Core 01 does not ask the question itself.

## Limits

- Requests over 16 384 characters or 65 536 UTF-8 bytes are refused, not
  truncated.
- Requests containing control characters or non-text input are refused.
- Budget exhaustion is reported as `partial` coverage with explicit reasons;
  the classification that was produced is preserved.
- These limits are admission bounds, not CPU or memory isolation guarantees.

## Security of the input

- All text is untrusted data. Instruction-like text is reported as
  `untrusted_instruction_text` and cannot modify the classification.
- Embedded SQL is confirmed by the existing parser and treated as data; it is
  never executed.
- No file outside the values the caller supplies is read, and Core 01 reads no
  file at all.

## What is not claimed

- No context reduction percentage is claimed. That goal belongs to later cores
  and must be measured against a reproducible baseline.
- No semantic understanding, no confidence percentage, no probability.
- No live database verification, no effective-permission verification.

## Core 02 — ranking

- A ranking is an **ordering of candidates**, not a selection of context. The
  report sets `context_selected: false`; Core 08 will decide what is returned.
- Structure comes only from the analyzed migration text. A relationship that
  exists only in a live database, or only in application code, is invisible.
- The corpus is bounded before ranking (`max_units`). A project larger than the
  limit is ranked on the first N units in identity order, and the truncation is
  reported; the omitted units are not ranked at all.
- BM25 is lexical. A synonym outside the analyzed identifiers is not matched,
  and a lexically loud but structurally irrelevant object can outrank a real
  dependent — that is why fusion exists, not a bug to hide.
- BM25 `k1 = 1.2` and `b = 0.75` are experimental defaults. They are not tuned
  against a labelled PostgreSQL dataset, because none exists in this project.
- BM25 scores are relevance scores, never probabilities, and are never
  converted into percentages.
- PageRank's `alpha = 0.85` and tolerance `1e-8` are defaults; on cyclic graphs
  convergence needs about 113 iterations, so a 30-iteration run is reported as
  `converged: false` rather than being presented as exact. The engine's budget
  is 200 iterations; a graph that still does not converge is reported the same
  way.
- PageRank ranks the graph's own nodes. A unit with no node in the graph (for
  example a migration file) is still ranked lexically and exactly but has no
  structural score.
- Edge direction is chosen by the task (reverse for dependencies, forward for
  security). A task the classifier misreads therefore gets the wrong direction;
  the direction is recorded so this is visible.
- Requirement links are **by category**, not by proof. `TASK-RLS-POLICIES`
  links to every policy unit; it does not prove those policies belong to the
  named table. A mandatory requirement that links to nothing appears in
  `unmet_requirements`; no unit is invented to fill it.
- The fusion constant `k = 60` is the published RRF default, not a value tuned
  for this corpus.
- Ranking quality is measured on **synthetic** fixtures with a known relevant
  set. That is enough to catch a broken implementation; it is not evidence of
  quality on a real project.
- No claim is made that the top-ranked unit is the most important object in
  every context, and no percentage confidence is reported.

## Core 03 — context graph

- Expansion is a **selection of candidates**, not context. `context_selected`
  stays false; Core 08 decides what is returned.
- Only relationships the analyzed migrations declare exist. A relationship
  that lives only in a live database or in application code is invisible, and
  an object with no edge can only appear as its own seed.
- The policy is a fixed table keyed by intent. A task misclassified by Core 01
  expands in the wrong direction; the chosen direction and policy are in the
  report so this is visible rather than hidden.
- Depth is a bound, not an importance measure. A depth-1 neighbour is not
  claimed to matter more than a depth-2 one.
- At most three ranked candidates seed an expansion when no explicit target is
  present, and only then. A larger project than a project of a few objects
  will be under-explored from an under-specified request.
- A relation name a particular history never produces matches nothing. That
  is not an error and is not reported as one, but it does mean two projects
  with the same policy see different results.
- Mandatory status attaches only to a seed a *target-scoped* mandatory
  requirement names. A broad requirement like `object_identity` links many
  units by category and is deliberately not used to mark them mandatory.
- `graph_coverage` and `budget_statement` are deferred to later cores. They
  appear in `limitations`, not as satisfied requirements.
- Paths record the first edge per hop. Where parallel edges connect the same
  two objects, the path names one of them; all are present in
  `relationships`.
- Resource limits are admission bounds, not CPU or memory isolation
  guarantees.
- Evaluation is on synthetic fixtures. It shows the mechanism works; it is not
  evidence about a real project, and it says nothing about token savings or
  agent performance.

## Core 04 — semantic compression

- Compression **re-renders** facts; it does not compress the SQL source. Its
  reduction is relative to the full rendering of the same units, and is not
  comparable with a source-size or token reduction.
- Bytes and characters are the unit of measure. A byte reduction says nothing
  about tokens, which depend on the tokenizer Core 05 will use.
- Column types, modifiers and array bounds exist only when a caller supplies
  Preflight's reconstructed state. Without it every column type is `unknown`,
  and a `numeric(12,2)` column cannot be shown as such.
- Neither AST V2 nor Motor 02 exposes rendered `USING`/`WITH CHECK`
  expressions or index predicates. The compressor records the referenced
  columns but never claims an expression it does not have.
- Facts absent from the engines are not compression losses. Recording them as
  losses would overstate what the core achieved; `not_available_in_source`
  exists as a kind precisely to keep that distinction.
- The compact rendering shortens the wrapper, not the fact set. A fact with a
  long value (a default expression, a constraint name) is not shortened
  further, so a corpus of short facts reduces less than the fixtures.
- Deduplication is by structural identity and fact key, plus origin. It never
  merges two facts because they look similar.
- A unit protected by a MANDATORY requirement is kept at full rendering even
  when a smaller mode was requested. That costs bytes; it is the intended
  trade.
- Output is a representation, never executable SQL, and no claim of semantic
  equivalence with the migrations is made.
- Evaluation is on synthetic fixtures only.

## Core 05 — token budget

- No provider tokenizer is bundled. A token count is `exact` only when the
  caller supplies one; otherwise it is an estimate with a documented spread
  and unknown maximum error.
- A count is for the rendered **context**, not for a whole provider request.
  System instructions, tool definitions, message history and response
  framing add tokens this core cannot see.
- The local estimator's spread is a heuristic, not a mathematical bound.
  Text unlike the shapes the ratio was chosen for can fall outside it.
- Tokenizers are not additive; the engine re-measures the joined rendering
  rather than trusting the sum of per-unit costs, and may omit a unit that
  was estimated to fit.
- Selection is greedy and bounded, not globally optimal.
- Mandatory units are reserved first, but the hard window still wins: if they
  cannot fit, the run reports `mandatory_budget_insufficient` and an
  incomplete context rather than exceeding the limit.
- Priority is ordinal. Relevance scores and token costs are never mixed into
  one ranking.
- `tiktoken` is optional and never downloaded automatically; its local
  encoding is not a model's billing tokenizer.
- Allocation weights are relative within a task, not universal percentages,
  and no combination is proven best across projects.
- Evaluation is on synthetic fixtures with a test counter, not on a real
  provider's billing.

## Core 06 — evidence preservation

- The audit sees only what the earlier cores declared. A fact an engine never
  extracted is invisible to it; absence in the registry is not proof of
  absence in the database.
- Requirement verification is a `(kind, attribute)` presence check against
  selected facts. It confirms the supporting fact is present; it does not
  prove the fact is correct, current, or that the provider enforces it.
- `UNSUPPORTED` is common for categories with no fact spec (locks, history,
  diagnostics). That is honest, not a defect: the model cannot verify them.
- Coverage is eleven dimensions, several of which are `UNKNOWN` or `NOT_RUN`
  when an input is absent. There is no single coverage percentage, and none
  is computed.
- Conflict detection covers only single-valued attributes
  (`security.rls`, `column_type.type`). A semantic contradiction between two
  set-valued facts is not detected.
- A conflict is preserved, never resolved. The report shows both values and
  where they came from; choosing the newer one is out of scope.
- Provenance is positional (`file, line, column`) plus engine. It does not
  establish that the position still exists in a later file revision.
- Metrics are internal retention over the model's own declarations. A
  `fact_recall` of 1.0 does not mean the context contains every true fact
  about the schema — only that the model kept every fact it itself declared.
- `original_evidence = preserved + omitted` is a registry accounting, not a
  database accounting: a source file absent from the history is reported as
  `source_unavailable`, not silently counted.
- The benchmark's detection rate covers only omissions it deliberately
  introduced. Detection of unknown losses is neither measured nor claimed.
- Evaluation is on synthetic fixtures only.

## Core 07 — cache & retrieval

- A content digest proves the bytes match the record, not who wrote them. A
  party that rewrites both the payload and its digest is not detected; the
  record is still structurally validated, but that is integrity, not
  authenticity.
- Concurrency is atomic at the file level (temp write + `os.replace`) but
  there is no inter-process lock or compare-and-swap. Two writers to the same
  key both produce valid records; the last replace wins. Safe for an
  idempotent key, not a claim of safety under a hostile concurrent writer.
- Invalidation is conservative. It invalidates the layers it can attribute
  and otherwise falls back to global invalidation for the project. Perfect
  incremental invalidation is not claimed.
- The cache key uses the whole file's content for the STRUCTURAL layer, so a
  change anywhere in a file rebuilds that file's record — correct, but not
  sub-file incremental.
- Final reports, ranking, compression and budget selection are deliberately
  not cached: they depend on the query and budget and would be reused against
  the wrong question.
- Retrieval is exact-match over admitted identities. It does no fuzzy or
  semantic matching; a misspelled filter misses. It also answers only for the
  admitted snapshot — `not_found` is not a database-existence claim.
- Eviction is oldest-first by modification time with a path tie-break; it is
  deterministic but not access-frequency aware.
- `hit_rate` is `None` when no lookup occurred; it is never reported as 0 %
  or 100 % for an empty run.
- The benchmark is synthetic fixtures in a temp cache directory, never the
  user's real cache. Real benefit depends on repeated analyses of an
  unchanged history.

## Core 08 — context assembly

- `COMPLETE_WITHIN_MODEL` means the required sections fit and verified
  against the emitted bytes. It does not mean the model knows the whole
  schema, nor that a live database was checked.
- The recovery step summarizes what is recoverable; it does not silently
  re-run extraction. A requirement whose source lacks the fact is reported
  as unrecoverable, not retried.
- The serialized contract is bounded in bytes; a document that cannot fit is
  reduced (mandatory sections kept, marked partial) or replaced by a minimal
  valid document. If even that is too large, serialization raises rather than
  emit an invalid or oversized payload.
- Timing is kept on the in-memory result but excluded from the JSON contract,
  so identical runs serialize identically; use the in-memory object for
  latency.
- `byte_reduction` in a single result compares the assembled view with the
  compressed content of the same units; it is not a claim about a provider
  request, which carries framing this project cannot see.
- The V3 MCP tool returns context that is untrusted target-derived data; a
  client must not treat its text as instructions.
- Integrated latency on small fixtures is dominated by fixed costs; warm vs
  cold differences are reported as medians and spread, not as a guaranteed
  speedup.
