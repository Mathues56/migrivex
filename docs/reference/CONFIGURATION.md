# Configuration reference — `migrivex.json`

`migrivex.json` is an optional project file that records the migration
directories Migrivex should analyze. It is parsed as untrusted data, validated,
and never executed. No field is invented here; each is validated by
`src/sql_toolkit/developer/configuration.py`.

## Location and resolution

- Migrivex looks for `migrivex.json` in the **current directory only** (no
  parent-tree search).
- A symlinked config is reported and not read.
- The file is capped at 256 KiB.
- `migrivex init --apply` writes it; it never overwrites an existing file.
- `migrivex config` validates it read-only.

## Fields

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `schema_version` | integer | optional | Schema of this file. Must be an integer when present. Currently `1`. |
| `project_kind` | string | optional | Human label such as `"supabase"` or `"postgres"`. Not interpreted for behaviour. |
| `migration_directories` | array of strings | optional (defaults to `[]`) | Directories, relative to the project root, that hold `.sql` migrations. |

Unknown top-level keys are ignored; no other key changes behaviour.

## Minimal valid example

```json
{
  "schema_version": 1,
  "project_kind": "supabase",
  "migration_directories": ["supabase/migrations"]
}
```

This is the exact shape `migrivex init` proposes for the bundled Demo Shop
(verified with `migrivex init --project examples/demo-shop --json`).

## Path resolution

- `migration_directories` entries are joined to the project root and resolved.
- A path that escapes the project root is rejected by the engines that consume
  it (`resolve_project` refuses "Migration path outside project").
- Directories that no longer exist are reported by `migrivex config` but do
  not silently change the analyzed set.

## Precedence

- An explicit `--project` on the command line always wins over the config.
- An explicit `--migrations` always wins over the config.
- When a config exists and a command needs `--project`, the value is filled
  from the current directory and announced on **stderr** (so JSON on stdout
  stays clean).
- When the config records exactly one migration directory, it is filled as
  `--migrations` for the commands that accept it (`project`, `ast`, `graph`,
  `index`, `inspect`, `diagnose`, `security`, `memory`). Multiple directories
  are **not** injected — the command keeps its own default and you pass
  `--migrations` explicitly.

## Invalid configurations

A present-but-unusable config **blocks** the command (exit `1`) rather than
being ignored:

| Problem | Reported |
| --- | --- |
| Not valid JSON | `Config is not valid JSON: ...` |
| Not a JSON object | `Config must be a JSON object` |
| `schema_version` not an integer | `Config schema_version must be an integer` |
| `migration_directories` not a list of strings | `Config migration_directories must be strings` |
| Exceeds 256 KiB | `Config exceeds size limit` |
| Symlink | `Config is a symlink and is not read` (from `config`) |

`migrivex config` reports a missing config as exit `2` (not an error) and an
invalid one as exit `1`.

## Security constraints

- The config is data, never code: it is not executed and cannot name a command
  to run.
- Only the current directory is read; no upward traversal.
- `migrivex init --apply` writes atomically and refuses to overwrite.
- No credentials, connection strings or tokens are read from the config.
