name: Pull request
about: Propose a change to Migrivex
title: ""
labels: ""
assignees: ""
---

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
- [ ] Extracted objects still carry their evidence block.
- [ ] Statement locations still come from `source_location`.

## Verification

Paste the real results of:

    ruff check src scripts tests --force-exclude
    bandit -r src
    migrivex selftest          # expect 93/93
    python scripts/test_mcp.py # expect 11/11
    python -m unittest discover -s tests -v   # expect 52 passing
