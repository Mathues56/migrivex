# CLI and MCP (Engine 06, Cores 07-08)

## CLI

```
migrivex diagnose-v2 [options]
```

Static diagnosis of one reported PostgreSQL error. Never executes SQL and
never contacts a database.

| Option | Meaning |
| --- | --- |
| `--sqlstate CODE` | Five-character SQLSTATE. |
| `--message TEXT` | Error message text. |
| `--target NAME` | `schema.table` or `table`. |
| `--schema`, `--table`, `--column`, `--constraint` | Structured identity fields. |
| `--severity SEVERITY` | Reported severity. |
| `--structured PATH` | JSON object with error fields. |
| `--max-output-bytes N` | Diagnostic envelope in bytes (512..200000). |
| `--json` | Accepted for symmetry; the output is always the JSON contract. |

Examples:

```powershell
migrivex diagnose-v2 --sqlstate 42P01 --target public.orders
migrivex diagnose-v2 --sqlstate 23505 --target public.orders --json
```

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Diagnosis complete within the model. |
| `2` | Partial, unsupported or resource-limited — an honest gap, not a failure. |
| `1` | Invalid request or unrecoverable failure. |

`migrivex diagnose` (the V1 command) is unchanged.

## MCP

```
diagnose_error_v2(sqlstate=None, message=None, target=None) -> str
```

This is the twelfth registered tool. The eleven existing tools are preserved.

The tool:

- takes **no** project or file path — it operates on the authorized project
  only;
- rejects an empty payload, a SQLSTATE that is not exactly five
  alphanumerics, a message larger than 16 KiB, and an out-of-range response
  limit;
- reads the authorized project's migrations as AST evidence, so a table the
  history declares can contradict the "not declared" hypothesis;
- treats the error message as untrusted data: it is parsed and bounded,
  never executed and never treated as an instruction;
- minimises duplicate-key values (see `ERROR_PARSING_CORE.md`);
- never executes SQL, never connects to a database and never applies a
  recommendation.

The response is exactly the diagnostic contract document, with
`project_sources` added. A blocked request returns a minimal
`invalid_request` envelope.

### Static adapter API

```python
from sql_toolkit.error_v2.mcp_adapter import diagnose_error_v2

document = diagnose_error_v2(root, sqlstate="42P01", target="public.orders")
```
