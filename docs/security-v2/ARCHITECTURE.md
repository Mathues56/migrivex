# Security Intelligence V2

## Status

Implemented for the Migrivex release 0.2.0 development cycle.

## Purpose

Static analysis of declared PostgreSQL security configuration
and historical migration changes.

The engine does not execute SQL or connect to a database.

## Architecture

### 1. Security State Core

- Explicit object identities.
- Object generation tracking.
- Historical state transitions.
- Resource accounting.
- Conservative handling of incomplete migrations.

### 2. Authorization Core

- Role declarations.
- Role attributes.
- Membership declarations.
- Object and column privileges.
- Default privilege declarations.

### 3. RLS Semantic Core

- Policy lifecycle tracking.
- Policy command and mode classification.
- Literal expression classification.
- Bounded predicate composition.
- Conservative RLS diagnostics.

### 4. Object Security Core

- Function security attributes.
- Search path declarations.
- View security attributes.
- Materialized view observations.
- Attribute-specific evidence provenance.

### 5. Supabase Security Core

- Environment profile classification.
- Declared API exposure context.
- Storage security observations.
- Realtime security observations.
- Managed role and tenant isolation review.

### 6. Security Change Core

- Historical security transitions.
- Potential weakening observations.
- Potential strengthening observations.
- Changes requiring manual review.

### 7. Diagnostic Core

- Central catalog of 44 diagnostic rules.
- Rule source consistency.
- Finding deduplication.
- Current and historical finding separation.
- Deterministic serialization.
- Bounded response size.
- Structural JSON validation.

### 8. Validation Core

- Historical migration ingestion.
- Independent ingestion and diagnostic budgets.
- Bounded analysis work estimates.
- Explicit partial analysis status.
- Response contract validation.

## Interfaces

### CLI

    python -m sql_toolkit.security_v2.cli --help

### MCP

Tool:

    inspect_security_v2

Parameters:

- profile
- limit

The tool uses the authorized project directory.
It does not accept arbitrary project paths.

## Safety properties

- No intentional SQL execution.
- No database modification.
- No live permission verification.
- No automatic security remediation.
- No new production dependencies introduced by hardening.

## Release status

Final distribution, benchmark and independent audit
results must be recorded before release approval.
