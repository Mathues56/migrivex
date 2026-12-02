# Requirement Verification

Core 06 answers, per requirement, "is the information this task needs actually
in the selected context?" This document states exactly how.

## Association is not satisfaction

A requirement is linked by *category* to units (Core 02's requirement links).
That link says "these objects are relevant to this category". It does **not**
say the fact the requirement is about is present.

Core 06 therefore checks the **fact**:

> A requirement is `SATISFIED` only when at least one *selected* unit carries
> a fact matching `(kind, attribute)` from `REQUIREMENT_FACTS`.

A category link with no matching fact returns `UNSATISFIED` with reason
`linked_units_selected_but_no_supporting_fact`.

## Statuses

| Status | Meaning |
| --- | --- |
| `SATISFIED` | A selected unit carries the required fact. |
| `UNSATISFIED` | Units were linked by category but none carries the fact. |
| `PARTIAL` | Reserved for a spec that can be partially met. |
| `AMBIGUOUS` | The target matched more than one object. |
| `UNSUPPORTED` | The category has no fact spec, or cannot be verified from facts. |
| `NOT_APPLICABLE` | The requirement does not apply to this task. |
| `NOT_VERIFIED` | Verification did not run. |

`UNSUPPORTED` is **not** a soft pass. When the model cannot verify a category,
it says so; it never reports it satisfied by absence of a counter-example.

## The fact map

| Category | Required fact `(kind, attribute)` |
| --- | --- |
| `table_definition` | `identity.kind` |
| `object_identity` | `identity.kind` |
| `rls_state` | `security.rls` |
| `policies` | `policy.on_table` |
| `roles` | `authorization.policy_role` |
| `grants` | `authorization.acl` |
| `security_evidence` | `expression.policy_expression` |
| `dependencies` | `dependency.foreign_key` |
| `direct_dependencies` | `dependency.foreign_key` |
| `constraints` | `constraint.constraint` |
| `integrity_evidence` | `constraint.constraint` |
| `columns` | `column.column` |
| `indexes` | `index.index_column` |
| `column_type` | `column_type.type` |

## Categories the model cannot verify

These return `UNSUPPORTED` (`category_is_not_verifiable_within_the_model`):
`graph_coverage`, `budget_statement`, `clarification`, `postgres_version`,
`error_code`, `migration_evidence`, `migration_files`, `migration_statements`,
`historical_state`, `locks`, `lock_modes`, `operations`, `compatibility`,
`compatibility_dimensions`, `diagnostics`, `consolidated_diagnostics`,
`rewrite_status`, `scan_status`, `transaction_context`, `related_migration`,
`related_operation`, `error_evidence`, `error_target`, `error_target_kind`.

## Worked example: RLS enabled but never turned on

A migration creates a policy on `public.orders` and never runs
`ALTER TABLE ... ENABLE ROW LEVEL SECURITY`.

- `policies` → `SATISFIED` (`policy.on_table` present).
- `rls_state` → `UNSATISFIED`: the category link exists, but no
  `security.rls` fact was established. The table has RLS **off** with a policy
  in place — a real security finding, not a satisfied requirement.
- Coverage `requirements` → `PARTIAL`, and a `mandatory_evidence_missing`
  loss is recorded for `TASK-RLS-STATE`.

This is exactly the case Core 05 could not distinguish.
