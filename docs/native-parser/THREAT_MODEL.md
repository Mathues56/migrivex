# Native Parser — Threat Model (Phase 03)

Migrivex parses **untrusted SQL text** in a local, offline tool. This is the
threat model for the native parser layer specifically.

## Assets

- The host process (MCP server / CLI) and the user's machine.
- Integrity of analysis results (a false "clean" is worse than a failure).
- The user's environment (variables, files).

## Trust boundaries

1. **SQL input → native library.** SQL is untrusted data. It is never
   interpolated into a command, never `eval`'d, never treated as instructions.
2. **Supervisor → worker.** The wire protocol is JSON over pipes; the worker
   accepts only allow-listed operations. The supervisor validates reply identity
   and framing before trusting a reply.
3. **Worker → OS.** The child is spawned without a shell, with a minimal
   environment, optionally under a job/rlimit memory cap.

## Threats and mitigations

| Threat | Mitigation | Where |
| --- | --- | --- |
| Malicious SQL triggers a native crash | Isolated executor contains it; supervisor restarts; caller gets an error, never a fake result | `worker_supervisor.py` |
| SQL used as a shell/injection vector | SQL is a JSON string field only; `shell=False`; no interpolation | `worker_protocol.py`, `worker_supervisor.py` |
| Consumer sends arbitrary commands | Operation allow-list; unknown op rejected at decode | `worker_protocol.py` |
| Oversized message / memory exhaustion via input | Input byte cap pre-call; message size cap on framing | `limits.py`, `worker_protocol.py` |
| Oversized native output | `max_output_bytes` / `max_scan_bytes` before copying | `parser.py`, `native_loader.py` |
| Path traversal / planted DLL | Explicit path only; no cwd/PATH scan | `native_loader.discover_library` |
| Credential leakage to child | Child env restricted to `_PASS_ENV` allow-list | `worker_supervisor._worker_env` |
| SQL leaked in logs/errors | Error replies carry libpg_query's message, not the input; stderr discarded | `native_worker.py`, `worker_supervisor.py` |
| Reply confusion (answer from another request) | Per-request UUID; reply id must match | `worker_protocol.py` |
| Orphan processes | Job kill-on-close; explicit kill on timeout; pid-alive tests | `worker_supervisor.py` |
| Automatic downloads / network | None anywhere; parser is offline | whole package |
| Silent fallback to pglast | None; failures propagate | `execution_model.py` |

## Out of scope (not defects)

- **DoS via huge *valid* SQL**: bounded by input size and (for isolation) a
  worker memory cap; a determined local user can still spend CPU within those
  bounds. This is a local tool, not a network service.
- **Multi-tenant isolation**: workers run at the same OS privilege as the caller.
  Not a sandbox.
- **Formal memory-safety proof**: see `MEMORY_SAFETY.md`.

## What would change the model

If parsing were ever exposed to remote untrusted input (it is not), the worker
would need to run as a low-privilege user in a container with seccomp, not just a
job object. That is explicitly not this phase.
