# Benchmark Methodology (Engine 06)

`scripts/benchmark_error_intelligence_v2.py` runs twelve scenarios defined in
the script, with expectations declared before running:

1. structural simple, 2. structured object, 3. multiline, 4. integrity,
5. authorization, 6. type, 7. transaction, 8. unknown code, 9. ambiguous
context, 10. contradictory evidence, 11. large input, 12. budget pressure.

Measured per scenario: parse / classify / hypothesis latencies, total time,
traced peak Python memory, hypotheses produced, rules examined, truncation.
Medians over repeated runs.

## Recorded on this machine (2026-12-02, 5 repeats)

| Scenario | Total median | Hypotheses | Truncated |
| --- | --- | --- | --- |
| structural_simple | ~2.0 ms | 3 | no |
| structured_object | ~1.9 ms | 3 | no |
| multiline | ~1.7 ms | 2 | no |
| integrity | ~1.5 ms | 1 | no |
| authorization | ~1.8 ms | 2 | no |
| type_error | ~1.5 ms | 1 | no |
| transaction | ~1.5 ms | 1 | no |
| unknown_code | ~1.4 ms | 0 | no |
| ambiguous_context | ~1.9 ms | 3 | no |
| contradictory_evidence | ~1.6 ms | 3 | no |
| large_input | ~12.6 ms | 1 | yes (byte limit) |
| budget_pressure | ~1.5 ms | 1 | no |

All expectations met. No real-database root-cause accuracy is claimed; this
measures the static pipeline only. The large-input row is slower because it
parses and bounds a 5000-line message; it reports truncation rather than
processing unboundedly.


---

# Batch 02: Cores 04-06

`scripts/benchmark_error_correlation_v2.py` runs sixteen scenarios through the
integrated six-core flow, with expectations declared before running:

1. undefined_table, 2. undefined_column, 3. undefined_function, 4. foreign_key,
5. unique_violation, 6. not_null, 7. permission_denied, 8. type_mismatch,
9. deadlock, 10. query_canceled, 11. migration_duplicate, 12. incomplete_history,
13. dependent_objects, 14. contradictory_evidence, 15. ambiguous_identities,
16. budget_pressure.

Each expectation is a property of the static pipeline: whether a dimension is
consulted, whether a recommendation is produced and with which category,
whether the destructive rule is ranked last, whether least privilege is
preserved and whether `57014` avoids a timeout claim. Measured: total latency
median, traced peak memory, recommendation count, correlation match count and
whether evidence coverage completed. The script exits non-zero if any
expectation is not met.

No resolution rate, root-cause accuracy or live-database claim is made. The
ground truth is what the pipeline is designed to do, not whether it fixes an
error.
