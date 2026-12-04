## Summary

Describe the change and the problem it solves.

## Related issue

Closes #

## Type of change

- [ ] Bug fix
- [ ] New capability (static analysis only)
- [ ] Refactor
- [ ] Documentation
- [ ] Packaging / CI

## Safety checklist

- [ ] No SQL is executed and no database is contacted.
- [ ] No `# noqa` or `# nosec` was added to silence a gate.
- [ ] No test was weakened.
- [ ] If the cache payload shape changed, `SCHEMA_VERSION` was bumped.
- [ ] If an engine JSON contract changed, its schema version was bumped.
- [ ] Extracted objects still carry their evidence block.
- [ ] Statement locations still come from `source_location`.
- [ ] Any fixtures added are synthetic (no private migrations or credentials).

## Verification

Paste the real results of:

    python -m compileall -q src/sql_toolkit
    python -m ruff check src tests scripts evaluation
    python scripts/check_bandit.py
    python -m sql_toolkit selftest                 # expect 103/103
    python scripts/test_mcp.py                     # expect ok over 12 tools
    python -m unittest discover -s tests           # expect 2313 passing
    python -m pip check
    python scripts/check_docs.py
