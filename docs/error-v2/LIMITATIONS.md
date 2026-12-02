# Limitations (Engine 06, Batch 03)

- All eight cores are implemented. Cores 07-08 add diagnostic assembly, the
  versioned JSON contract, the `migrivex diagnose-v2` CLI and the
  `diagnose_error_v2` MCP tool.
- `complete_within_model` means the diagnosis is internally complete for the
  evidence supplied. It does not mean the root cause is confirmed, the live
  database was verified, or the error is resolved.
- The duplicate-key value redaction is narrow, not universal secret
  detection. It removes the literal a `Key (c)=(v)` echo carries; it does not
  find credentials anywhere else in a message.
- A recommendation's link to a hypothesis is asserted only when exactly one
  kept hypothesis shares its category. Otherwise it is reported unlinked
  rather than guessed.
- A parsed error is untrusted input. Structured fields are not authenticated
  and a message is never executed or treated as an instruction.
- A SQLSTATE names a reported condition, not the event that caused it; a
  classification is not a root cause.
- Hypotheses are possibilities. `INFERRED` means nothing confirmed it.
  Multiple hypotheses may remain valid; none is chosen arbitrarily.
- Root-cause analysis uses only the error and any facts the caller supplies.
  It never runs the other engines and never contacts a database, so it cannot
  confirm a live cause.
- Absence of an object from an analyzed history is never proof of absence in
  the database.
- The SQLSTATE catalog is now the complete official PostgreSQL 17 set
  (261 named conditions across 42 classes), transcribed from the same
  `REL_17_STABLE` source. A code from a newer server or an extension is
  reported as `KNOWN_CLASS` or `UNKNOWN`, never invented. The catalog is
  complete for the reference version; this is not a claim of future coverage.
- Identity extraction keeps quoted identifiers whole but does not resolve
  unqualified names to a schema; it never assumes `public`.
- Position values are preserved but meaningful only against the SQL that
  produced the error; when that SQL is absent the position is unresolved.
- Sensitive-data handling is minimization, not sanitization. DETAIL values
  after `Key (...)=` are redacted by default (opt out with
  `ErrorParseLimits(minimize_detail_values=False)`). Message text, HINT and
  other free-text fields are preserved as given. No engine claims universal
  secret detection; a credential inside a free-text message is not guaranteed
  to be removed.
- Correlation reads only reports the caller supplies. An unsupplied source is
  a gap (`source_unavailable`), never a clean zero, and a lexical match is
  never treated as an identity match.
- Transaction, lock and cancellation codes consult no static source: a static
  AST or graph cannot resolve a concurrency conflict. `query_canceled`
  (57014) is not assumed to be `statement_timeout`.
- Resolution recommendations are conditional advice for review, never an
  executable fix, never applied automatically. They preserve least privilege:
  no rule recommends disabling RLS, granting ALL, BYPASSRLS or SUPERUSER.
- Evidence validation checks internal consistency only. `complete_within_model`
  means the stage is coherent within its own model, not that the real database
  was verified. `live_database_verified` is always false.
- Identity resolution never matches by name similarity alone; a bare-name
  fallback is labelled in the hypothesis limitations.
- Evaluation is on synthetic fixtures; no live-database experiments were run.
