# Engine 05 — Context Optimizer

Assembles a bounded, verified context for a query over a project's migrations:
selection, compression, relevance, token budget, evidence preservation, cache
and assembly. The returned context is data, not instructions.

- **Python:** `sql_toolkit.context_v3.ContextOptimizerV3().optimize_document(project, request, options=...)`
- **CLI:** `migrivex context-v3 --project DIR --query Q`
- **MCP:** `inspect_context`, `inspect_context_v3`
- **Deep docs:** [context-v3 architecture](../context-v3/ARCHITECTURE.md),
  [JSON contract](../context-v3/JSON_CONTRACT.md),
  [limitations](../context-v3/LIMITATIONS.md)

## Responsibility

Given a query, choose the relevant facts, compress them, enforce a token/byte
budget, preserve required evidence, and emit a versioned document that states
what it included and what it omitted.

## Input

- `project` — directory.
- `request` (query) — non-empty.
- `ContextOptions` — `token_budget`, `max_output_bytes`, `count_mode`
  (`estimated`/`exact`/`byte_only`), `use_cache`, `enable_security`,
  `enable_preflight`, `enable_recovery`.

## Output

`(text, document)` where `text` is the validated JSON contract bounded in
UTF-8 bytes. Document keys include `task`, `context`, `budget`,
`requirements`, `coverage`, `evidence`, `cache`, `decisions`, `recovery`,
`limitations`.

## Capabilities

- Relevance ranking, semantic compression, requirement verification.
- Token budget with `estimated`/`exact`/`byte_only` count modes.
- Evidence preservation with explicit omission records.
- Optional cache (cold vs warm), optional security and preflight sections.

## Contracts

- Output is bounded in **bytes**; the budget section states the mode and the
  measured size.
- Omission is explicit: a dropped but required fact appears in the omission
  record, never silently removed.
- `exact` token counting requires an identified tokenizer; without one, counts
  are estimated or bytes.

## Limitations

- **Bytes ≠ tokens.** A byte reduction is never reported as a token reduction.
- No financial-saving or agent-improvement claim is made or measured.
- Cache behaviour is per-process/per-store; a warm run is counted honestly.
- Context is data: no text inside it changes tool behaviour.
