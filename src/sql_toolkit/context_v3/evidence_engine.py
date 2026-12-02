"""Evidence Preservation engine (Context Optimizer V3, Core 06).

Pipeline:

    TaskReport (Core 01) + RelevanceReport (02) + ContextGraphReport (03)
      + CompressionReport (04) + TokenBudgetReport (05)
      + optional Security V2 / Preflight V2 reports
        -> evidence registry (deduplicated, provenance preserved)
        -> requirement verification against facts (association != satisfaction)
        -> reference validation
        -> conflict detection
        -> per-stage loss attribution
        -> per-dimension coverage
        -> EvidenceReport

Core 06 re-derives nothing. It reads the reports and answers: what evidence
exists, what survived, why each requirement is or is not satisfied, and at
which stage each disappeared.

It never fabricates a position, never promotes an inference to a direct
observation, and never reports a requirement satisfied on a category link
alone.
"""

import time

from . import loss_analyzer
from .evidence_model import (
    CoverageState,
    EvidenceCoverage,
    EvidenceLimits,
    EvidenceLoss,
    EvidenceReport,
    LossKind,
    RequirementStatus,
    Stage,
)
from .evidence_registry import EvidenceRegistry, record_from_unit
from .evidence_validator import verify_all
from .loss_analyzer import deduplicate_losses
from .provenance_tracker import ProvenanceTracker

#: Dimensions reported separately; never merged into one percentage.
COVERAGE_DIMENSIONS = (
    "structural_identity",
    "facts",
    "dependencies",
    "evidence",
    "requirements",
    "security",
    "preflight",
    "historical_continuity",
    "representation",
    "budget",
    "references",
)


class EvidenceEngine:
    """Validate the integrity of evidence across the Core 01-05 pipeline."""

    def __init__(self, limits=None):
        self.limits = EvidenceLimits() if limits is None else limits

        if not isinstance(self.limits, EvidenceLimits):
            raise TypeError("EvidenceLimits required")

    # -- public API -----------------------------------------------------

    def audit(self, task, *, compression=None, budget=None, relevance=None,
              graph_report=None, security=None, preflight=None,
              migrations=None, limits=None):
        """Return an :class:`EvidenceReport`.

        ``compression`` and ``budget`` are the Core 04 and Core 05 reports.
        ``security``/``preflight`` are optional Motor 03/04 reports; they are
        consumed, never re-run.
        """

        if limits is not None and not isinstance(limits, EvidenceLimits):
            raise TypeError("EvidenceLimits required")

        effective = self.limits if limits is None else limits

        classification = getattr(task, "classification", task)

        started = time.perf_counter()

        used = _Usage()

        units = tuple(
            getattr(compression, "units", ()) or ()
        ) if compression is not None else ()

        selected_keys = (
            frozenset(getattr(budget, "selected", ()) or ())
            if budget is not None
            else frozenset(unit.identity.key() for unit in units)
        )

        registry = EvidenceRegistry(effective)

        records = []

        for unit in units:
            records.extend(record_from_unit(unit))

        registry.extend(records)

        for reason in registry.truncations:
            used.truncate(reason)

        used.evidence_examined = registry.evidence_count()

        facts_by_unit = {
            unit.identity.key(): tuple(unit.facts) for unit in units
        }

        requirements = (
            tuple(classification.requirements)
            if classification is not None else ()
        )

        verification = verify_all(
            requirements, facts_by_unit, selected_keys, effective,
        )

        tracker = _track(
            units, selected_keys, relevance, graph_report, compression,
            budget,
        )

        losses = list(_gather_losses(
            units, selected_keys, tracker, requirements, facts_by_unit,
            migrations, compression, budget,
        ))

        validations = _validate_references(units, registry, effective)

        for item in validations:
            if item.resolved:
                continue

            losses.append(EvidenceLoss(
                identity_key=item.reference,
                kind=LossKind.BROKEN_REFERENCE,
                stage=Stage.EVIDENCE,
                reason=item.reason,
                consequence="reference_cannot_be_followed",
            ))

        conflicts = _conflicts(units, effective)

        for conflict in conflicts:
            losses.append(EvidenceLoss(
                identity_key=conflict.identity_key,
                kind=LossKind.CONFLICTING_EVIDENCE,
                stage=Stage.EVIDENCE,
                reason=(
                    f"{conflict.attribute} declared as "
                    f"{', '.join(conflict.values)}"
                ),
                consequence="conflict_preserved_not_resolved",
            ))

        losses.extend(
            _external_losses(security, preflight)
        )

        losses = deduplicate_losses(losses)
        loss_list = loss_analyzer.cap(losses, effective.max_losses)

        if len(losses) > len(loss_list):
            used.truncate("losses_limit")

        coverage = _coverage_for(
            units, selected_keys, verification, registry, validations,
            conflicts, security, preflight, budget, used,
        )

        metrics = _metrics(
            registry, units, selected_keys, verification, validations,
            losses,
        )

        preserved = registry.preserved_for(selected_keys)
        original = registry.evidence_count()
        preserved_count = sum(
            len(record.evidence) for record in preserved
        )

        return EvidenceReport(
            records=registry.records()[:effective.max_results],
            requirements=verification,
            losses=tuple(loss_list),
            conflicts=conflicts,
            coverage=coverage,
            validations=validations,
            original_evidence=original,
            preserved_evidence=preserved_count,
            omitted_evidence=max(0, original - preserved_count),
            unavailable_evidence=_unavailable_count(units, selected_keys),
            metrics=metrics,
            resources=_resources(used),
            limitations=_limitations(security, preflight, used, losses),
            duration_ms=int((time.perf_counter() - started) * 1000),
            task_intents=(
                tuple(
                    str(item.intent) for item in classification.intents
                )
                if classification is not None else ()
            ),
        )

    # -- convenience ----------------------------------------------------

    @staticmethod
    def with_limits(limits):
        return EvidenceEngine(limits)


def _track(units, selected_keys, relevance, graph_report, compression,
           budget):
    """Record which identities reached each stage."""

    tracker = ProvenanceTracker()

    if relevance is not None:
        tracker.observe(
            Stage.RANKING,
            [item.unit.identity_key() for item in relevance.ranked],
        )

    if graph_report is not None:
        tracker.observe(
            Stage.EXPANSION,
            [item.unit.identity_key() for item in graph_report.units],
        )

    if compression is not None:
        tracker.observe(
            Stage.COMPRESSION,
            [unit.identity.key() for unit in units],
        )

    if budget is not None:
        tracker.observe(Stage.BUDGET, selected_keys)

    return tracker


def _gather_losses(units, selected_keys, tracker, requirements,
                   facts_by_unit, migrations, compression, budget):
    from .evidence_model import EvidenceLoss

    losses = []

    if compression is not None:
        for loss in getattr(compression, "losses", ()):
            kind = _compression_kind(loss.kind)

            if kind is None:
                continue

            losses.append(EvidenceLoss(
                identity_key=(
                    tuple(loss.identity_key)
                    if isinstance(loss.identity_key, tuple) else None
                ),
                kind=kind,
                stage=Stage.COMPRESSION,
                reason=loss.kind,
                consequence="compressor_transformation",
            ))

    if budget is not None:
        for decision in getattr(budget, "decisions", ()):
            if decision.selected:
                continue

            losses.append(EvidenceLoss(
                identity_key=(
                    tuple(decision.identity_key)
                    if isinstance(decision.identity_key, tuple) else None
                ),
                kind=LossKind.BUDGET_OMISSION,
                stage=Stage.BUDGET,
                reason=decision.reason,
                consequence="unit_omitted_from_selected_context",
            ))

    losses.extend(
        loss_analyzer.mandatory_evidence_losses(
            requirements, selected_keys, facts_by_unit,
        )
    )

    if migrations is not None:
        known = [filename for filename, _ in migrations]

        losses.extend(loss_analyzer.source_losses(units, known))

    return tuple(losses)


_COMPRESSION_LOSS_KIND = {
    "duplicate_fact_removed": None,
    "optional_description_omitted": LossKind.REPRESENTATION_OMISSION,
    "historical_detail_referenced": LossKind.REPRESENTATION_OMISSION,
    "expression_not_available": LossKind.REPRESENTATION_OMISSION,
    "identity_only_rendering": LossKind.REPRESENTATION_OMISSION,
    "referenced_to_origin": LossKind.REPRESENTATION_OMISSION,
    "compressed_representation": None,
    "conflicting_fact_preserved": LossKind.CONFLICTING_EVIDENCE,
    "truncated_by_limit": LossKind.REPRESENTATION_OMISSION,
    "unsupported_representation": LossKind.UNSUPPORTED_FACT,
    "mandatory_evidence_missing": LossKind.MANDATORY_EVIDENCE_MISSING,
    "not_available_in_source": LossKind.SOURCE_UNAVAILABLE,
}


def _compression_kind(name):
    return _COMPRESSION_LOSS_KIND.get(name)


def _validate_references(units, registry, limits):
    """A unit's evidence must resolve against the registry it came from."""

    from .evidence_model import EvidenceValidation

    available = registry.identities()
    validations = []

    for unit in units:
        key = unit.identity.key()

        if len(validations) >= limits.max_references:
            break

        if not unit.evidence:
            continue

        validations.append(EvidenceValidation(
            reference=key,
            resolved=key in available,
            reason=(
                "identity_in_registry"
                if key in available
                else "identity_not_in_registry"
            ),
            resolved_key=key if key in available else None,
        ))

    return tuple(validations)


def _conflicts(units, limits):
    """Facts that disagree on a single-valued attribute.

    Only single-valued attributes conflict. A policy granted to two roles, or
    a table with two foreign keys, is several true statements, not a
    disagreement, and must never be reported as one.
    """

    from .evidence_model import EvidenceConflict
    from .structural_normalizer import conflicting_values

    conflicts = []

    for unit in units:
        for group in conflicting_values(unit.facts):
            head = group[0]
            values = sorted({item.value for item in group})
            origins = sorted({str(item.origin) for item in group})

            # A disagreement needs two values; the origins list where they
            # came from and may legitimately be a single engine that read two
            # migrations. Nothing is added to reach a count.
            conflicts.append(EvidenceConflict(
                identity_key=unit.identity.key(),
                attribute=head.attribute,
                values=tuple(values),
                origins=tuple(origins),
            ))

            if len(conflicts) >= limits.max_conflicts:
                return tuple(conflicts)

    return tuple(conflicts)


def _external_losses(security, preflight):
    """Losses from Security V2 / Preflight V2 coverage, when supplied."""

    from .evidence_model import EvidenceLoss

    losses = []

    for report, engine in (
        (security, "security_v2"),
        (preflight, "preflight_v2"),
    ):
        if report is None:
            continue

        coverage = getattr(report, "coverage", None)

        if coverage is None:
            continue

        complete = getattr(coverage, "complete", True)
        reasons = getattr(coverage, "reasons", ()) or ()

        if complete:
            continue

        losses.append(EvidenceLoss(
            identity_key=None,
            kind=LossKind.COVERAGE_INCOMPLETE,
            stage=Stage.EVIDENCE,
            reason=f"{engine}: {', '.join(reasons) or 'incomplete'}",
            consequence=f"{engine}_evidence_is_partial",
        ))

    return tuple(losses)


def _coverage_for(units, selected_keys, verification, registry, validations,
                  conflicts, security, preflight, budget, used):
    dimensions = []

    identity_state = (
        CoverageState.COMPLETE
        if units and all(unit.identity.name for unit in units)
        else CoverageState.UNKNOWN
        if not units
        else CoverageState.PARTIAL
    )

    dimensions.append(EvidenceCoverage(
        dimension="structural_identity",
        state=identity_state,
        reasons=(
            () if identity_state is CoverageState.COMPLETE
            else ("no_units",) if not units else ("unnamed_identity",)
        ),
    ))

    facts_state = (
        CoverageState.COMPLETE
        if units and all(unit.facts for unit in units)
        else CoverageState.PARTIAL
        if units
        else CoverageState.UNKNOWN
    )

    dimensions.append(EvidenceCoverage(
        dimension="facts",
        state=facts_state,
        reasons=(
            () if facts_state is CoverageState.COMPLETE
            else ("no_units",) if not units else ("unit_without_facts",)
        ),
    ))

    unsatisfactory = [
        item for item in verification
        if item.status is not RequirementStatus.SATISFIED
        and item.status is not RequirementStatus.NOT_APPLICABLE
    ]

    dimensions.append(EvidenceCoverage(
        dimension="requirements",
        state=(
            CoverageState.COMPLETE if not unsatisfactory
            else CoverageState.PARTIAL
        ),
        reasons=tuple(sorted({
            str(item.status) for item in unsatisfactory
        })) or (),
    ))

    broken = [item for item in validations if not item.resolved]

    dimensions.append(EvidenceCoverage(
        dimension="references",
        state=(
            CoverageState.COMPLETE if not broken
            else CoverageState.PARTIAL
        ),
        reasons=tuple(sorted({item.reason for item in broken})) or (),
    ))

    dimensions.append(EvidenceCoverage(
        dimension="evidence",
        state=(
            CoverageState.COMPLETE
            if registry.evidence_count() and not used.truncations
            else CoverageState.PARTIAL
            if registry.evidence_count()
            else CoverageState.UNKNOWN
        ),
        reasons=(
            () if registry.evidence_count() and not used.truncations
            else (tuple(used.truncations) or ("no_evidence",))
        ),
    ))

    dimensions.append(EvidenceCoverage(
        dimension="dependencies",
        state=_dependency_state(units),
        reasons=_dependency_reasons(units),
    ))

    dimensions.append(EvidenceCoverage(
        dimension="historical_continuity",
        state=_continuity_state(units, selected_keys),
        reasons=_continuity_reasons(units, selected_keys),
    ))

    dimensions.append(EvidenceCoverage(
        dimension="representation",
        state=(
            CoverageState.COMPLETE
            if units and all(unit.facts for unit in units)
            else CoverageState.PARTIAL
            if units
            else CoverageState.UNKNOWN
        ),
        reasons=(
            () if units and all(unit.facts for unit in units)
            else ("no_units",) if not units else ("unit_without_facts",)
        ),
    ))

    dimensions.append(EvidenceCoverage(
        dimension="security",
        state=_external_state(security),
        reasons=_external_reasons(security),
    ))

    dimensions.append(EvidenceCoverage(
        dimension="preflight",
        state=_external_state(preflight),
        reasons=_external_reasons(preflight),
    ))

    dimensions.append(EvidenceCoverage(
        dimension="budget",
        state=(
            CoverageState.COMPLETE
            if budget is not None
            and getattr(budget.coverage, "complete", False)
            else CoverageState.PARTIAL
            if budget is not None
            else CoverageState.NOT_RUN
        ),
        reasons=(
            () if budget is not None
            and getattr(budget.coverage, "complete", False)
            else tuple(getattr(budget.coverage, "reasons", ()) or ())
            if budget is not None else ()
        ),
    ))

    return tuple(dimensions)


def _dependency_state(units):
    """Whether the dependency facts that were declared survived.

    A unit that carries no dependency fact at all is not incomplete — there
    may simply be no dependency the query touched. UNKNOWN says that the
    model had nothing to judge, which is not the same as a gap.
    """

    if not units:
        return CoverageState.UNKNOWN

    carrying = [
        unit for unit in units
        if any(fact.kind == "dependency" for fact in unit.facts)
    ]

    if not carrying:
        return CoverageState.UNKNOWN

    return CoverageState.COMPLETE


def _dependency_reasons(units):
    if not units:
        return ("no_units",)

    if not any(
        fact.kind == "dependency"
        for unit in units for fact in unit.facts
    ):
        return ("no_dependency_fact_declared",)

    return ()


def _continuity_state(units, selected_keys):
    """Whether distinct generations of one object stayed distinct.

    Two generations of the same object are two objects. If both were admitted
    by Core 04 but the final context keeps only one, that is a collapse the
    report has to name, not a merge it may perform.
    """

    if not units:
        return CoverageState.UNKNOWN

    by_object = {}

    for unit in units:
        identity = unit.identity

        if identity.generation is None or identity.generation < 0:
            continue

        object_key = (
            identity.kind, identity.schema, identity.name,
            identity.subobject,
        )
        by_object.setdefault(object_key, set()).add(
            identity.generation
        )

    if not by_object:
        return CoverageState.UNKNOWN

    kept = {}

    for unit in units:
        identity = unit.identity

        if identity.generation is None or identity.generation < 0:
            continue

        if identity.key() not in selected_keys:
            continue

        object_key = (
            identity.kind, identity.schema, identity.name,
            identity.subobject,
        )
        kept.setdefault(object_key, set()).add(
            identity.generation
        )

    collapsed = any(
        len(kept.get(object_key, ())) < len(generations)
        for object_key, generations in by_object.items()
    )

    return CoverageState.PARTIAL if collapsed else CoverageState.COMPLETE


def _continuity_reasons(units, selected_keys):
    if not units:
        return ("no_units",)

    generations = {
        unit.identity.generation
        for unit in units
        if unit.identity.generation is not None
        and unit.identity.generation >= 0
    }

    if not generations:
        return ("no_generation_declared",)

    if _continuity_state(units, selected_keys) is CoverageState.PARTIAL:
        return ("generation_collapsed_in_selection",)

    return ()


def _external_state(report):
    if report is None:
        return CoverageState.NOT_RUN

    coverage = getattr(report, "coverage", None)

    if coverage is None:
        return CoverageState.UNKNOWN

    return (
        CoverageState.COMPLETE
        if getattr(coverage, "complete", False)
        else CoverageState.PARTIAL
    )


def _external_reasons(report):
    if report is None:
        return ()

    coverage = getattr(report, "coverage", None)

    if coverage is None:
        return ("no_coverage_reported",)

    return tuple(getattr(coverage, "reasons", ()) or ())


def _unavailable_count(units, selected_keys):
    return sum(
        1 for unit in units
        if not unit.evidence and unit.identity.key() in selected_keys
    )


def _metrics(registry, units, selected_keys, verification, validations,
             losses):
    expected_facts = sum(len(unit.facts) for unit in units)
    preserved_facts = sum(
        len(unit.facts) for unit in units
        if unit.identity.key() in selected_keys
    )

    expected_evidence = registry.evidence_count()
    preserved_evidence = sum(
        len(record.evidence) for record in registry.preserved_for(
            selected_keys
        )
    )

    mandatory = [
        item for item in verification if item.priority == "mandatory"
    ]
    satisfied = [
        item for item in mandatory
        if item.status is RequirementStatus.SATISFIED
    ]

    broken = [item for item in validations if not item.resolved]

    return {
        "fact_recall": _ratio(preserved_facts, expected_facts),
        "evidence_recall": _ratio(
            preserved_evidence, expected_evidence,
        ),
        "mandatory_requirement_recall": _ratio(
            len(satisfied), len(mandatory),
        ),
        "expected_facts": expected_facts,
        "expected_evidence": expected_evidence,
        "expected_mandatory_requirements": len(mandatory),
        "broken_reference_rate": _ratio(
            len(broken), len(validations),
        ),
        "losses": len(losses),
        "denominators": {
            "fact_recall": "facts of all admitted compression units",
            "evidence_recall": "evidence sites in the registry",
            "mandatory_requirement_recall": (
                "mandatory requirements from Task Intelligence"
            ),
            "broken_reference_rate": "unit references validated",
        },
        "note": (
            "Internal retention metrics over the model's own declared facts "
            "and evidence. Not benchmark ground truth."
        ),
    }


def _ratio(numerator, denominator):
    if denominator <= 0:
        return None

    return numerator / denominator


def _limitations(security, preflight, used, losses):
    limitations = []

    if security is None:
        limitations.append("security_v2_not_supplied")

    if preflight is None:
        limitations.append("preflight_v2_not_supplied")

    if used.truncations:
        limitations.append("truncated")

    if any(loss.kind is LossKind.CONFLICTING_EVIDENCE for loss in losses):
        limitations.append("conflicts_preserved_not_resolved")

    return tuple(sorted(set(limitations)))


def _resources(used):
    return {
        "evidence_examined": used.evidence_examined,
        "work": used.work,
        "truncations": list(used.truncations),
    }


class _Usage:
    __slots__ = ("evidence_examined", "truncations", "work")

    def __init__(self):
        self.evidence_examined = 0
        self.work = 0
        self.truncations = []

    def truncate(self, reason):
        if reason not in self.truncations:
            self.truncations.append(reason)


def audit_task(task, **options):
    """Module-level convenience wrapper."""

    limits = options.pop("limits", None)

    return EvidenceEngine(limits).audit(task, **options)


__all__ = [
    "COVERAGE_DIMENSIONS",
    "EvidenceEngine",
    "audit_task",
]
