# Dependency Graph V2 — Architecture

Status: implemented in `src/sql_toolkit/dependency_graph_v2.py`.
Scope: static analysis of historical migrations. No SQL is executed and no
database is contacted.

## Layers

    PostgreSQL AST (pglast)
        -> Identity & Reference Model   (ObjectIdentity, ObjectReference)
        -> Namespace Resolution          (Resolver: conservative)
        -> Historical Declaration Model  (HistoricalRegistry)
        -> Typed Relationship Extraction (_extract_* functions)
        -> Evidence Registry             (Evidence per edge)
        -> Multi-Relationship Graph      (DependencyGraph)
        -> Forward / Reverse Adjacency
        -> Traversal / Paths             (bounded_walk, shortest_path)
        -> SCC / Condensation            (Kosaraju, condensation)
        -> Topological Intelligence      (Kahn over condensation)
        -> Impact Intelligence           (impact_analysis)
        -> Resource Control              (DEFAULT_LIMITS, truncation reasons)
        -> CLI / MCP

## Identity model

`ObjectIdentity(kind, schema, name, owner, subobject)` is frozen and
hashable. `schema is None` means "not stated", which is distinct from an
explicit schema. `subobject` distinguishes a column (`owner=table`,
`subobject=column`) from its table. `label()` is reader-friendly;
`qualified_label()` always includes the kind so different kinds with the
same name never collide in output.

## Edge convention

`A -> B` means **A depends on B**. Topological ordering therefore places
dependencies before dependents; it is *not* a runnable migration order.

## Relationship categories

Structural (participate in cycles/topology): `foreign_key`,
`foreign_key_column`, `index_on`, `index_column`,
`index_expression_reference`, `trigger_on`, `trigger_calls`, `policy_on`,
`policy_expression_reference`, `view_references`,
`materialized_view_references`, `column_reference`, `constraint_on`,
`constraint_reference`, `type_reference`, `function_argument_type`,
`function_return_type`, `function_reference`, `sequence_owned_by`,
`sequence_reference`, `schema_membership`, `partition_of`,
`inherits_from`, `extension_membership`.

State (recorded, excluded from cycles): `rls_enabled`, `rls_disabled`,
`rls_forced`, `rls_unforced`, `ownership`, `role_reference`,
`policy_role`, `acl_declaration`.

## Resolution statuses

`resolved_static`, `ambiguous`, `unresolved`, `external_candidate`,
`unsupported`. A qualified reference to a declared object is
`resolved_static`; a qualified reference to an undeclared one is
`external_candidate`; an unqualified reference is only resolved when a
*known* search_path is supplied, otherwise `ambiguous`/`unresolved`.

## Algorithms and complexity

| Algorithm | Implementation | Complexity |
| --- | --- | --- |
| BFS traversal | `bounded_walk`, `deque` | O(V + E) bounded |
| Shortest path | bidirectional BFS | O(V + E) bounded |
| SCC | iterative Kosaraju | O(V + E) |
| Condensation | component contraction | O(V + E) |
| Topological order | Kahn over condensation | O(V + E) + sort |

All are iterative (no Python recursion), so a 10,000-node chain is safe.

## Limits

`DEFAULT_LIMITS`: max_depth 8, max_nodes 1000, max_edges 10000,
max_paths 20. Truncation is reported with explicit reasons
(`edge_limit`, `node_limit`, `depth_limit`), never hidden behind `ok`.

## Traceability matrix

| External reference | Concept | Migrivex implementation | Test | Limitation |
| --- | --- | --- | --- | --- |
| networkx `multidigraph.py` | parallel edges distinct | `DependencyGraph` forward/reverse lists | `test_parallel_edges_preserved` | in-memory only |
| networkx `strongly_connected.py` | Kosaraju SCC | `strongly_connected_components` | `SCCAndCondensationTests` | structural arcs only |
| networkx `strongly_connected.py` | condensation mapping | `condensation` | `test_condensation_is_dag` | no node attributes |
| networkx `dag.py` | Kahn + deterministic tie-break | `topological_order` | `TopologyTests` | projection only |
| networkx `unweighted.py` | bidirectional shortest path | `shortest_path` | `PathTests` | unweighted only |
| networkx `breadth_first_search.py` | bounded BFS layers | `bounded_walk` | `TraversalTests` | no custom visitors |
| PG `dependency.h` | seven DependencyType codes | not assigned; own syntactic categories | `RelationshipExtractionTests` | static only |
| PG `pg_depend.c` | distinct dep/referenced indexes | forward vs reverse adjacency | `test_forward_reverse_correspondence` | no OIDs |
| PG `parse_cte.c` | recursive vs non-recursive CTE | reserved (not implemented) | — | see Limitations |
| PG `parse_relation.c` | search_path resolution | `Resolver` with known path | `ResolutionTests` | unknown path stays ambiguous |
| PG `tablecmds.c` | FK / partition ops | FK, `partition_of`, `inherits_from` | `RelationshipExtractionTests` | ALTER variants partial |

## Explicit limitations

- CTE visibility (recursive vs sequential) is not implemented; view bodies
  are walked for range/column references without binding scopes.
- Search_path is honoured only when explicitly provided; otherwise
  unqualified names stay ambiguous by design.
- `SELECT *` expansion and column lineage are not resolved.
- Expression coverage is limited to column references and range variables
  found by a generic AST walk.
- Function overload resolution by signature is not performed.
- No schema/state reconstruction across DROP + CREATE beyond declaration
  events; results stay `scope=historical_migrations`.

## Hardening pass (independent audit remediation)

Nine findings from an independent audit were fixed and covered by
`tests/test_graph_hardening.py` (60 tests):

| ID | Finding | Fix |
| --- | --- | --- |
| C01 | Isolated declared objects vanished | `DependencyGraph(edges, declared=...)` keeps declared nodes and tracks `isolated_nodes` |
| C02 | `add()` defaulted to `resolved_static` | Explicit statuses; structural cross references default to `ambiguous`; only intrinsic relations auto-resolve |
| C03 | CTE treated as a persistent table | `_extract_view` collects CTE names and excludes them; records `cte_reference` as unsupported |
| C04 | Overloaded routines collided | `ObjectIdentity.signature`; `()` for zero-arg, `None` for unknown |
| C05 | Impact mixed state/ambiguous edges | `impact_analysis` filters to structural+resolved; state/potential/unresolved reported separately; direct/indirect/path limits |
| C06 | RENAME/SET SCHEMA/typed DROP missing | `_extract_rename`, `_extract_set_schema`, typed `_extract_drop` (`DROP VIEW` never recorded as `DROP TABLE`) |
| C07 | Collector used linear scan | Hash index keyed on (source,target,relation,category,status,columns); evidence frozen at snapshot; Resolver cached |
| C08 | Edge limit applied after extraction | Limits enforced during collection (files, bytes, edges, evidence, declarations); truncation reasons propagated |
| C09 | MCP tools not really tested | `scripts/test_mcp.py` now makes real calls (24 checks); condensation and groups bounded; `coverage_complete` propagated |

### Resolution statuses (expanded)

`resolved_static`, `inferred`, `ambiguous`, `unresolved`,
`external_candidate`, `unsupported`. A structural cross-reference is never
`resolved_static` unless the resolver proved the target; syntactic
presence alone stays `ambiguous`.

### Resource limits

`DEFAULT_LIMITS`: max_depth 8, max_nodes 1000, max_edges 10000,
max_paths 20, max_declarations 50000, max_evidence 100000, max_direct 100,
max_indirect 1000, max_files 10000, max_bytes 64 MiB. Collection stops at
these bounds and reports `truncated` / `truncation_reasons`;
`coverage_complete` is false whenever any bound was hit.

## Release blockers (F01-F08)

| ID | Fix |
| --- | --- |
| F01 | Byte budget checks remaining allowance before each read; oversize file not processed |
| F02 | `limit_edges` folded into collector edge budget before extraction (most restrictive wins) |
| F03 | `potential_limit`/`unresolved_limit`/`state_limit` reported; accumulation stops at cap |
| F04 | Direct-dependents scan shares `max_edges`; investigation budgets coherent |
| F05 | MCP response bounded by UTF-8 bytes with a checked fallback payload |
| F06 | Condensation reports totals and omits edges with unrepresented endpoints |
| F07 | `files_attempted`/`files_scanned`/`files_failed`/`files_skipped`; budget counts attempts |
| F08 | `resolve_query` returns resolved/ambiguous/unknown_target/unsupported/invalid |
