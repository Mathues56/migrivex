# Impact Analysis Core — Contract

Engine 04, Core 3. This document states how candidate operations are
correlated with declared dependencies, what precision is claimed, and what
is never asserted.

## Objective

Given a historical Dependency Graph V2 and the operations of a candidate
migration, report which declared dependents *could* be affected by each
operation. A declared dependency is never presented as a proven failure:
an object with dependents does not necessarily break when it changes.

## Package layout

    src/sql_toolkit/preflight_v2/
        impact_model.py     immutable contracts
        impact_adapter.py   thin adapter over Dependency Graph V2
        impact_rules.py     operation -> investigation intent
        impact_engine.py    orchestration and shared budget

## Dependency Graph V2 integration

The adapter uses only public Motor 02 surface — no private structure:

| Used | Purpose |
| --- | --- |
| `DependencyGraph.nodes`, `.edges`, `.adjacency()` | identity correlation, edge reading |
| `bounded_walk(...)` | transitive discovery, depth/limit/cycle handling |
| `reconstruct_path(...)` | impact paths from the walk's predecessor map |
| `RESOLVED`, `STRUCTURAL` | only resolved structural edges are counted |

Motor 02's algorithm is **not** modified. The graph is treated as read-only;
a candidate analysis never mutates the graph or the historical snapshot.

## Identity correlation

A target is resolved to exactly one graph node. If zero or more than one
node matches, the result is inconclusive — never a textual near-match:

- `schema` is taken verbatim from the operation. An unstated schema yields
  `target_schema_not_stated` and `UNKNOWN_IMPACT`; `public` is never assumed.
- Quoted identifiers keep their exact case (`"Sales"."Customers"`).
- Same name in different schemas stays separate (`a.thing` vs `b.thing`).
- A name that Motor 02 downgraded to `ambiguous` (for example drop-then-
  recreate, H06) is not counted as a resolved dependent.

## Impact kinds

| Kind | Meaning |
| --- | --- |
| `DIRECT_DEPENDENCY` | a resolved structural edge names this dependent |
| `TRANSITIVE_DEPENDENCY` | reachable through resolved structural edges at depth > 1 |
| `POTENTIAL_STRUCTURAL_IMPACT` | a table-level reference exists but column precision is not provable |
| `UNKNOWN_IMPACT` | the target could not be correlated (unstated schema, absent object) |
| `NO_KNOWN_DEPENDENTS` | the target is known and no resolved edge was found |

`NO_KNOWN_DEPENDENTS` is **not** proof that no dependency exists.

## Column-level precision

- A column target is resolved to a `column` node only when exactly one
  matches. Genuine column edges (`index_column`, `foreign_key_column`) are
  reported at `ImpactLevel.COLUMN`.
- A view that merely references the table produces a table-level
  `view_references` edge with **no** column information. It is reported as
  `POTENTIAL_STRUCTURAL_IMPACT` at `ImpactLevel.TABLE`, never promoted to a
  column dependency.
- An index built on a *different* column is not a dependent of the dropped
  column and is excluded.
- `SELECT *`, indirect references and dynamic SQL are handled
  conservatively: absent a proven column edge, the result stays table-level.

## CASCADE / RESTRICT

- `CASCADE` is recorded as declared (`impact.cascade == "declared"`); known
  dependents are still investigated, and unknown cascaded objects are never
  invented.
- `RESTRICT` (the absence of a CASCADE unknown on a removal) is recorded as
  true. The engine does not claim the statement will fail.

## Cycles and determinism

Transitive discovery delegates to Motor 02's bounded walk, so cycles
terminate and depth limits apply. Neighbours are visited in canonical order;
identical inputs yield identical relationships, kinds and reasons.

## Resource accounting

One `ImpactLimits` budget is shared across **every** operation in an
analysis; it never restarts per target. Limits cover operations, targets,
nodes, edges, paths, evidence, results and total work. Parallel edges are
counted individually. When a limit is hit the analysis stops cleanly,
records the reason (`edge_limit`, `depth_limit`, `node_limit`,
`operations_limit`, `results_limit`, …), keeps the valid results already
obtained, and never reports complete coverage. Truncation reasons from the
underlying walk are propagated verbatim.

## Evidence

Each relationship records the historical edge evidence (file, line, column,
statement kind, relation) with `origin: "historical"`. Candidate evidence is
distinct from historical evidence. No function bodies, values or raw SQL are
included.

## Result contract

`ImpactReport.to_payload()` always sets:

    sql_executed = False
    database_modified = False
    live_database_verified = False
    effective_schema_verified = False

## Benchmark

`scripts/benchmark_impact_v2.py` (local, own core only; no external
comparison). Representative run on Windows 10 / Python 3.13:

| Scenario | ms | nodes | edges | paths | truncated | deterministic |
| --- | --- | --- | --- | --- | --- | --- |
| linear_200 | 2.9 | 8 | 10 | 7 | depth+edge | yes |
| diamond_50 | 0.9 | 2 | 6 | 1 | no | yes |
| cyclic_100 | 2.8 | 8 | 10 | 7 | depth+edge | yes |
| fan_in_500 | 58.1 | 1 | 1000 | 0 | no | yes |
| many_ops_100 | 43.1 | 100 | 200 | 0 | no | yes |
| budget_pressure | 3.0 | 1 | 20 | 0 | edge | yes |

`tracemalloc` peak ≈ 1.16 MB (Python-tracked only; native memory not
measured). `linear_200`/`cyclic_100` truncate at the default `max_depth`
(8), which is expected, not an error.

## References

Studied conceptually only; no code, framework or dependency imported:

| Project | Focus | License |
| --- | --- | --- |
| [stripe/pg-schema-diff](https://github.com/stripe/pg-schema-diff) | dependency representation, change ordering | MIT |
| [sbdchd/squawk](https://github.com/sbdchd/squawk) | operation classification | Apache-2.0 |
| [flvmnt/pgfence](https://github.com/flvmnt/pgfence) | schema diffing | MIT |

Primary implementation reference: our own `dependency_graph_v2.py`.

## Known limitations

- Historical graph only; incremental graph updates for the candidate are
  **not** supported and are reported as such, so historical dependencies are
  not claimed to be current.
- Column precision requires a genuine column edge; views and `SELECT *` stay
  table-level.
- No severity, no lock analysis, no execution simulation, no MCP surface.
- Declared dependency is not proven failure.
