# Migrivex evaluation report

- Migrivex: `0.2.0`
- Parser: `pglast v7.24`
- Python: `3.13.3`
- Platform: `Windows-10-10.0.19045-SP0`
- Evaluation framework: `1.0`

## Real datasets

| Dataset | Tier | Verified | Files | Bytes |
| --- | --- | --- | ---: | ---: |
| supabase_employees | A | yes | 2 | 247 |
| supabase_partitions | B | yes | 3 | 1312 |
| supabase_slack_clone | C | yes | 2 | 7797 |
| supabase_supachat | C | yes | 1 | 10756 |
| supabase_user_management | B | yes | 1 | 2132 |

## Coverage and correctness

### supabase_employees

- **ast**: ok
  - objects: 2, files: 2, limited constructs: none
- **graph**: ok
  - nodes: 9, edges: 7, isolated: 0
- **preflight**: ok
  - status: partial, coverage_complete: False, findings: 10
- **security**: ok
  - status: partial, findings: 0

### supabase_partitions

- **ast**: ok
  - objects: 9, files: 3, limited constructs: none
- **graph**: ok
  - nodes: 24, edges: 35, isolated: 0
- **preflight**: ok
  - status: partial, coverage_complete: False, findings: 14
- **security**: ok
  - status: partial, findings: 0

### supabase_slack_clone

- **ast**: ok
  - objects: 53, files: 2, limited constructs: other
- **graph**: ok
  - nodes: 59, edges: 74, isolated: 3
- **preflight**: ok
  - status: partial, coverage_complete: False, findings: 14
- **security**: ok
  - status: partial, findings: 0

### supabase_supachat

- **ast**: ok
  - objects: 23, files: 1, limited constructs: none
- **graph**: ok
  - nodes: 38, edges: 43, isolated: 4
- **preflight**: ok
  - status: partial, coverage_complete: False, findings: 0
- **security**: ok
  - status: partial, findings: 0

### supabase_user_management

- **ast**: ok
  - objects: 11, files: 1, limited constructs: other
- **graph**: ok
  - nodes: 23, edges: 26, isolated: 0
- **preflight**: ok
  - status: partial, coverage_complete: False, findings: 0
- **security**: ok
  - status: partial, findings: 0

## Synthetic scenarios

| Scenario | Tags | AST objects | Graph edges |
| --- | --- | ---: | ---: |
| D-basic-relations | relations, foreign_key | 3 | 9 |
| D-destructive-change | preflight, data_loss | 2 | 3 |
| D-quoted-identifiers | identifiers, quoting | 1 | 3 |
| D-rls-policy | security, rls | 3 | 5 |
| D-schema-qualification | schema | 3 | 5 |
| D-unsupported-domain | unsupported, limitation | 3 | 3 |

## Performance (median, real datasets)

| Dataset | Engine | Median ms | P95 ms | Peak traced B |
| --- | --- | ---: | ---: | ---: |
| supabase_employees | ast | 2.915 | 3.037 | 15887 |
| supabase_employees | graph | 14.27 | 16.925 | 5262098 |
| supabase_employees | preflight | 17.108 | 19.593 | 133153 |
| supabase_employees | security | 16.196 | 16.248 | 20458 |
| supabase_partitions | ast | 5.221 | 5.352 | 32471 |
| supabase_partitions | graph | 18.835 | 21.475 | 5274694 |
| supabase_partitions | preflight | 29.027 | 31.395 | 175445 |
| supabase_partitions | security | 18.014 | 28.348 | 33571 |
| supabase_slack_clone | ast | 13.8 | 16.526 | 299047 |
| supabase_slack_clone | graph | 29.15 | 37.356 | 5332962 |
| supabase_slack_clone | preflight | 89.776 | 92.408 | 460440 |
| supabase_slack_clone | security | 21.782 | 22.214 | 289513 |
| supabase_supachat | ast | 6.475 | 39.065 | 188570 |
| supabase_supachat | graph | 16.591 | 17.571 | 5254827 |
| supabase_supachat | preflight | 11.051 | 11.123 | 196777 |
| supabase_supachat | security | 13.327 | 13.592 | 193136 |
| supabase_user_management | ast | 4.591 | 5.041 | 86751 |
| supabase_user_management | graph | 12.109 | 16.427 | 5254795 |
| supabase_user_management | preflight | 7.78 | 8.339 | 97201 |
| supabase_user_management | security | 11.945 | 13.359 | 89218 |

> Static analysis of declared text only. No SQL executed, no database contacted. Real and synthetic results are separate populations and are never aggregated into one score.
