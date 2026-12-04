# Security Policy

## Supported versions

| Version | Supported |
| --- | --- |
| 0.1.x (initial development) | Yes |

## What Migrivex does

Migrivex is a **static** analysis tool.

- It never executes SQL against a database.
- It never opens a database connection.
- It reads SQL migration files from a project directory you point it at.
- It writes only to a per-user data directory (cache and investigation
  memory), never inside the installed package.

## Threat model and residual risks

### Project path isolation

Every project path is resolved with `Path.resolve(strict=True)` and checked
with `is_relative_to`. Files and migration directories that resolve outside
the project root — including through symlinks or Windows junctions — are
rejected or skipped. Tests cover escaping paths via `..` and absolute paths.

Residual risk: a symlink chain that is **retargeted after validation** and
before the read is a classic TOCTOU window. Migrivex reads files immediately
after validation and enforces a size cap, but it does not use file
descriptors pinned with `O_NOFOLLOW`. This is acceptable for a local
developer tool and is documented rather than silently assumed safe.

### Process execution

`migrivex selftest` and `migrivex doctor` start subprocesses:

- `cli.py` runs `sys.executable -m sql_toolkit.<module>` with fixed module
  names. The only user-controlled input is the subcommand's own arguments.
- `docker_doctor.py` calls `shutil.which("docker")` and only runs commands
  from a fixed allow-list (`ALLOWED_COMMANDS`).

Both use `shell=False`, an explicit `timeout`, and an explicit
`check=False` so exit codes are inspected instead of raising.

Bandit reports seventeen low-severity findings: `B404` and `B603` ×2 from the
two fixed subprocess wrappers above; one `B105` false positive for the
`PredicateResult.PASS = "pass"` predicate-classification keyword in
`security_v2/policy_composition.py`; three `B105` false positives in
`context_v3/context_contract.py` where the JSON contract compares a count
mode against the literals `"estimated"` and `"exact"` (tokenizer modes, not
credentials) and uses a `"False"` fallback; two `B105` false positives in
the developer layer where `CheckState.PASS = "pass"` and the display glyph
table use `"pass"` as a state label; one `B105` (the same display-label
class), one `B404` and one `B603` from the MCP doctor, which launches the
packaged server with an explicit argument list, `shell=False`, an inherited
environment and a bounded timeout; and four (`B404`, `B603` ×2, `B607`) from
the CI change detector, which runs Git with an explicit argument list,
`shell=False`, a minimal non-interactive environment and a bounded timeout on
validated revisions. They are intentional and reviewed; they are **not**
suppressed with `# nosec`. The reviewed set is pinned in
`scripts/check_bandit.py` so any new finding fails CI.

Residual risk: `shutil.which` resolves the Docker executable through
`PATH`. An attacker who can place a malicious `docker` earlier on `PATH`
can have it executed by `migrivex doctor`. `doctor` is read-only and
opt-in, and this is documented as a residual risk.

### Local data

- Cache records: JSON, parsed defensively, size-capped.
- Investigation memory: SQLite via parameterised statements.
- Free-text notes are validated against credential patterns (connection
  strings, bearer tokens, password assignments, private keys, JWT-like
  strings) and rejected before storage.

### Secret handling

Migrivex never stores project secrets. It does not read `.env` files and it
does not contact external services. Diagnostics do not echo file contents,
only file names and structural metadata.

## Reporting a vulnerability

Do not open a public issue for a security problem. Contact the maintainer
privately through the repository's security advisory feature:
<https://github.com/Mathues56/migrivex/security/advisories/new>

Please include a minimal reproduction and the affected version. You can
expect an acknowledgement within a reasonable timeframe. There is no bug
bounty programme at this time.
