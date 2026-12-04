# Engine 01 — PostgreSQL AST

Structural extraction from one SQL source, using `pglast` (never regular
expressions). Produces objects and statements with evidence; it never executes
SQL.

- **Python:** `sql_toolkit.postgres_ast.extract(source, filename)`
- **CLI:** `migrivex ast --project DIR analyze`
- **MCP:** `project_summary` (via the project), `preflight_migration` (single file)
- **Deep docs:** [V2 architecture](../V2_ARCHITECTURE_OVERVIEW.md),
  [AST V2 notes](../context-v3/ARCHITECTURE.md)

## Responsibility

Turn migration text into a stable list of declared objects (tables, views,
indexes, functions, triggers, policies, schemas, …) each carrying file, line,
column and offset.

## Input

- `source` — SQL text (UTF-8).
- `filename` — reported in evidence; not opened.

## Output

A dict with `statements`, `objects`, `statement_types`, `coverage`,
`supported_constructs` and `limited_constructs`. Each object:

```json
{
  "kind": "table",
  "name": "public.orders",
  "file": "0001.sql",
  "line": 1,
  "column": 1,
  "offset": 0,
  "statement_type": "CREATE TABLE",
  "evidence": {"location_source": "lexer_token", "reported_offset": 0, "origin": "postgresql_ast"},
  "columns": ["id", "customer_id"],
  "constraints": [{"type": "CONSTR_PRIMARY", "name": null, "columns": ["id"]}]
}
```

## Capabilities

- Tables with columns and constraints, views, materialized views, indexes,
  sequences, functions, triggers, policies, schemas, types, extensions.
- Quoted and mixed-case identifiers; schema qualification.
- Source locations from the lexer, distinguishing a lexer token from a
  reported statement offset.

## Contracts and evidence

Every object carries `file`, `line`, `column`, `offset` and an `evidence`
block stating where the location came from. The `coverage` block states which
object kinds were extracted `full` and which are `limited`.

## Limitations

- **Unsupported statements** are emitted as `kind: "other"` named after the
  pglast statement class (for example `CreateDomainStmt`, `CreateRangeStmt`)
  and listed in `coverage.limited`. They are surfaced, not silently dropped,
  but they do not receive a semantic kind.
- Unqualified DDL keeps its unqualified name (`create table employees` →
  `employees`); schema resolution is the caller's concern.
- Malformed SQL raises a parser error; it is not partially reconstructed.

## Unsupported constructs (examples)

`CREATE DOMAIN`, `CREATE TYPE ... RANGE`, `CREATE COMPOSITE TYPE`, aggregates,
operators, rules, publications, subscriptions, event triggers, foreign tables —
each appears under `limited_constructs`.
