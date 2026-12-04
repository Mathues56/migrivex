# Project setup — `migrivex init`

```
migrivex init [--project DIR] [--migrations DIR] [--apply] [--json]
```

Detects the project layout and proposes a minimal `migrivex.json`. Nothing is
written unless `--apply` is given, and an existing config is never overwritten.

## Detection

Layouts are recognised from evidence on disk:

| Kind | Evidence |
| --- | --- |
| `supabase` | a `supabase/migrations` directory |
| `postgres` | any of `migrations`, `db/migrations`, `database/migrations`, `sql/migrations` |
| `loose_sql` | `.sql` files outside the known directories |
| `mixed` | more than one of the above |
| `unknown` | none of the above |

Symlinked migration directories are ignored, so a project cannot be pointed at
another tree through a link.

## The config file

`migrivex.json` is minimal and additive:

```json
{
  "migration_directories": ["supabase/migrations"],
  "project_kind": "supabase",
  "schema_version": 1
}
```

It records what the project actually has, so later commands do not guess.

## The config is consumed (Phase 02)

As of Developer CLI Phase 02 the config is read by the CLI, not just written:

- Engine commands (`project`, `ast`, `graph`, `index`, `inspect`,
  `diagnose`, `security`, `preflight`, `preflight-v2`, `context-v3`,
  `memory`) and `mcp` fill in `--project` from a `migrivex.json` found in the
  **current directory** when `--project` was not given.
- A single recorded migration directory is also passed as `--migrations`
  where the command accepts it; two or more are left ambiguous for you to
  choose.
- An explicit `--project`/`--migrations` always wins.
- A present-but-invalid config stops an engine command (exit 1) rather than
  being trusted.
- Injected values are announced on stderr, so JSON on stdout stays clean.

Inspect the config with:

```
migrivex config [--project DIR] [--json]
```

`config` never repairs or rewrites the file. Exit codes: `0` valid, `2`
missing, `1` present but invalid.

## Preview, then apply

```powershell
migrivex init                 # preview only
migrivex init --apply         # write the file atomically
```

Writes are atomic (write to a temp file in the same directory, then replace),
so an interrupted run never leaves a half-written config.

## Safety

- Migrations are never read for modification and never changed.
- An existing `migrivex.json` is detected and left untouched; `init` reports
  that nothing changed.
- A project with no recognised layout is left untouched; `init` says so rather
  than creating an empty config.
- A malformed existing config is reported, never repaired silently.

## JSON

```json
{
  "project": {
    "root": "C:/work/app",
    "kind": "supabase",
    "migration_directories": ["supabase/migrations"],
    "evidence": ["supabase layout: supabase/migrations"],
    "config_present": false
  },
  "config_path": "C:/work/app/migrivex.json",
  "config_contents": "...",
  "would_create": true,
  "applied": false,
  "reason": null
}
```
