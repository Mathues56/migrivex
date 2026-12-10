# Native Parser — Worker Protocol (Phase 03)

One JSON object per line over the worker's stdin/stdout. No pickle, no eval, no
command execution.

## Request (supervisor → worker)

```json
{"v": 1, "id": "<uuid>", "op": "parse_json", "sql": "SELECT 1;"}
```

| Field | Rule |
| --- | --- |
| `v` | must equal `PROTOCOL_VERSION` (1) |
| `id` | non-empty string; echoed in the reply |
| `op` | one of the allow-list below |
| `sql` | string; **untrusted data**, never an instruction |

### Allow-listed operations

`parse_json`, `parse_ast`, `scan`, `split`, `fingerprint`, `is_utility`, `ping`,
`shutdown`. Anything else is rejected at decode time.

`parse_ast` returns a compact summary (class name, `stmt_location`, `stmt_len`)
per statement — enough to prove a complete parse, without serialising the whole
typed tree across the pipe.

## Reply (worker → supervisor)

Success:

```json
{"v": 1, "id": "<uuid>", "ok": true, "result": "{\"version\":170007}"}
```

Failure:

```json
{"v": 1, "id": "<uuid>", "ok": false,
 "error": {"kind": "parse", "message": "...", "cursorpos": 5}}
```

`kind` is one of `parse`, `native`, `protocol`, `internal`, `serialization`.
The supervisor raises `NativeParseError` for `parse` and `WorkerError`
otherwise. **It never treats an error as a partial result.**

## Framing rules

- One message per line, `\n` terminated.
- A line longer than `MAX_MESSAGE_BYTES` (8 MiB) is a protocol violation.
- A request that is not valid UTF-8, not valid JSON, or not a JSON object is
  rejected.
- The worker exits (code 2) on a framing error; it does not resynchronise.

## Identity

Each request carries a fresh UUID; the reply must echo it. A mismatched id is a
`ProtocolError` — the supervisor does not accept a reply it did not ask for.

## Data handling

- SQL is carried as a JSON string, so any Unicode (including NUL, as `\u0000`)
  survives transport intact.
- Error replies contain libpg_query's message and a cursor position, **not** the
  input SQL. The worker's stderr is discarded by the supervisor, so a stray
  diagnostic cannot corrupt the protocol channel.
- The child runs with a minimal environment (allow-listed variables only).

## Versioning

A missing or wrong `v` is rejected. Bumping `PROTOCOL_VERSION` is a breaking
change; the supervisor and worker must match.
