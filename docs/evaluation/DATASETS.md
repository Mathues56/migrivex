# Datasets

Every real dataset is pinned to a commit and a content hash. The framework
verifies the hash before any engine reads the files. No private project and no
Revenye migration is used.

## Source

All real datasets are published **Supabase** examples.

- **Repository:** https://github.com/supabase/supabase
- **License:** Apache License 2.0 (verified in the repository `LICENSE`).
- **Pinned commit:** `9a27a1542c690287bc31d00e608e6609fc1a120a`.
- **Ordering:** lexicographic by migration filename.
- **Access:** the framework reads a **local checkout**; it never clones at
  evaluation time.

Only directories that actually contain `supabase/migrations/*.sql` were
selected after inspecting the real files. No project is assumed to use
PostgreSQL migrations without checking.

## Inclusion criteria

- Public, permissively licensed (Apache-2.0 or MIT).
- Ships real `.sql` migration files under a `.../migrations/` directory.
- Small enough to read and review by hand for ground truth.
- Covers a spread of constructs: identity columns, partitioning, RLS/policies,
  foreign keys, wide schemas.

## Exclusion criteria

- Private repositories.
- Projects whose "migrations" are only ORM-generated Python/Ruby (no SQL).
- Vendored dumps without a versioned history.
- Revenye migrations.

## Selected datasets

| Name | Tier | Files | Bytes | SHA-256 (prefix) | Directory |
| --- | --- | ---: | ---: | --- | --- |
| supabase_employees | A | 2 | 247 | `f6a7202c613a9695` | `examples/database/employees/supabase/migrations` |
| supabase_partitions | B | 3 | 1312 | `94aae52ce8502c32` | `examples/enterprise-patterns/partitions/supabase/migrations` |
| supabase_user_management | B | 1 | 2132 | `5e212e541fe26e64` | `examples/user-management/nextjs-user-management/supabase/migrations` |
| supabase_slack_clone | C | 2 | 7797 | `e9c535b4f21559c6` | `examples/slack-clone/nextjs-slack-clone/supabase/migrations` |
| supabase_supachat | C | 1 | 10756 | `1c54a708f00aed2c` | `examples/enterprise-patterns/supachat/supabase/migrations` |

Full hashes and characteristics are in `evaluation/manifests/*.json`.

## SQL characteristics (read from the files)

- **employees** — `CREATE TABLE IF NOT EXISTS` with `identity` column;
  `ALTER TABLE ... ADD COLUMN`.
- **partitions** — `PARTITION BY RANGE` / `BY LIST` / `BY HASH`, partition
  children (`PARTITION OF ... FOR VALUES ...`), composite primary keys.
- **user_management** — RLS (`ENABLE ROW LEVEL SECURITY`), three `CREATE
  POLICY`, a `security definer` trigger function, `references auth.users`.
- **slack_clone** — five related tables, several `FOREIGN KEY` references,
  RLS and policies.
- **supachat** — broad schema in a single migration (chats, messages, app
  schema), indexes and policies.

## Known dataset limitations

- These are **examples**, not production schemas with years of history. They
  are honest but small.
- Supabase's managed `auth` schema is referenced (`auth.users`) but not
  declared in these files; objects that depend on it cannot be fully
  reconstructed.
- Single-file datasets (supachat, user_management) give the Preflight engine
  only a thin history, which it reports as `coverage_complete: false`.

## Synthetic (Tier D)

Synthetic scenarios live in `evaluation/scenarios/synthetic.json` and are our
own text; they are not a dataset population and are never merged with the real
results. They exist to exercise limitation and failure paths the real examples
do not cover (unsupported domains, malformed input, destructive candidates).

## Re-fetching a dataset (reproducibly)

```bash
git clone --depth 1 --filter=blob:none --sparse \
  https://github.com/supabase/supabase checkout
cd checkout && git sparse-checkout set examples
git checkout 9a27a1542c690287bc31d00e608e6609fc1a120a
```

Then run `python -m evaluation.run --checkout checkout`. A hash mismatch fails
the manifest check and is reported as `verified: false`; the result is not
trusted.
