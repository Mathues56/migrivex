# Engine 02 — Dependency Graph

Builds a typed dependency graph from declared references across a project's
migrations. Static only; absence of an edge is absence of evidence, not proof
of no runtime dependency.

- **Python:** `sql_toolkit.dependency_graph_v2.build_structured_graph(project)`
- **CLI:** `migrivex graph --project DIR {structure,topology,cycles,impact,path,search,index}`
- **MCP:** `search_dependencies`, `inspect_impact`, `inspect_cycles`
- **Deep docs:** [dependency-graph-v2](../architecture/dependency-graph-v2.md),
  [V2 architecture](../V2_ARCHITECTURE_OVERVIEW.md)

## Responsibility

Model declared relationships (foreign keys, view dependencies, index targets,
… ) as a multi-graph of object identities, with forward and reverse adjacency,
object generations and impact traversal.

## Input

A project directory whose migration directory is discovered (or `--migrations`).

## Output

`build_structured_graph` returns `(graph, registry, report)`:

- `graph.nodes` — object identities (`kind`, `schema`, `name`, `subobject`).
- `graph.edges` — typed `DependencyEdge` records with evidence.
- `graph.isolated_nodes` — declared objects with no incident edge.
- `report` — file accounting, bytes, truncation reasons, declaration/evidence
  counts.

## Capabilities

- Direct and transitive dependencies; path reconstruction
  (`shortest_path`, `reconstruct_path`).
- Strongly connected components and condensation (`cycles`).
- Topological order; impact analysis with depth/node/edge bounds.
- Object generations and schema isolation (same name in different schemas is
  a different identity).

## Contracts and evidence

Edges carry the file, location and statement kind that produced them. The
report's file accounting separates attempted/scanned/failed/skipped. Truncation
is recorded, never hidden.

## Limitations

- Only *declared* structural edges are modelled; runtime dependencies on
  dynamic SQL are invisible.
- Node and edge **counts are not a correctness measure.** Precision against a
  sampled ground truth is suppressed in evaluation; only recall is scored
  unless the ground truth is a complete enumeration.
- Indirect dependencies are evaluated only when the ground truth supports them.
