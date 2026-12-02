# Context Optimizer V3 — Token Counting Contract (Core 05)

What a token count in Migrivex means, what it does not, and the ways it can be
wrong.

## Scope of a count

A count here is the tokens in the **rendered context** this core selected. It
is **not** the provider's billed total for a request. A real request also
carries:

- system instructions and tool definitions,
- the message history,
- the response envelope and any JSON framing,
- provider-side tokens the client never sees.

Those are why `provider_equivalent` exists as a flag and why `provider
overhead not included` appears in the limitations of any non-provider count.

## Modes

| Mode | Produced by | Guarantees |
| --- | --- | --- |
| `EXACT` | a `TokenCounter` the caller supplies | a non-negative integer for the exact text rendered |
| `ESTIMATED` | the local estimator | a central value plus a spread; no maximum error is known |
| `UNAVAILABLE` | failure, oversized input, or no method | `tokens` is `None`; never zero |

### Why `UNAVAILABLE` is not zero

A tokenizer that throws, or refuses an input, has told you nothing about the
size. Reporting `0` would let a caller believe a budget was met. The contract
forbids it: an `UNAVAILABLE` count cannot carry a number, and an `EXACT`
count cannot omit one.

## The local estimator

Characters divided by four is not a token count. The estimator here:

1. segments the text into word runs and single punctuation/whitespace
   characters;
2. picks a characters-per-token ratio, ~3.2 for SQL-like text (dense with
   punctuation, dots, snake_case) and ~3.9 for prose;
3. takes the larger of the ratio estimate and a segmentation floor;
4. returns a spread of roughly -25 %/+35 % of the central value.

The spread is a heuristic, not a bound. Text outside the shapes the ratio was
chosen for — a long single identifier, a dense code block — can fall outside
it. The report says so and never presents the estimate as exact.

## Additivity

A tokenizer is not additive. The count of `a + "\n\n" + b` differs from
`count(a) + count(b)` because segmentation can cross the boundary. The engine
therefore measures the **final rendered text** in verification rather than
trusting the sum of per-unit costs.

## Injected exact counting

`InjectedCounter` wraps any callable or object with `count(text)` and records
the capabilities the caller declares. The engine trusts those declarations and
reports them; it does not verify that a supplied encoding equals a provider's
billing tokenizer. A local `tiktoken` encoding is `exact` for its own
encoding and `provider_equivalent = false`.

## Optional tiktoken adapter

`tiktoken_counter(...)` exists so a caller who already has `tiktoken` can get
an exact local count. It is:

- **not** a dependency — importing it without the package raises a clear
  `TokenizationError`;
- **not** allowed to fetch a vocabulary automatically within the count path;
- **not** claimed to be any model's tokenizer.

`adapter_available()` reports whether the import would succeed, so a report
can say which modes were possible on this machine.

## Failure modes and their labels

| Situation | Mode | Number |
| --- | --- | --- |
| empty input | `ESTIMATED` | `0` |
| input over `max_input_bytes` | `UNAVAILABLE` | `None` |
| counter raises | `UNAVAILABLE` | `None` |
| counter returns a non-int or negative | `UNAVAILABLE` | `None` |
| no tokenizer supplied | `ESTIMATED` | central estimate |
| `STRICT_EXACT` without a tokenizer | (engine) `exact_tokenizer_unavailable` | selects nothing |

## What the report must carry

`count_mode`, `encoding`, `method`, and the limitations of that method. A
consumer reading `metrics.count_mode == "estimated"` must not treat the token
figure as a limit that was met; `coverage.token_limit_verified` is `false`
in every such case.
