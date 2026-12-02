# Context Optimizer V3 — Token Budget Core (Core 05)

Status: implemented. Cores 06–08 remain planned.

Scope: decide what fits a budget, and say exactly what the fit was measured
with. It re-runs none of the earlier engines; it reads the reports they
produced.

```
TaskReport (Core 01)
  + RelevanceReport (Core 02)   -> priority bands
  + ContextGraphReport (Core 03) -> relationships
  + CompressionReport (Core 04)  -> rendered facts + protections
  + ContextBudget (window and reserves, consumer-supplied)
    -> counting method (exact injected / local estimate / unavailable)
    -> category allocation (priority first, then weights)
    -> greedy, group-aware, adaptive selection
    -> final render + verification against bytes and tokens
    -> TokenBudgetReport
```

## Modules

| Module | Responsibility |
| --- | --- |
| `token_model.py` | Contracts: counts, capabilities, profiles, budget, reservations, allocations, decisions, coverage, report. |
| `token_counter.py` | Injected exact counter, local estimator, optional tiktoken adapter. |
| `budget_allocator.py` | Priority-first category allocation and reservations. |
| `budget_selector.py` | Greedy selection, group keys, adaptive modes. |
| `budget_verifier.py` | Measure the final rendering; drop whole units to fit. |
| `token_budget_engine.py` | Pipeline, coverage, metrics, report. |

## Three counting modes, three claims

| Mode | Claim |
| --- | --- |
| `EXACT` | Counted by a tokenizer the caller supplied, for the text actually rendered. |
| `ESTIMATED` | A documented heuristic with a spread; never a provider count. |
| `UNAVAILABLE` | No valid count; the number is `None`, never `0`. |

A failure to tokenize is `UNAVAILABLE`. Zero is produced only for genuinely
empty input, by a method that can say so.

## Three budget policies

| Policy | Behaviour |
| --- | --- |
| `STRICT_EXACT` | Requires an exact tokenizer. Without one it returns `exact_tokenizer_unavailable` and selects nothing — it does not pretend. |
| `ESTIMATED_WITH_MARGIN` | Uses the estimate, reserves 15 % headroom, and states that the provider limit was not verified. |
| `BYTE_LIMIT_ONLY` | Enforces bytes only and says the token limit was not checked. |

The absolute **byte** limit is always enforced, whatever the policy.

## Budget arithmetic

```
available = max(0, context_window
                   - instruction_reserve - history_reserve
                   - tool_reserve - response_reserve
                   - metadata_reserve - safety_margin)
```

No default window is assumed. A caller who does not pass `context_window`
gets no token budget and a report that says so.

## Selection

Mandatory unit first. Then, within each priority band, a deterministic pass
over the units in identity order (never by an incomparable score). Adaptive
representation is tried before omission: a unit that does not fit at
`STRUCTURED_FULL` is offered `COMPACT`, `REFERENCE`, `IDENTITY_ONLY` — except
a mandatory unit, which is only ever rendered in full. Groups (a policy and
its table, a column and its table) are admitted whole or not at all.

The selection is greedy, not optimal. It is bounded and documented; no
global-optimality claim is made.

## Verification

After selection the rendered text is measured again, because a tokenizer is
not additive across a joined string: the count of a concatenation differs
from the sum of its parts. The verifier drops whole optional units until the
rendering fits, within `max_recounts`, and never drops a mandatory unit or a
fragment.

## What the report says

`count_mode`, `token_limit_verified`, `byte_limit_satisfied`, the selected
bytes and tokens, the allocations and reservations, every decision with its
reason, and every omission. `coverage.complete` is false whenever a mandatory
unit did not fit, an optional unit was omitted, a limit was not verified, or
the input was truncated.

## What is not done here

- No provider token count is claimed.
- No token saving from an earlier core is converted into a token claim.
- No persistent cache (Core 07).
- No final MCP envelope (Core 08).
