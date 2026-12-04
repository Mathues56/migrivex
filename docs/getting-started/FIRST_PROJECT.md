# First project

A five-minute path from install to your first structural analysis. Uses the
bundled Demo Shop example; no database and no network are needed.

## 1. Check the install

```powershell
migrivex doctor
```

Every check should pass (exit `0`). A warning about `tiktoken` is expected and
harmless.

## 2. See what is installed

```powershell
migrivex info
```

Lists the six engines, the CLI commands and the twelve MCP tools.

## 3. Inspect the example project

```powershell
migrivex project --project examples/demo-shop
```

Prints the discovered migration directory, file count, source bytes and a
fingerprint. The example uses `examples/demo-shop/supabase/migrations`.

## 4. Extract structural facts

```powershell
migrivex ast --project examples/demo-shop
```

Prints declared objects (tables, indexes, policies) with file, line, column and
offset evidence, plus a coverage statement.

## 5. Build the dependency graph

```powershell
migrivex graph --project examples/demo-shop structure
```

Prints nodes and typed edges. `graph --project examples/demo-shop impact --help`
shows the impact traversal.

## 6. Review one candidate migration

```powershell
migrivex preflight-v2 --project examples/demo-shop
```

Analyzes the last migration as a candidate against the rest of the history and
prints the versioned risk/diagnostic JSON.

## 7. Record the configuration (optional)

```powershell
migrivex init --project examples/demo-shop
```

Proposes a `migrivex.json` (preview only). Add `--apply` to write it; it never
overwrites an existing file. Once present, engine commands in that directory
pick up `--project` automatically.

## 8. Configure an MCP client (optional)

```powershell
migrivex mcp setup --client claude-code --project examples/demo-shop
```

Prints a ready-to-paste stdio config (preview only; add `--write FILE` to save a
copy inside the project). See [MCP clients](../developer-experience/MCP_CLIENTS.md).

## What just happened

Every command above is static. Nothing connected to a database, executed SQL or
wrote to your migrations. The output is data you or an agent can reason about.
