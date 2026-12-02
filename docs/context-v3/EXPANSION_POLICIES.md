# Context Optimizer V3 — Expansion Policies (Core 03)

A policy is data: a direction, a set of Motor 02 relation names and a depth
bound. The engine applies policies. It never consults a score to choose an
edge type, and it never invents a relation that Motor 02 did not produce.

## Policies by intent

| Intent | Direction | Depth | Relations |
| --- | --- | --- | --- |
| `rls_review` | dependents | 1 | `policy_on`, `policy_expression_reference`, `policy_role`, `rls_enabled`, `rls_disabled`, `rls_forced`, `rls_unforced`, `acl_declaration`, `ownership`, `role_reference` |
| `security_review` | bidirectional | 1 | policy/role/grant relations plus `function_reference` |
| `authorization_review` | bidirectional | 1 | `policy_on`, `policy_role`, `acl_declaration`, `role_reference`, `ownership` |
| `dependency_analysis` | bidirectional | 2 | the object-level relation set (`_OBJECT_RELATIONS`) |
| `migration_preflight` | dependents | 2 | `foreign_key`, `view_references`, `materialized_view_references`, `trigger_on`, `constraint_reference` |
| `integrity_review` | bidirectional | 1 | `foreign_key`, `foreign_key_column`, `constraint_on`, `constraint_reference`, `index_on`, `index_column` |
| `error_investigation` | bidirectional | 1 | the object-level relation set |
| `structural_inspection` | dependents | 1 | the object-level relation set |
| `compatibility_review` | dependents | 1 | the object-level relation set |
| `historical_inspection` | dependents | 1 | `foreign_key`, `view_references`, `policy_on` |

`context_retrieval`, `lock_risk_review`, `general_query` and `unknown`
contribute no expansion. A request with only those intents returns
`expansion_not_requested` rather than guessing a direction.

## Combining several intents

Core 01 can report more than one intent. The policies are combined:

- **direction**: the union — two different directions become
  `bidirectional`;
- **relations**: the union, sorted;
- **depth**: the **smallest** bound wins.

The last rule is the conservative one. A second intent may widen *what* is
looked at, but it may not deepen a walk past what the first intent needed.
Otherwise adding "find dependencies" to an RLS question would silently turn a
one-hop security review into a two-hop project crawl.

The combined policy's `name` joins the contributing names with `+`, in sorted
order, so the report says exactly which rules fired.

## Depth

A caller can pass `depth=N`, which becomes `min(N, policy.max_depth)`. It can
only lower the bound. A negative or non-integer value raises.

## Relation names and the real graph

Every policy lists names from Motor 02's `STRUCTURAL_RELATIONS` /
`STATE_RELATIONS`. A name a particular history does not use matches nothing —
a migration set with no policies has no `policy_on` edges, and the policy is
not an error. `validate_policy_relations` returns the names the graph does use
and the names it does not, so a report can say which were actually applicable.

## Intrinsic relations

`column_reference`, `constraint_on`, `schema_membership`, `index_column`,
`sequence_owned_by` and `partition_of` describe an object's own structure.
Following them expands one table into its own columns and schema, which is
context about the seed rather than a related object. They are kept out of the
object-level relation set so an expansion spends its budget on neighbours,
not on itself.

## Measured effect

See `BENCHMARK_METHODOLOGY.md`. On the synthetic fixtures, the task-aware
policy reached Recall@5 = 1.00 and NDCG@5 = 0.984 against 0.778 / 0.778 for
ranking alone; a fixed generic policy reached 0.889 / 0.884 at the cost of
examining more edges. That is evidence the policy matters, not a claim it is
optimal.
