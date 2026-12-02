# Security Intelligence V2 Limitations

## Analysis scope

Migrivex analyzes supported historical declarations.

It is not a live database security scanner, penetration
testing framework or proof of authorization correctness.

## PostgreSQL coverage

Unsupported statements can interrupt historical replay.

Incomplete historical coverage must not be interpreted
as a complete representation of database state.

Not all PostgreSQL DDL operations are supported.

## Authorization

Declared privileges are not equivalent to effective
permissions.

Role inheritance, ownership, bypass behavior and runtime
authorization are not fully resolved.

## Row Level Security

A permissive policy does not prove effective access.

Complex expressions are not evaluated.

Tenant isolation is not verified.

## Supabase

Live API exposure, managed configuration, JWT claims,
Storage configuration and Realtime configuration are not
independently verified.

## Evidence

Attribute-specific provenance is implemented for supported
function and view security attributes.

Complete provenance for every supported object attribute
is not guaranteed.

## File safety

File reading is intended for trusted local projects.

File identity checks, bounded reads and redirection checks
reduce risk but do not eliminate filesystem race conditions.

Windows metadata comparison differs from Unix.

## Resource limits

Parser input size is bounded.

Declaration preflight occurs after parsing and before
historical state mutation.

Analysis work accounting is an estimate, not an absolute
CPU or memory limit.

Native parser memory is not fully measured by tracemalloc.

Independent ingestion and diagnostic evidence budgets
can increase combined evidence consumption.

## Diagnostic serialization

Response size is bounded.

Temporary serialization memory is not subject to an
absolute independent memory guarantee.

## Release guarantees

Passing tests and static security scans does not establish
the absence of vulnerabilities.

Independent review and real-world validation remain
necessary.
