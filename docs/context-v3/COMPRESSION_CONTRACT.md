# Context Optimizer V3 — Compression Contract (Core 04)

The guarantees Core 04 makes, and the ones it explicitly does not.

## Guarantees

1. **No new facts.** Every `SemanticFact` originates from AST V2, Motor 02,
   Preflight's reconstructed state or the task classification. The compressor
   never infers a type, a key, a constraint or a relationship.

2. **Identity is preserved exactly.** Kind, schema, name, subobject, signature,
   generation and quoted spelling are carried unchanged. A quoted `"Orders"`
   stays `"Orders"`; `public.orders` and `billing.orders` remain two units.

3. **Absence is not falsity.** A value the engines did not establish is
   `unknown`, never `false`, `0` or an empty string. An absent NOT NULL is
   `not_null = unknown`.

4. **A relationship is not a permission.** A declared policy or grant is
   recorded as declared. The compressor never states that access is granted,
   and never elevates a diagnostic to a proven vulnerability.

5. **Protected facts survive.** A unit with a MANDATORY requirement renders at
   `STRUCTURED_FULL`. If a hard limit prevents it, coverage is incomplete and
   the reason is listed.

6. **Every loss is recorded.** Each removal, narrowing or substitution produces
   a `CompressionLoss` with a kind from a closed set.

7. **Nothing is claimed equivalent.** The output is a representation. It is not
   SQL and makes no claim of semantic equivalence with the migration.

8. **Deterministic.** Identical input produces byte-identical output.

9. **No hidden metadata removal.** The reduction baseline is the full rendering
   of the same units; report metadata is never excluded to inflate the ratio.

## Non-guarantees

- **Not executable.** No rendering parses as SQL; none is intended to.
- **Not complete against the source.** Facts the engines do not extract are
  absent. A compact rendering cannot show what was never parsed.
- **Not a token measurement.** Bytes and characters are reported. Token count
  belongs to Core 05 and may differ by tokenizer.
- **Not a selection.** Every admitted unit appears; `context_selected` is
  false. Choosing what finally reaches the agent is Core 08's decision.
- **Not tuned.** Modes and protection are deterministic rules, not a learned
  policy, and no `k`, `alpha` or threshold is fitted to a dataset.

## Loss kinds

| Kind | Meaning |
| --- | --- |
| `duplicate_fact_removed` | a repeated `(fact, origin)` was dropped |
| `compressed_representation` | the compact rendering shortened a fact |
| `identity_only_rendering` | the unit was reduced to its identity |
| `referenced_to_origin` | the unit points at its evidence site instead of restating it |
| `mandatory_evidence_missing` | a protected fact could not be rendered within limits |
| `unsupported_representation` | a mode the fact could not be shown in |
| `conflicting_fact_preserved` | two facts disagree and both were kept |
| `truncated_by_limit` | a hard limit cut the output |
| `optional_description_omitted` | an optional description was omitted |
| `historical_detail_referenced` | historical detail was replaced by a reference |
| `expression_not_available` | the source does not expose the expression |

`not_available_in_source` exists as a kind so a caller can record that a fact
was never there. The engine itself does not emit it as a *loss of
compression*: it emits it only when marking a fact `unknown`.

## Information classes

| Class | Treatment |
| --- | --- |
| `PROTECTED` | always rendered at a mode that shows facts; never narrowed |
| `COMPRESSIBLE` | may be shortened, never dropped |
| `REFERENCEABLE` | may be replaced by its evidence site |
| `OPTIONAL` | may be omitted and reported as such |
| `UNKNOWN` | kept and marked; never turned into a value |

## Verification

`tests/test_context_v3_compression.py` asserts each of the above: identity
preservation across schemas, generations, quoting and overloads; unknown
versus false; policy separateness; protected-mode behaviour; loss kinds;
byte-budget truncation; determinism; and the payload flags.
