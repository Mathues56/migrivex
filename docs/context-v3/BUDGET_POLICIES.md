# Context Optimizer V3 — Budget Policies (Core 05)

The policies a caller can choose, what each enforces, and how selection
behaves inside it.

## Budget policies

### `STRICT_EXACT`

The context is admitted only against an exact tokenizer the caller supplied.

- No tokenizer → `exact_tokenizer_unavailable`, nothing selected, coverage
  incomplete.
- With a tokenizer → the selected rendering is measured exactly and the limit
  is enforced or the run fails honestly.

Use this when the caller controls the tokenizer and needs the limit to hold.

### `ESTIMATED_WITH_MARGIN` (default without a tokenizer)

- Uses the local estimator.
- Reserves 15 % of the available window as headroom for the estimate's
  uncertainty.
- Reports `token_limit_is_estimated_not_provider_verified` and
  `token_limit_verified = false`.

Use this when no exact tokenizer is available and a best-effort fit is
acceptable, as long as the report says it is an estimate.

### `BYTE_LIMIT_ONLY`

- Enforces the absolute byte limit.
- Does not claim any token limit.
- Reports `only_byte_limit_enforced`.

Use this when the caller has no token budget and only needs a size ceiling.

## The absolute byte limit

Every policy enforces `ContextBudget.byte_limit`, and the engine additionally
clamps it to `BudgetLimits.max_bytes`. Bytes are never exceeded regardless of
token accounting.

## Priority bands

| Band | Source |
| --- | --- |
| `MANDATORY` | a unit carrying a MANDATORY requirement, or one the compressor marked protected |
| `HIGH_PRIORITY` | an evidenced table/policy/view |
| `SUPPORTING` | any other unit with evidence |
| `OPTIONAL` | a unit with no evidence |

## Allocation

Reservation is priority-first: every mandatory unit's cost is set aside before
optional units compete. The remaining budget is split by category weights
derived from the task's intents (for example, an RLS review weighs security
evidence above diagnostics). Multiple intents are summed and normalized, so a
second intent redistributes the same budget, not enlarges it. A category that
does not use its share returns the difference to the next band.

No universal percentages are hard-coded; the weights live in
`budget_allocator.CATEGORY_WEIGHTS` and are relative within one task.

## Selection and adaptivity

Selection walks the priority bands in order. Inside a band it is a stable
deterministic pass; it does **not** rank by mixing a relevance score with a
token cost, because the two are different units and the comparison would
imply a preference the data does not support. A caller who wants density
ranking can use `utility_density(...)` explicitly.

Adaptive representation tries, in order, `STRUCTURED_FULL`, `COMPACT`,
`REFERENCE`, `IDENTITY_ONLY`. A mandatory unit is only ever rendered in full.

## Insufficiency

When mandatory units do not fit:

- the byte and token hard limits are still respected — nothing is exceeded;
- `mandatory_budget_insufficient` is recorded;
- the mandatory requirements not met are listed in `unmet_requirements`;
- coverage is incomplete;
- the mandatory units that did fit are kept, under the documented policy that
  the band is admitted in order.

An incomplete context is never presented as sufficient for the task.

## Verification loop

The final rendering is measured, not summed, because a tokenizer is not
additive. If it is over budget, whole optional units are dropped and the text
re-measured, up to `max_recounts`. A mandatory unit is never dropped by this
loop; if only mandatory units remain and it still does not fit,
`byte_limit_exceeded` (or `token_limit_unverified`) is reported and the run
stops.

## What is measured

Bytes are exact. Tokens are exact only under `STRICT_EXACT` with a supplied
tokenizer; otherwise they are marked `estimated` and the limit is
unverified. The two are reported separately and never conflated.
