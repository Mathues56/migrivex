# Context Optimizer V3 — Reference Research

Research notes for Engine 05. Every project below was studied as a **concept
reference only**. No code from any of them was copied, imported, built or
executed, and no dependency of any of them was installed.

License review was performed on the repository pages actually consulted on
2026-11-30. Where a license forbids reuse, only general algorithm ideas were
taken, and they are described here in my own words.

## What was actually consulted

Pages opened for this task:

| Repository | What was consulted | License observed | Reused |
| --- | --- | --- | --- |
| `Aider-AI/aider` | `aider/repomap.py` (raw file, main branch, 2026-11-30) | Apache-2.0 (badge + `LICENSE.txt` listed) | concepts only |
| `mksglu/context-mode` | repository landing page + README description (source not read) | **Elastic License 2.0 (ELv2)**, source-available | concepts only, nothing copied |
| `yamadashy/repomix` | repository landing page | MIT (`LICENSE` listed) | concepts only |
| `microsoft/LLMLingua` | repository landing page | MIT (`LICENSE` listed) | concepts only |
| Robertson & Zaragoza (BM25 survey) | ACM DOI landing page | — | **HTTP 403 — not read** |
| Cormack et al. (RRF, SIGIR 2009) | two mirrors of the PDF | — | **redirect loop — body not read** |

State of the reads, recorded honestly:

- Aider's `repomap.py` *was* fetched and read (summary of its algorithm below).
  No code was copied.
- Context Mode's source was **not** read this cycle: the project is under
  Elastic License 2.0 and the README alone was consulted. Its ranking approach
  (SQLite FTS5, BM25 over two indexes, RRF with `1/(60+rank)`) is taken from
  the published README description.
- The BM25 survey and the RRF paper could **not** be retrieved: ACM returned
  HTTP 403 and the PDF mirrors redirected. The formulas used are the ones
  specified for this core and are validated independently by hand-computed
  tests; no claim is made that the papers were inspected.

## Aider — repository map (file read)

`aider/repomap.py` builds a directed multigraph whose nodes are files. Only
identifiers that appear both as definitions and as references become edges;
edges run from referencing file to defining file. Edge weights are multiplied
by heuristics: user-mentioned identifiers ×10, long snake/kebab/camelCase
identifiers ×10, leading-underscore identifiers ×0.1, identifiers defined in
more than five files ×0.1, references from a chat file ×50, and reference
counts are square-rooted so frequent mentions do not dominate. A
personalization dictionary gives every file a baseline share and boosts chat
files and files whose name matches a mentioned identifier; it is passed as both
`personalization` and `dangling`. PageRank runs through NetworkX with library
defaults (the file does not configure alpha, iterations or tolerance). After
ranking, each node's rank is distributed across its weighted outgoing edges to
score (file, identifier) pairs, which are then truncated by a token budget via
binary search.

Concepts adopted in Migrivex (in Core 02, in our own form):

- the personalization vector is built from the request's targets, not from a
  chat state;
- edge kinds carry no silent weights: parallel edges are folded into one arc
  and the *direction* is chosen by the task, not inferred;
- the same insistence that "the ranked order is not the whole answer": the
  budget/selection step is a separate core (ours is Core 05/08).

Concepts **not** adopted: NetworkX (no dependency), file-level nodes (our
units are PostgreSQL objects), square-rooted reference counts (our edge
weights come from the graph's own multiplicity, which is folded to 1 per
ordered pair).

Ideas taken for later cores (none implemented in Core 01):

- Ranking by graph centrality, where the teleport set is the set of symbols
  the request mentions, rather than a flat lexical score.
- Weights per relationship kind: a foreign-key edge is not equivalent to a
  same-file reference edge.
- A stable, cacheable structural representation, keyed by content rather
  than by time.

Adaptation chosen for Migrivex: PageRank-style authority is a *planned* signal
for Core 02, computed over the existing `dependency_graph_v2` graph. NetworkX
is explicitly **not** a dependency; the algorithm is small enough to implement
in-package when Core 02 is built. Core 01 does not use it at all.

## Context Mode — retrieval mechanics (README only)

License note: this project is published under the **Elastic License 2.0**,
which is not compatible with shipping its code inside Migrivex. Only the
general, well-known ideas were considered:

- BM25 scoring is a standard textbook ranking function; the formula is public
  knowledge, not project-specific.
- Reciprocal Rank Fusion is likewise a standard, published combination
  technique.
- Selective retrieval, pagination and bounded response sizes are general
  engineering patterns already used elsewhere in this repository (the 200 000
  byte MCP bound and the Preflight response contract).

No code, identifier, schema or file from that project is present in this
repository. A diff of this cycle shows no copied text.

## Repomix — token accounting (landing page only)

Ideas taken for later cores:

- Count tokens/bytes once per packed unit and cache the count against a
  content hash so re-packing is cheap.
- Treat budget exhaustion as a first-class outcome recorded in the output,
  never as a silent truncation.
- A tokenization failure must never be reported as "zero tokens". Core 01 does
  not tokenize, but the rule is recorded for Core 05 and is the reason the
  parser here refuses unusable input instead of returning an empty result.

## Microsoft LLMLingua — budget distribution (landing page only)

Ideas taken for later cores:

- Compress hierarchically: coarse structural units first, then finer ones.
- Keep an evaluation methodology that distinguishes "smaller" from "still
  correct"; a reduction that drops a mandatory item is a loss, not a win.
- No machine-learning compression is adopted. Migrivex stays deterministic
  and PostgreSQL-specific; PyTorch, Transformers and any language model are
  explicitly out of scope and are not dependencies.

## Explicit non-adoptions

- No embeddings, no vector store, no external AI API, no telemetry.
- No second SQL parser: embedded SQL is confirmed by `pglast` and structural
  extraction is delegated to Motor 02.
- No second dependency graph.
- No claim of semantic understanding equivalent to a language model.

## Migration of concepts into Core 01

Core 01 uses none of the ranking algorithms above. What it does take from this
research is the *shape* of the contract the later cores need:

- a stable requirement identifier per context category (from the Repomix /
  LLMLingua observation that budget decisions must be made against named
  units),
- an explicit statement of what was not established (from the same sources'
  insistence that truncation be visible),
- an ordinal, non-numeric authority model to fill in later (from Aider).

## Core 05 — token counting and budget research

Sources consulted for the Token Budget core (2026-12-01 cycle).

| Source | What was consulted | License | Reused |
| --- | --- | --- | --- |
| `yamadashy/repomix` | landing page + README (token-count caching concept: count once per packed unit, key by content hash) | MIT | concepts only |
| `Aider-AI/aider` | `aider/repomap.py` (token-budget binary search over ranked map) | Apache-2.0 | concepts only |
| `microsoft/LLMLingua` | landing page (budget allocation vs. quality trade-off) | MIT | concepts only |
| `openai/tiktoken` | landing page + README (encoding names, `encode` returns a list) | MIT | optional adapter, not vendored, not a dependency |
| `huggingface/tokenizers` | landing page only | Apache-2.0 | not used |

State of the reads, honestly:

- Repomix, Aider and LLMLingua were consulted as concepts; none was
  installed, and no code was copied.
- `tiktoken` was not installed and is **not** a dependency of this project.
  The adapter in `token_counter.py` imports it only if the caller installed
  it, raises a clear error otherwise, and never triggers a vocabulary
  download inside the count path.
- Hugging Face Tokenizers was considered and **not** adopted: it is a large
  native dependency and unnecessary for a local estimate.

What was **not** read: any provider's exact tokenizer or billing formula.
The project does not claim to reproduce one. Repomix's cache keyed by content
hash is a Core 07 idea, recorded here and not implemented in Core 05.

## Sources consulted for the Cache & Retrieval core (Core 07)

| Source | What was consulted | License | Reused |
| --- | --- | --- | --- |
| `Aider-AI/aider` | `aider/repomap.py` (a repository map is cached by content hash; a changed file rebuilds only its own entry) | Apache-2.0 | concepts only |
| `yamadashy/repomix` | README (packing cache keyed by content hash; storage limits) | MIT | concepts only |
| `mksglu/context-mode` | README (selective retrieval, indexing, search scope) | MIT | concepts only |

State of the reads, honestly:

- All three were consulted as concepts. None was installed or executed, and
  no code was copied.
- Aider's repository-map cache and Repomix's content-hash packing cache both
  key by file content, which matches the STRUCTURAL layer's own key
  (`filename + content digest + engine version`). Neither is vendored: the
  store, key builder and eviction are implemented locally.
- `context-mode`'s "retrieve selectively, scope the search" idea is reflected
  in the retrieval contract: exact filters over an admitted snapshot, with
  `not_found` scoped to the snapshot and never asserted against the database.
- Elastic License 2.0 code was not consulted for Core 07; nothing
  license-incompatible was incorporated.

What was **not** read: any external caching library's on-disk format. Core 07
reuses the project's own `incremental_cache` discipline rather than adopting
a third-party format.
