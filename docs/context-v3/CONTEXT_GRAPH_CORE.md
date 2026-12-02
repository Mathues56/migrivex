# Context Optimizer V3 — Context Graph Core (Core 03)

Status: implemented. Cores 04–08 remain planned.

Scope: given a Core 01 task and, optionally, a Core 02 ranking, Core 03
**expands** the candidate set along the relationships the analyzed migrations
declare. It selects no final context (`context_selected: false`), compresses
nothing and counts no tokens.

```
TaskReport (Core 01) + RelevanceReport (Core 02, optional)
    -> expansion policy from the task's intents
    -> seeds: explicit target, mandatory object, top ranked candidate
    -> bounded walk over Motor 02's Dependency Graph V2
    -> related units with depth, relationship and path
    -> ContextGraphReport
```

## Modules

| Module | Responsibility |
| --- | --- |
| `context_graph_model.py` | Immutable contracts: seed, direction, policy, relationship, path, expanded unit, limits, coverage, report. |
| `context_graph_adapter.py` | The only place Core 03 touches Motor 02: identity mapping, relation catalogue, `bounded_walk`, path reconstruction. |
| `expansion_policy.py` | Data-only policies chosen by intent, combined conservatively. |
| `context_graph_engine.py` | Seeding, traversal, budget, deduplication, coverage and report assembly. |

## Direction

`ExpansionDirection` has five values and each maps to explicit graph
directions:

| Value | Graph traversal |
| --- | --- |
| `dependencies` | forward — what the seed depends on |
| `dependents` | reverse — what depends on the seed |
| `bidirectional` | both |
| `none` | no traversal |
| `unknown` | no traversal |

A view that reads a table is a *dependent* of that table; the table is a
*dependency* of the view. The two are never interchanged, and the chosen
direction is recorded in the report's policy.

## Seeding

Seeds come from, in priority order:

1. an **explicit target** the request named and the corpus knows;
2. a **mandatory object** whose identity a mandatory, target-scoped
   requirement names;
3. at most three **ranked candidates**, used *only* when the request produced
   no seed of its own.

A name declared under two schemas is not a seed; it is recorded in
`ambiguous_identities`. A name that matches nothing is not seeded either: no
unit is invented to seed an expansion.

Columns, indexes, constraints and schemas are never seeds on their own —
otherwise one question about a table would start an expansion from every one
of its columns.

## Depth

Depth 0 is the seed itself. Depth 1 is a direct neighbour. The policy decides
the bound (`1` for RLS review, `2` for dependency analysis) and a caller can
lower it, never raise it. `depth_limit` is reported when the bound stopped the
walk.

Depth is not a claim of importance: a shallow object is not automatically more
relevant than a deep one, and the report does not order results by depth
alone.

## Selectivity

An expansion is not a graph export. What the walk may traverse is bounded by:

- the **relations** the policy names (an unknown relation name matches
  nothing; no edge type is invented);
- the **direction** the intent implies;
- the **depth** bound;
- the shared **budget**: seeds, nodes, edges, paths, relationships, units and
  total work;
- the **hard result cap** (`max_results`), which is never exceeded.

A discovered relationship is a structural fact. It is **never** promoted to a
mandatory requirement, and a unit reached through it is not marked mandatory
just because its seed was.

## Mandatory context

A unit is mandatory when it satisfies a Core 01 `MANDATORY` requirement *and*
is the seed the requirement is about. Mandatory units sort first and survive
the selection preference. If the hard `max_results` cap would drop one, it is
not silently lost: it appears in `resources.mandatory_context_unfulfilled` and
the coverage is incomplete.

Requirements that a graph walk cannot satisfy (`graph_coverage`,
`budget_statement`) are listed in `limitations` as deferred to a later core,
not reported as a gap in this core's work.

## Paths

Every hop is remembered as a `ContextPath`: seed, keys, relation names, depth
and a completeness flag. Relation names come from the edges the graph actually
holds. A path cut by a depth, node or edge limit is `complete: false` with its
reason. No path is fabricated for a disconnected object.

## Identity

A Core 02 unit carries a generation; a Motor 02 node does not. They are mapped
explicitly by kind, schema, name and subobject, never by label similarity.
Two generations of the same name stay two units. Quoted identifiers keep their
case.

## Resource accounting

One `GraphContextLimits` budget covers the whole run. Motor 02's
`bounded_walk` charges every physical edge it inspects, including parallel
edges; those numbers are added to one counter, and the budget is never
restarted for a second seed or a second direction. Hard limits are never
exceeded; a truncation is recorded with a specific reason and the valid
partial result is preserved.

## Relationship intelligence

Relations are only those Motor 02 produces. The adapter groups them for
policies (`foreign_keys`, `views`, `policies`, `state`, …) but does not
invent a relation name. A relationship found only in a Security V2 or
Preflight V2 report is not present here; those reports are not re-run to
produce one, and no security diagnosis is treated as a proven vulnerability.

## What is not done here

- No context is selected, compressed or token-counted.
- No SQL is executed and no database is contacted.
- No language model or embedding is used.
- No confidence percentage and no probability.
