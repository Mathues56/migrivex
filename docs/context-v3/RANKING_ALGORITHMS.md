# Ranking Algorithms (Engine 05, Core 02)

Notes on the three ranking algorithms as implemented, their sources, their
complexity and their limits.

## BM25

**Formula** (Robertson / Sparck Jones IDF variant, as specified for this
core):

    IDF(t) = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))
    BM25(D,Q) = Σ_{t∈Q} IDF(t) · f(t,D)·(k1+1)
                       / (f(t,D) + k1·(1 - b + b·|D|/avgdl))

**Parameters**: `k1 = 1.2`, `b = 0.75`, both experimental defaults. `k1`
controls term-frequency saturation, `b` controls length normalisation.
Neither is claimed optimal; both are validated (`k1 >= 0`, `0 <= b <= 1`,
finite).

**Complexity**: indexing is `O(Σ|D|)`; scoring one query is `O(Σ_t df(t))`,
bounded by `max_postings`.

**Implementation discipline**: the inverted index is built per call over the
candidate set only; the corpus is never the whole project. The tokenizer folds
case and splits `snake_case` and qualified names for matching, and is
deliberately separate from identity resolution so a lexical match never
changes what an object *is*.

**Correctness check**: `tests/test_context_v3_relevance.py` verifies two
scenarios against hand-computed values (two-document corpus; document
frequency effect). The expected values are derived from the formula in a
comment, not from the code.

**Limit**: BM25 has no notion of structure. In the `lexical_noise` benchmark
dataset it ranks a lexically loud, structurally irrelevant table above the
real dependents; that failure is exactly why the structural signal exists.

## Personalized PageRank

**Formula**:

    r_{t+1} = α · M · r_t + (1 - α) · p

`M` is column-stochastic over the graph's forward or reverse adjacency; `p` is
the personalization distribution (uniform over resolved seeds, uniform over
all nodes when no seed resolves).

**Parameters**: `α = 0.85`; algorithm defaults `max_iterations = 30`,
`tolerance = 1e-8` (the `PersonalizedPageRank` class keeps these defaults).
The *engine* grants 200 iterations because a cyclic graph needs about
`ln(tolerance)/ln(α) ≈ 113` iterations; a lower budget would report
`converged: false` on nearly every real project. The chosen budget is visible
in the signal parameters.

**Complexity**: each iteration is `O(E + V)`; total is
`O(iterations · (V + E))`, bounded by `max_nodes`, `max_edges` and
`max_iterations`.

**Edge direction**: never inverted silently. `forward` walks
`source -> target` (dependencies); `reverse` walks `target -> source`
(dependents). The direction is recorded in the signal notes and in the
coverage. The engine picks reverse for dependency questions and forward for
security questions.

**Correctness checks** (hand-derived, in the test suite):

| Graph | Assertion |
| --- | --- |
| linear `a→b→c` | scores strictly descend from the seed |
| diamond | converges |
| cycle `a→b→c→a` | converges, mass sums to 1 |
| dangling node `a→b` | mass conserved (sums to 1) |
| disconnected node | ranks below the seed |
| reversed personalization | changes the result |
| parallel edges | folded, not double counted |
| 1 iteration, tiny tolerance | `converged: false` reported |

## Reciprocal Rank Fusion

**Formula**:

    RRF(d) = Σ_r 1 / (k + rank_r(d)),  k = 60

**Why positions only**: a BM25 score is an unbounded relevance score and a
PageRank score is a share of random-walk mass. They have no common unit, so
adding them would be meaningless. RRF combines only the orderings.

**Correctness check**: hand-computed in the suite — for rankings
`(a, b)` and `(b, a, c)` with `k = 60`:

    a = 1/61 + 1/62
    b = 1/62 + 1/61
    c = 1/63

`a` and `b` tie and the tie breaks on identity key, so `a` comes first.

**Limits**: duplicate identity inside one ranking raises; more than
`max_rankings` rankings raise; more than `max_comparisons` entries raise;
entries must be hashable identity keys.

## Sources

Conceptual sources consulted (see `REFERENCE_RESEARCH.md` for licenses and
exact pages):

- Aider `aider/repomap.py` — graph weighting, personalization, squashed
  reference counts and the idea that edge kinds should not weigh the same.
- Context Mode (Elastic License 2.0) — hybrid lexical retrieval and RRF with
  `1/(60+rank)`; concepts only, no code copied.
- Robertson & Zaragoza, *The Probabilistic Relevance Framework: BM25 and
  Beyond* — the BM25 family. The ACM page returned HTTP 403 at the time of
  the attempt; the formula used here is the one specified for this core and
  is independently validated in the tests.
- Cormack, Clarke & Büttcher, *Reciprocal Rank Fusion outperforms Condorcet
  and individual rank learning methods* (SIGIR 2009) — the `k = 60`
  constant. The PDF redirected twice and its body could not be fetched; the
  constant and formula are recorded from the specification, not quoted from
  the paper.
- PageRank (damping 0.85 and power iteration) — general published model.
