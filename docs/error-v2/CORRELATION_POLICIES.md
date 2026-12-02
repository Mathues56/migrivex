# Correlation Policies

Correlation is selective by design. Running every source for every error would
produce matches that cannot inform the condition and would mislead a reader
into thinking more was known than was.

## Per-code policies

Data lives in `error_v2.correlation_policy.POLICIES`. A code absent from the
table falls back to `CLASS_POLICIES`, keyed by its two-character class.

| SQLSTATE | Name | Dimensions |
|---|---|---|
| `42P01` | undefined_table | ast, graph, context |
| `42703` | undefined_column | ast, graph, context |
| `42883` | undefined_function | ast, graph, context |
| `3F000` | invalid_schema_name | ast, context |
| `42P07` | duplicate_table | ast, preflight |
| `42701` | duplicate_column | ast, preflight |
| `42710` | duplicate_object | ast, preflight |
| `23502` | not_null_violation | ast, graph |
| `23503` | foreign_key_violation | ast, graph |
| `23505` | unique_violation | ast, graph |
| `23514` | check_violation | ast, graph |
| `23P01` | exclusion_violation | ast, graph |
| `2BP01` | dependent_objects_still_exist | graph |
| `42501` | insufficient_privilege | security, ast, context |
| `42804` | datatype_mismatch | ast, preflight |
| `42846` | cannot_coerce | ast, preflight |
| `22P02` | invalid_text_representation | ast |
| `22001` | string_data_right_truncation | ast |
| `22003` | numeric_value_out_of_range | ast |
| `42601` | syntax_error | preflight |
| `40001` | serialization_failure | none |
| `40P01` | deadlock_detected | none |
| `25P02` | in_failed_sql_transaction | none |
| `25001` | active_sql_transaction | none |
| `55P03` | lock_not_available | none |
| `57014` | query_canceled | none |

## Class fallbacks

| Class | Dimensions |
|---|---|
| `42` | ast, graph, context |
| `23` | ast, graph |
| `22` | ast |
| `3F` | ast, context |
| `2B` | graph |

## Why some codes consult nothing

A serialization failure, deadlock, failed transaction, lock conflict or
canceled query is a *runtime* condition. A static AST or dependency graph
cannot resolve it: the objects exist, the declarations parse, and the conflict
is between concurrent sessions. Consulting a source would produce a match that
looks informative but says nothing about the condition. The report therefore
carries empty matches and explains the skip.

## Reporting a gap

`CorrelationPolicy.not_run(sqlstate, available)` splits the difference:

- `skipped` - the policy deliberately does not consult this source.
- `unavailable` - the policy would consult it, but the caller did not supply
  it. This is a gap, and it makes coverage incomplete.
