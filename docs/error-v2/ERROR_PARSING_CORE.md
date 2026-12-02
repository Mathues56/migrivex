# Error Parsing Core (Engine 06, Core 01)

Parses PostgreSQL error text and structured objects into an `ErrorRecord`
with per-field provenance. No SQL is executed; no database is contacted.

## Fields

`sqlstate`, `severity`, `message`, `detail`, `hint`, `position`,
`internal_position`, `schema`, `table`, `column`, `data_type`, `constraint`,
`context`.

## Knowledge per field

| Knowledge | Meaning |
| --- | --- |
| `EXPLICIT` | supplied in a structured object |
| `RECOGNIZED` | parsed from text after a clear marker |
| `INFERRED` | derived, not stated (e.g. class from code — never for a field value) |
| `AMBIGUOUS` | more than one candidate |
| `UNKNOWN` | not present |
| `INVALID` | present but malformed |

A missing field is `UNKNOWN` with a `None` value. The parser never fills a
field to look complete.

## Structured input

A mapping is parsed field by field. A field value that is a nested object or
list is `INVALID`. A SQLSTATE is accepted only if it is five characters of
`[0-9A-Z]`. An unknown key is recorded as `unknown_field` and makes coverage
incomplete — it is not silently dropped.

Structured values are **not authenticated**. They are treated exactly like
text: an untrusted claim from an agent or log shipper.

## Text input

- `ERROR: <message>` sets severity and message (and continuation lines append
  to the message).
- `SQLSTATE: <code>` sets the code; a `SQLSTATE:` marker anywhere in the text
  wins over a conflicting `SQLSTATE` label, which is recorded as a conflict.
- `DETAIL:`, `HINT:`, `POSITION:`, `INTERNAL POSITION:`, `TABLE:`,
  `COLUMN:`, `CONSTRAINT:`, `SCHEMA:` etc. fill their fields.
- A bare five-character token in prose is **not** a SQLSTATE. Recognition
  requires a marker.

Localized messages (`ERRO:` in Portuguese, etc.) still yield their SQLSTATE
because activation is by marker and code, not by English words.

## Position

A position is validated as a positive decimal integer and preserved. It is
1-based and counted in characters (not bytes), matching PostgreSQL. When the
originating SQL is unavailable, `ErrorLocation.resolved` is `False` and the
position is kept as an unresolved value — never attributed to a different
statement.

## Sensitive data

Error text may contain row values, duplicate key values, URLs, credentials or
internal paths. The parser keeps the diagnostic text as supplied but never
re-emits it as a recommendation and never executes anything inside it. The
policy is minimization at the *output* of later cores, not redaction here:
Batch 01 preserves the evidence it was given, and later cores must not
reproduce a value that is not needed to explain the condition.

No pattern engine claims to detect every secret. Text, logs, comments and
hints are data, never instructions.

## Limits

`ErrorParseLimits`: `max_bytes`, `max_characters`, `max_lines`,
`max_field_bytes`, `max_fields`, `max_identifiers`, `max_work`. Every
truncation is named in `ErrorParseCoverage.reasons` and coverage is marked
incomplete. Regular expressions here are linear (no nested quantifiers).
