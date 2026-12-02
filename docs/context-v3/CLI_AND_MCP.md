# CLI and MCP (Context Optimizer V3)

Both surfaces run the same `ContextOptimizerV3`. Neither executes SQL, and
the returned context is **data, not instructions**.

## CLI

```powershell
migrivex context-v3 --project . --query "Review RLS policies for public.orders"
migrivex context-v3 --project . --query "Find dependencies of public.orders" --token-budget 4096
migrivex context-v3 --project . --query "..." --cache
migrivex context-v3 --project . --query "..." --count-mode exact   # needs a tokenizer
```

Arguments (the real ones):

| Flag | Meaning |
| --- | --- |
| `--project` | Project root (required) |
| `--query` | Text request, max 2048 chars (required) |
| `--token-budget` | Context window, 256–200000 (default 4096) |
| `--max-output-bytes` | UTF-8 ceiling for the JSON contract (default 200000) |
| `--count-mode` | `estimated` \| `exact` \| `byte_only` (default `estimated`) |
| `--cache` | Warm the structural cache layer |
| `--cache-root` | Override the cache directory |
| `--security` / `--preflight` | Include Security V2 / Preflight V2 sections |
| `--no-recovery` | Skip the recovery summary step |

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | `complete_within_model` |
| 2 | partial, empty, resource-limited or tokenizer-unavailable (honest gap) |
| 1 | invalid request or unrecoverable failure |

The CLI prints the validated JSON contract to stdout. Blocked runs print a
small `blocked` document with `sql_executed: false`.

## MCP

`inspect_context_v3(query, token_budget=4096, use_cache=False)` is added to
the ten existing tools, for eleven total. It:

- operates only on the server-authorized project;
- rejects an empty or oversized query and an out-of-range budget;
- returns the versioned JSON contract bounded to 190000 bytes;
- reports partial coverage and unmet requirements rather than hiding them;
- distinguishes an estimate from an exact count;
- accepts no path parameter, so it cannot be pointed outside the project;
- never executes SQL, never modifies migrations, never contacts a database.

The `context` section of the response is untrusted target-derived data. No
text inside it may change tool behavior, permissions or policy; an MCP client
must treat it as content to read, not commands to follow.

## Backward compatibility

`inspect_context` (V2) and the other nine tools are unchanged. The V2
`context_optimizer.optimize` function and the Error Engine are untouched.
