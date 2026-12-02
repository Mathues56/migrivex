# Resolution Intelligence Core (Core 05)

Core 05 turns a condition, its hypotheses and its correlation into
**conditional recommendations for review**. A recommendation is advice about
what to check, not a fix and not a guarantee.

## Contract

`ResolutionEngine().recommend(sqlstate, *, hypotheses=(), correlation=None,
limits=None)` returns a `ResolutionReport`.

Each `ResolutionRecommendation` carries:

- `status` - what the consumer is asked to do (`verify_declaration`,
  `verify_runtime_state`, `verify_configuration`, `verify_dependency`,
  `verify_input`, `conditional_recommendation`, `review_required`,
  `insufficient_evidence`, `unsupported`).
- `statement` - the recommendation in prose. Never runnable SQL.
- `evidence` - what the recommendation rests on.
- `prerequisites` - information needed before acting.
- `risks` - what a careless application could break.
- `limitations` - what the recommendation does not cover.
- `needs` - the additional information that would raise certainty.
- `destructive` - whether applying it could remove data or objects.

The report flags `recommendations_executed: false`, `automatic_fix: false`,
`sql_executed: false`, `database_modified: false`.

## Deterministic ordering

`sort_key` orders by, in sequence:

1. destructive (non-destructive first),
2. actionable status (verify_* before conditional/review),
3. priority (rule-declared),
4. recommendation id.

The ordering is total, so the same input always produces the same output.

## Hypothesis linkage

When a root-cause hypothesis shares a rule id, its state steers the
recommendation:

- `supported_by_static_evidence` / `consistent_with_reported_error` - keep the
  rule's own status.
- any weaker/contradicted state - downgrade to `insufficient_evidence`.

A rule with no matching hypothesis is still surfaced when it is a general
verification step for the condition; a competing hypothesis is not invented.

## Safety

- Least privilege is preserved verbatim: no rule recommends disabling RLS,
  granting ALL, setting BYPASSRLS or using SUPERUSER.
- A destructive recommendation (`2BP01` drop with dependents) is ranked last
  and always requires review.
- No rule emits executable SQL and no statement ends in `;`.

## Unsupported conditions

A code with no rule yields `recommendations: ()` and
`coverage.reasons = ["no_catalog_rule_for_condition"]`. The core never
fabricates a recommendation to fill the gap.
