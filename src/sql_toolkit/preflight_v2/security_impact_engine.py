"""Security Impact Intelligence engine (Engine 04, Core 07).

The engine consumes Motor 03 (Security Intelligence V2) rather than
re-analyzing security. It reviews two isolated snapshots — the historical
migration history and the same history with the candidate migration applied
— and then

1. correlates each candidate operation with the declared security change
   Motor 03 observed for it (RLS, policy, authorization, function, view,
   Supabase, structural, integrity and transaction dimensions),
2. compares the two snapshots' diagnostics into the five documented
   comparison categories,
3. records per-diagnostic evidence, coverage and a single shared budget.

It never assigns a consolidated severity, never claims effective
permissions or tenant isolation and never executes SQL.
"""

from .integrity_model import IntegrityReport
from .limits import build_impact_budget
from .lock_model import LockReport
from .operation_engine import OperationEngine
from .operation_model import OperationKind
from .security_impact_adapter import SecurityImpactAdapter, SecuritySnapshot
from .security_impact_catalog import (
    comparison_rule_id,
    family_for_motor03_rule,
    get_rule,
)
from .security_impact_model import (
    SecurityImpactComparison,
    SecurityImpactCoverage,
    SecurityImpactDirection,
    SecurityImpactEvidence,
    SecurityImpactFinding,
    SecurityImpactKnowledge,
    SecurityImpactLimits,
    SecurityImpactReport,
    SecurityImpactV2Error,
)
from .security_impact_rules import (
    correlate,
    location_index,
    security_objects,
    security_relations,
)

#: Motor 03 diagnostic sources compared by this core.
_COMPARED_SOURCES = ("rls", "object", "change", "supabase")

_MUTATING_KINDS = frozenset({
    OperationKind.ENABLE_RLS,
    OperationKind.DISABLE_RLS,
    OperationKind.FORCE_RLS,
    OperationKind.NO_FORCE_RLS,
    OperationKind.CREATE_POLICY,
    OperationKind.ALTER_POLICY,
    OperationKind.DROP_POLICY,
    OperationKind.GRANT,
    OperationKind.REVOKE,
    OperationKind.DROP_TABLE,
    OperationKind.DROP_COLUMN,
    OperationKind.ALTER_COLUMN_TYPE,
    OperationKind.RENAME_OBJECT,
    OperationKind.RENAME_COLUMN,
    OperationKind.DROP_CONSTRAINT,
    OperationKind.DROP_NOT_NULL,
    OperationKind.OTHER_DDL,
    # Core 02 could not classify the statement, but Motor 03 may still have
    # observed a declared security change. An ingestion gap is not an
    # absence of risk.
    OperationKind.UNRECOGNIZED,
})


class SecurityImpactEngine:
    """Correlate one candidate migration with Motor 03 security results."""

    def __init__(self, limits=None):
        self.limits = (
            SecurityImpactLimits() if limits is None else limits
        )

        if not isinstance(self.limits, SecurityImpactLimits):
            raise TypeError("SecurityImpactLimits required")

    # -- public API -----------------------------------------------------

    def analyze(
        self,
        migrations,
        candidate,
        *,
        postgres_version=None,
        supabase_context=None,
        impact=None,
        integrity=None,
        lock=None,
    ):
        """Analyze one candidate against ``migrations``.

        ``migrations`` is the ordered historical history; ``candidate`` is a
        ``(filename, source)`` pair. ``impact`` (Core 03), ``integrity``
        (Core 05) and ``lock`` (Core 06) are optional reports for the same
        text and only ever *add* correlation facts. ``supabase_context`` is
        an optional Motor 03 ``SupabaseContext``; when omitted, no Supabase
        impact is claimed beyond an explicit unknown.
        """

        migrations = _normalize(migrations)

        filename, source = _normalize_candidate(candidate)

        if any(name == filename for name, _ in migrations):
            raise SecurityImpactV2Error(
                "Candidate filename collides with a historical migration"
            )

        budget = build_impact_budget(self.limits)

        reasons = set()

        adapter = SecurityImpactAdapter(
            self.limits,
            context=supabase_context,
            budget=budget,
            reasons=reasons,
        )

        if budget.remaining("snapshots") < 2:
            reasons.add("snapshots_limit")
            return _empty_report(budget, reasons)

        historical = adapter.historical(migrations)

        proposed = adapter.proposed(migrations, (filename, source))

        operations = _candidate_operations(
            migrations, (filename, source), postgres_version, budget,
            reasons,
        )

        proposed_index = location_index(proposed.entries)

        # Declared security state is the union of both snapshots: a
        # candidate that recreates a table and its policies is still a
        # declared security state, not an absence of one.
        declared = (*historical.entries, *proposed.entries)

        historical_relations = security_relations(declared)
        historical_objects = security_objects(declared)

        findings = self._correlate(
            operations, proposed_index, historical_relations,
            historical_objects, integrity, impact, lock, adapter.context,
            filename, budget, reasons,
        )

        comparisons = self._compare(
            historical, proposed, filename, budget, reasons
        )

        for snapshot in (historical, proposed):
            if not snapshot.summary.complete:
                reasons.add(
                    f"{snapshot.role}_snapshot_incomplete"
                )

                for reason in snapshot.summary.reasons:
                    reasons.add(
                        f"{snapshot.role}:{reason}"
                    )

                findings.extend(
                    _coverage_findings(snapshot, budget, reasons)
                )

        if not operations and not reasons:
            reasons.add("no_candidate_operations")

        coverage = SecurityImpactCoverage(
            complete=not reasons,
            reasons=tuple(sorted(reasons)),
            snapshots_complete=sum(
                1
                for snapshot in (historical, proposed)
                if snapshot.summary.complete
            ),
            snapshots_attempted=2,
            operations_examined=len(operations),
        )

        return SecurityImpactReport(
            findings=tuple(findings),
            comparisons=tuple(comparisons),
            coverage=coverage,
            historical=historical.summary,
            proposed=proposed.summary,
            resources=budget.snapshot(),
        )

    # -- correlation ----------------------------------------------------

    def _correlate(
        self, operations, proposed_index, relations, objects, integrity,
        impact, lock, context, filename, budget, reasons,
    ):
        findings = []

        for operation in operations:

            if not budget.reserve("operations"):
                reasons.add("operations_limit")
                break

            if not budget.reserve("work"):
                reasons.add("work_limit")
                break

            if operation.kind not in _MUTATING_KINDS:
                continue

            correlated = tuple(
                correlate(
                    operation,
                    proposed_index=proposed_index,
                    historical_relations=relations,
                    historical_objects=objects,
                    integrity=integrity,
                    impact=impact,
                    lock=lock,
                    context=context,
                )
            )

            for item in correlated:
                if not budget.reserve_many(
                    rules=1,
                    comparisons=1,
                    findings=1,
                    evidence=max(1, len(item.motor03_evidence)) + 1,
                ):
                    reasons.add("findings_limit")
                    return findings

                finding = _finding(
                    item, operation, filename, budget, reasons
                )

                if finding is not None:
                    findings.append(finding)

        return findings

    # -- comparison -----------------------------------------------------

    def _compare(self, historical, proposed, candidate_filename, budget,
                 reasons):
        results = []

        for source in _COMPARED_SOURCES:
            historical_entries = historical.entries_for_source(source)
            proposed_entries = proposed.entries_for_source(source)

            if not historical_entries and not proposed_entries:
                continue

            comparable = (
                historical.comparable(source)
                and proposed.comparable(source)
            )

            results.extend(
                _compare_source(
                    source,
                    historical_entries,
                    proposed_entries,
                    comparable,
                    budget,
                    reasons,
                    candidate_filename,
                )
            )

        return results


# ---------------------------------------------------------------------------
# comparison helpers
# ---------------------------------------------------------------------------

def _entry_identity(entry):
    identity = entry.finding.identity

    return (
        str(entry.source),
        entry.finding.rule_id,
        identity.kind,
        identity.schema or "",
        identity.name,
        identity.signature is not None,
        identity.signature or (),
        identity.generation or 0,
        str(entry.direction or ""),
    )


def _entry_strict(entry):
    return (
        _entry_identity(entry),
        entry.finding.message,
        str(entry.finding.severity),
        str(entry.finding.kind),
        tuple(
            sorted(
                (
                    evidence.file,
                    evidence.line,
                    evidence.column,
                    evidence.offset,
                    evidence.statement_type,
                )
                for evidence in entry.finding.evidence
            )
        ),
    )


def _compare_source(
    source, historical_entries, proposed_entries, comparable,
    budget, reasons, candidate_filename,
):
    primary = _primary_rule(source)

    if primary is None:
        reasons.add(f"{source}:lowering_not_modelled")
        return []

    historical_groups = _group(historical_entries)
    proposed_groups = _group(proposed_entries)

    identities = sorted(
        set(historical_groups) | set(proposed_groups),
        key=str,
    )

    results = []

    def emit(category, entries, message):
        if not budget.reserve_many(
            rules=1,
            comparisons=1,
            findings=1,
            evidence=max(1, len(entries)),
        ):
            reasons.add("comparisons_limit")
            return False

        results.append(
            _comparison_finding(
                source, category, entries, message,
                candidate_filename, comparable,
            )
        )

        return True

    for identity in identities:
        before = historical_groups.get(identity, ())
        after = proposed_groups.get(identity, ())

        rule_id = identity[1]

        if before and not after:
            category = (
                "NO_LONGER_OBSERVED"
                if comparable
                else "INCONCLUSIVE_COMPARISON"
            )

            message = (
                f"{rule_id} is no longer observed; this is not proof that "
                "the underlying condition was fixed."
                if comparable
                else (
                    f"{rule_id} is not observed in the proposed snapshot, "
                    "but a snapshot is incomplete for this source."
                )
            )

            if not emit(category, before, message):
                return results

        elif after and not before:
            if not emit(
                "NEW_POTENTIAL_RISK",
                after,
                f"{rule_id} appears only in the proposed snapshot.",
            ):
                return results

        else:
            before_strict = {_entry_strict(entry) for entry in before}
            after_strict = {_entry_strict(entry) for entry in after}

            if before_strict == after_strict:
                if not emit(
                    "EXISTING_POTENTIAL_RISK",
                    (*before, *after),
                    f"{rule_id} is declared in both snapshots.",
                ):
                    return results

            elif not emit(
                "CHANGED_FINDING",
                (*before, *after),
                f"{rule_id} changed between both snapshots.",
            ):
                return results

    return results


def _group(entries):
    groups = {}

    for entry in entries:
        groups.setdefault(
            _entry_identity(entry), []
        ).append(entry)

    return {key: tuple(value) for key, value in groups.items()}


def _primary_rule(source):
    family = {
        "rls": "RLS",
        "object": "FUNCTION",
        "change": "POLICY",
        "supabase": "SUPABASE",
    }.get(source)

    return family


def _comparison_finding(
    source, category, entries, message, candidate_filename, comparable,
):
    family = _family_for_source_entries(source, entries)

    rule_id = comparison_rule_id(family, category)

    if rule_id is None:
        rule_id = "SECIMPACT-COVERAGE-001"

    reference = entries[0]

    evidence = _evidence_for_entries(
        entries, candidate_filename
    )

    knowledge = SecurityImpactKnowledge.KNOWN

    if category == "INCONCLUSIVE_COMPARISON":
        knowledge = SecurityImpactKnowledge.INCONCLUSIVE

    elif category == "NO_LONGER_OBSERVED":
        knowledge = SecurityImpactKnowledge.INFERRED

    direction = _entry_direction(reference)

    severity = str(reference.finding.severity)

    rule = get_rule(rule_id)

    return SecurityImpactFinding(
        rule_id=rule_id,
        dimension=(
            "comparison" if rule is None else rule.dimension
        ),
        direction=direction,
        knowledge=knowledge,
        subject=_subject_of(reference),
        statement_index=-1,
        message=message,
        comparison=SecurityImpactComparison(category),
        motor03_rule=reference.finding.rule_id,
        motor03_severity=severity,
        conditions=(
            f"source:{source}",
            f"comparable:{str(comparable).lower()}",
        ),
        limitations=(
            () if rule is None else rule.limitations
        ),
        evidence=evidence,
        dependencies=(),
    )


def _family_for_source_entries(source, entries):
    for entry in entries:
        family = family_for_motor03_rule(entry.finding.rule_id)

        if family is not None:
            return family

    return _primary_rule(source)


def _entry_direction(entry):
    value = entry.direction

    if value is not None:
        name = str(value).upper()

        if name == "POTENTIAL_WEAKENING":
            return SecurityImpactDirection.POTENTIAL_WEAKENING

        if name == "POTENTIAL_STRENGTHENING":
            return SecurityImpactDirection.POTENTIAL_STRENGTHENING

        return SecurityImpactDirection.REVIEW_REQUIRED

    if str(entry.finding.kind) == "potential_risk":
        return SecurityImpactDirection.REVIEW_REQUIRED

    return SecurityImpactDirection.REVIEW_REQUIRED


def _subject_of(entry):
    identity = entry.finding.identity

    if identity.schema:
        return f"{identity.kind}:{identity.schema}.{identity.name}"

    return f"{identity.kind}:{identity.name}"


def _evidence_for_entries(entries, candidate_filename):
    evidence = []

    for entry in entries:
        for item in entry.finding.evidence:
            evidence.append(
                SecurityImpactEvidence(
                    file=item.file,
                    line=item.line,
                    column=item.column,
                    offset=item.offset,
                    statement_kind=item.statement_type,
                    origin=(
                        "candidate"
                        if item.file == candidate_filename
                        else "historical"
                    ),
                    motor03_rule=entry.finding.rule_id,
                    motor03_source=str(entry.source),
                    generation=entry.finding.identity.generation,
                )
            )

    return tuple(dict.fromkeys(evidence))


# ---------------------------------------------------------------------------
# finding helpers
# ---------------------------------------------------------------------------

def _finding(item, operation, filename, budget, reasons):
    rule = get_rule(item.rule_id)

    if rule is None:
        raise SecurityImpactV2Error(
            f"Unknown security impact rule: {item.rule_id}"
        )

    evidence = _evidence(
        item, operation, filename, budget, reasons
    )

    return SecurityImpactFinding(
        rule_id=item.rule_id,
        dimension=rule.dimension,
        direction=item.direction,
        knowledge=item.knowledge,
        subject=item.subject,
        statement_index=(
            -1
            if operation.evidence is None
            else operation.evidence.statement_index
        ),
        message=item.message,
        motor03_rule=item.motor03_rule,
        motor03_severity=item.motor03_severity,
        conditions=item.conditions,
        limitations=item.limitations,
        evidence=evidence,
        dependencies=item.dependencies,
    )


def _evidence(item, operation, filename, budget, reasons):
    evidence = []

    if operation.evidence is not None:
        evidence.append(
            SecurityImpactEvidence(
                file=operation.evidence.file,
                line=operation.evidence.line,
                column=operation.evidence.column,
                offset=operation.evidence.offset,
                statement_kind=operation.evidence.statement_type,
                origin="candidate",
            )
        )

    for entry in item.motor03_evidence:
        for source in entry.finding.evidence:
            if not budget.reserve("evidence"):
                reasons.add("evidence_limit")
                return tuple(evidence)

            evidence.append(
                SecurityImpactEvidence(
                    file=source.file,
                    line=source.line,
                    column=source.column,
                    offset=source.offset,
                    statement_kind=source.statement_type,
                    origin=(
                        "candidate"
                        if source.file == filename
                        else "historical"
                    ),
                    motor03_rule=entry.finding.rule_id,
                    motor03_source=str(entry.source),
                    generation=entry.finding.identity.generation,
                )
            )

    return tuple(dict.fromkeys(evidence))


def _coverage_findings(snapshot, budget, reasons):
    """Record an incomplete Motor 03 snapshot as a declared limitation."""

    if not snapshot.entries:
        return ()

    rule_id = (
        "SECIMPACT-COVERAGE-003"
        if snapshot.role == "proposed"
        else "SECIMPACT-COVERAGE-001"
    )

    rule = get_rule(rule_id)

    if rule is None:
        return ()

    if not budget.reserve_many(
        rules=1, findings=1, evidence=1
    ):
        reasons.add("findings_limit")
        return ()

    entry = snapshot.entries[0]

    origin = (
        "candidate" if snapshot.role == "proposed" else "historical"
    )

    evidence = tuple(
        SecurityImpactEvidence(
            file=item.file,
            line=item.line,
            column=item.column,
            offset=item.offset,
            statement_kind=item.statement_type,
            origin=origin,
            motor03_rule=entry.finding.rule_id,
            motor03_source=str(entry.source),
            generation=entry.finding.identity.generation,
        )
        for item in entry.finding.evidence
    )

    return (
        SecurityImpactFinding(
            rule_id=rule_id,
            dimension=rule.dimension,
            direction=SecurityImpactDirection.UNKNOWN,
            knowledge=SecurityImpactKnowledge.INCONCLUSIVE,
            subject=f"snapshot:{snapshot.role}",
            statement_index=-1,
            message=(
                f"The {snapshot.role} Motor 03 snapshot is incomplete: "
                + ", ".join(snapshot.summary.reasons)
            ),
            conditions=(
                f"snapshot:{snapshot.role}",
                "motor03_incomplete",
            ),
            limitations=rule.limitations,
            evidence=evidence,
        ),
    )


# ---------------------------------------------------------------------------
# plumbing
# ---------------------------------------------------------------------------

def _candidate_operations(migrations, candidate, postgres_version, budget,
                          reasons):
    report = OperationEngine().analyze(
        (*migrations, candidate),
        postgres_version=postgres_version,
    )

    if not report.complete:
        for reason in report.reasons:
            reasons.add(f"operations:{reason}")

    filename = candidate[0]

    operations = []

    for operation in report.operations:
        evidence = operation.evidence

        if evidence is None or evidence.file != filename:
            continue

        if not budget.reserve("operations"):
            reasons.add("operations_limit")
            return tuple(operations)

        operations.append(operation)

    return tuple(operations)


def _normalize(migrations):
    if migrations is None:
        return ()

    normalized = []

    for item in migrations:
        if (
            not isinstance(item, tuple)
            or len(item) != 2
            or not isinstance(item[0], str)
            or not item[0]
            or not isinstance(item[1], str)
        ):
            raise SecurityImpactV2Error(
                "Migrations must be (filename, source) pairs"
            )

        normalized.append(item)

    return tuple(normalized)


def _normalize_candidate(candidate):
    if (
        not isinstance(candidate, tuple)
        or len(candidate) != 2
        or not isinstance(candidate[0], str)
        or not candidate[0]
        or not isinstance(candidate[1], str)
    ):
        raise SecurityImpactV2Error(
            "Candidate must be a (filename, source) pair"
        )

    return candidate


def _empty_report(budget, reasons):
    """No snapshot was attempted; report the budget refusal explicitly."""

    coverage = SecurityImpactCoverage(
        complete=False,
        reasons=tuple(sorted(reasons)),
        snapshots_complete=0,
        snapshots_attempted=0,
        operations_examined=0,
    )

    return SecurityImpactReport(
        coverage=coverage,
        resources=budget.snapshot(),
    )


__all__ = [
    "IntegrityReport",
    "LockReport",
    "SecurityImpactEngine",
    "SecuritySnapshot",
]
