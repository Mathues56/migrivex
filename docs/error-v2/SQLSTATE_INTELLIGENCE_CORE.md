# SQLSTATE Intelligence Core (Engine 06, Core 02)

Classifies a SQLSTATE against a verified offline catalog. A classification
names the **condition** the server reported; it is not a root cause and not a
confirmation of a database event.

## Reference

Catalog transcribed from PostgreSQL `src/backend/utils/errcodes.txt` at
`REL_17_STABLE` (PostgreSQL 17). `CATALOG_VERSION = "17"`.

## Knowledge states

| Knowledge | Meaning |
| --- | --- |
| `KNOWN_CODE` | an exact condition is catalogued (e.g. `42P01` -> undefined_table) |
| `KNOWN_CLASS` | only the two-character class is catalogued (e.g. `42ZZZ`) |
| `UNKNOWN` | neither code nor class is catalogued |
| `INVALID` | not a valid five-character code |
| `EXTENSION` | a class belonging to an extension (`HV`, `F0`, `P0`, `XX`) |
| `USER_DEFINED` | a user-defined class (`P0`) |

Recognition does **not** imply specialized root-cause support; only the
twenty-six codes in `SPECIALIZED_SUPPORT` do.

## Determinism and offline behaviour

The catalog is static data: no download at runtime, no network. Classification
is a pure lookup, so identical codes always classify identically.

## Extension and user-defined codes

A code in an extension class is recognized as an extension code but is not
given a core condition. A user-defined code (`P0xxx`, raised by `RAISE` in
PL/pgSQL) is recognized as such and never guessed into a PostgreSQL
condition.

## What is *not* claimed

- A SQLSTATE describes a reported condition, not the original event.
- A class match is coarser than a code match and is labelled as such.
- A code absent from this catalog may exist in a newer server or an extension;
  it is reported as `KNOWN_CLASS`/`UNKNOWN`, never invented.
