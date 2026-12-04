# Developer Experience — Limitations (Phase 01)

- **Import is not function.** `doctor` checks module importability. Only
  `doctor --deep` runs a probe, and even that probe is a single fixed input per
  engine, not an exhaustive functional test.
- **Two engines have deep probes.** `--deep` exercises PostgreSQL AST V2 and
  Error Intelligence V2. Dependency Graph V2, Security V2, Preflight V2 and
  Context Optimizer V3 are import-checked only in this phase.
- **`info` MCP tool discovery depends on a private SDK detail.** Tools are read
  from the built server's tool registry by trying known attribute names. If the
  MCP SDK changes that layout, `info` reports fewer tools rather than guessing.
- **Config is consumed from the current directory only.** As of Phase 02 the
  CLI reads a `migrivex.json` in the working directory to fill in
  `--project`/`--migrations`. It is not searched for up a parent tree, and an
  explicit flag always wins. Commands that do not accept `--project` are
  unaffected.
- **Cache summary is descriptive only.** It reads record headers to report
  schema versions; it does not verify payload integrity beyond parseability.
- **Platform coverage is partial.** Validated on Windows and Linux (CI) and in
  a local isolated install. macOS is untested and not claimed.
- **PyPI is out of scope here.** Availability is not assumed; no publication
  occurs in this phase.
- **Colour support is heuristic.** `NO_COLOR`, `CLICOLOR`, `TERM=dumb`, common
  CI variables and redirection are honoured; other terminal quirks are not.
- **Doctor reports environment truth, not product guarantees.** A `pass` means
  the check ran and its evidence supports the claim, nothing more.
