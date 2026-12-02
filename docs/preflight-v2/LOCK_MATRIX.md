# PostgreSQL Table-Level Lock Conflict Matrix

Source: PostgreSQL documentation, **Explicit Locking → Table-Level Locks**.

Implemented in `src/sql_toolkit/preflight_v2/lock_matrix.py`. The matrix is
immutable and validated by tests for symmetry and for the documented
per-mode conflict counts (1, 3, 5, 6, 5, 7, 7, 8).

Two locks conflict only when held by **different transactions**. A mode
never blocks its own transaction; the "self-conflict" cells below describe
two *different* transactions both holding that mode.

Row-level, advisory and unknown modes are not table modes and are rejected
by `conflicts()` rather than tested against this matrix.

## Modes

Ordered weakest → strongest:

`ACCESS SHARE`, `ROW SHARE`, `ROW EXCLUSIVE`, `SHARE UPDATE EXCLUSIVE`,
`SHARE`, `SHARE ROW EXCLUSIVE`, `EXCLUSIVE`, `ACCESS EXCLUSIVE`.

## Conflict table

`X` = the two modes conflict (different transactions). Blank = compatible.

| Held ↓ / Requested → | AS | RS | RE | SUE | S | SRE | E | AE |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **ACCESS SHARE**          |   |   |   |   |   |   |   | X |
| **ROW SHARE**             |   |   |   |   |   | X | X | X |
| **ROW EXCLUSIVE**         |   |   |   | X | X | X | X | X |
| **SHARE UPDATE EXCLUSIVE**|   |   | X | X | X | X | X | X |
| **SHARE**                 |   |   | X | X |   | X | X | X |
| **SHARE ROW EXCLUSIVE**   |   | X | X | X | X | X | X | X |
| **EXCLUSIVE**             |   | X | X | X | X | X | X | X |
| **ACCESS EXCLUSIVE**      | X | X | X | X | X | X | X | X |

Per-mode conflict counts (row sums): AS 1, RS 3, RE 5, SUE 6, S 5, SRE 7,
E 7, AE 8 — matching the documentation's conflict column.

## Interpretation used by the engine

- **Blocks reads**: the held mode conflicts with `ACCESS SHARE` (what a
  plain `SELECT` takes).
- **Blocks writes**: the held mode conflicts with `ROW EXCLUSIVE` (what
  `INSERT`/`UPDATE`/`DELETE` take).

These two flags are stored per `LockConflict` and are what the engine turns
into `LOCK-CONFLICT-READS` / `LOCK-CONFLICT-WRITES` signals. A signal is a
*documented requirement*, never an observed conflict and never a duration.
