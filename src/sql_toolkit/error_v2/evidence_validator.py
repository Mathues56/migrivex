"""Evidence validation rules (Engine 06, Core 06).

Pure functions: each one reads what a previous core reported and returns a
:class:`EvidenceDimensionResult`. No validator produces new evidence, and no
validator raises for a missing optional report — a missing stage is reported
as ``NOT_RUN``, which is a fact about the run, not a defect.
"""

from .evidence_model import (
    EvidenceDimensionResult,
    EvidenceFinding,
    EvidenceFindingKind,
    EvidenceState,
)
from .limits import ErrorV2Error

_COMPLETE_STATES = frozenset({"supported_by_static_evidence"})


def validate_error_parsing(report):
    """Core 01: the record exists and the parse examined the whole input."""

    if report is None:
        return _not_run("error_parsing")

    record = getattr(report, "record", None)

    if record is None:
        return EvidenceDimensionResult(
            dimension="error_parsing",
            state=EvidenceState.UNSUPPORTED,
            findings=(
                EvidenceFinding(
                    kind=EvidenceFindingKind.MISSING_STAGE,
                    dimension="error_parsing",
                    detail="no error record was parsed",
                ),
            ),
        )

    coverage = getattr(report, "coverage", None)

    findings = []

    if coverage is not None and not getattr(coverage, "complete", True):
        findings.append(EvidenceFinding(
            kind=EvidenceFindingKind.COVERAGE_OVERCLAIM,
            dimension="error_parsing",
            detail="parse coverage is incomplete",
            reference="coverage",
        ))

    # A SQLSTATE field that is present but not five characters is not a
    # parse defect if it was already labelled INVALID by Core 01.
    sqlstate = record.text_of(_field("SQLSTATE"))

    if sqlstate is not None and len(sqlstate) != 5:
        item = record.value_of(_field("SQLSTATE"))
        knowledge = str(getattr(item, "knowledge", ""))

        if knowledge != "invalid":
            findings.append(EvidenceFinding(
                kind=EvidenceFindingKind.UNSUPPORTED_CLAIM,
                dimension="error_parsing",
                detail="SQLSTATE is not five characters but is not labelled "
                       "invalid",
                reference="sqlstate",
            ))

    if findings:
        return EvidenceDimensionResult(
            dimension="error_parsing",
            state=EvidenceState.PARTIAL,
            findings=tuple(findings),
        )

    return EvidenceDimensionResult(
        dimension="error_parsing",
        state=EvidenceState.COMPLETE_WITHIN_MODEL,
    )


def validate_sqlstate(report, parse_report):
    """Core 02: classification belongs to the parsed code and is internally
    consistent."""

    if report is None:
        return _not_run("sqlstate_classification")

    classification = getattr(report, "classification", None)

    if classification is None:
        return EvidenceDimensionResult(
            dimension="sqlstate_classification",
            state=EvidenceState.UNSUPPORTED,
            findings=(
                EvidenceFinding(
                    kind=EvidenceFindingKind.MISSING_STAGE,
                    dimension="sqlstate_classification",
                    detail="no classification was produced",
                ),
            ),
        )

    condition = getattr(classification, "condition", None)
    findings = []

    if condition is not None:
        parsed = (
            None if parse_report is None or parse_report.record is None
            else parse_report.record.text_of(_field("SQLSTATE"))
        )

        if parsed is not None and condition.sqlstate != parsed:
            findings.append(EvidenceFinding(
                kind=EvidenceFindingKind.CONTRADICTORY_EVIDENCE,
                dimension="sqlstate_classification",
                detail=(
                    f"classification is for {condition.sqlstate} but the "
                    f"parsed code is {parsed}"
                ),
                reference="sqlstate",
            ))

        if condition.condition is not None:
            class_code = condition.sqlstate[:2]

            if condition.class_code != class_code:
                findings.append(EvidenceFinding(
                    kind=EvidenceFindingKind.INCOMPATIBLE_IDENTITY,
                    dimension="sqlstate_classification",
                    detail="class does not match the code's prefix",
                    reference="class",
                ))

    if findings:
        return EvidenceDimensionResult(
            dimension="sqlstate_classification",
            state=EvidenceState.PARTIAL,
            findings=tuple(findings),
        )

    if condition is None:
        return EvidenceDimensionResult(
            dimension="sqlstate_classification",
            state=EvidenceState.UNKNOWN,
            limitations=("classification_not_evaluated",),
        )

    return EvidenceDimensionResult(
        dimension="sqlstate_classification",
        state=EvidenceState.COMPLETE_WITHIN_MODEL,
    )


def validate_structural_identity(correlation):
    """Core 04: identities do not silently mix schemas or generations."""

    if correlation is None:
        return _not_run("structural_identity")

    targets = tuple(getattr(correlation, "targets", ()))

    findings = []

    by_name = {}

    for target in targets:
        name = getattr(target, "name", None)

        if not name:
            continue

        by_name.setdefault(name, []).append(target)

    for name in sorted(by_name):
        group = by_name[name]

        if len(group) < 2:
            continue

        schemas = {
            getattr(item, "schema", None) for item in group
        }

        if len(schemas) > 1:
            findings.append(EvidenceFinding(
                kind=EvidenceFindingKind.INCOMPATIBLE_IDENTITY,
                dimension="structural_identity",
                detail=(
                    f"name {name!r} appears under more than one schema: "
                    + ", ".join(sorted(str(item) for item in schemas))
                ),
                reference=name,
            ))

        generations = {
            getattr(item, "generation", None) for item in group
        }

        if len(generations) > 1:
            findings.append(EvidenceFinding(
                kind=EvidenceFindingKind.HISTORICAL_CANDIDATE_MIX,
                dimension="structural_identity",
                detail=(
                    f"name {name!r} appears in more than one generation"
                ),
                reference=name,
            ))

    for match in getattr(correlation, "matches", ()):
        for fact in getattr(match, "facts", ()):
            reference = getattr(fact, "reference", None)

            if reference is None:
                continue

            if not isinstance(reference, tuple) or not reference:
                findings.append(EvidenceFinding(
                    kind=EvidenceFindingKind.BROKEN_REFERENCE,
                    dimension="structural_identity",
                    detail="fact reference is not a positional tuple",
                    reference=str(getattr(fact, "statement", "")),
                ))
                continue

            if not isinstance(reference[0], str) or not reference[0]:
                findings.append(EvidenceFinding(
                    kind=EvidenceFindingKind.BROKEN_REFERENCE,
                    dimension="structural_identity",
                    detail="fact reference has no source file",
                    reference=str(getattr(fact, "statement", "")),
                ))

    if findings:
        return EvidenceDimensionResult(
            dimension="structural_identity",
            state=EvidenceState.PARTIAL,
            findings=tuple(findings),
        )

    return EvidenceDimensionResult(
        dimension="structural_identity",
        state=EvidenceState.COMPLETE_WITHIN_MODEL,
    )


def validate_root_causes(report):
    """Core 03: a hypothesis agrees with its own cited evidence."""

    if report is None:
        return _not_run("root_cause_hypotheses")

    findings = []

    for hypothesis in getattr(report, "hypotheses", ()):
        state = str(getattr(hypothesis, "state", "unknown"))
        evidence = tuple(getattr(hypothesis, "evidence", ()))
        contra = tuple(getattr(hypothesis, "contra_evidence", ()))

        hypothesis_id = str(getattr(hypothesis, "hypothesis_id", "?"))

        if state in _COMPLETE_STATES and not evidence:
            findings.append(EvidenceFinding(
                kind=EvidenceFindingKind.UNSUPPORTED_CLAIM,
                dimension="root_cause_hypotheses",
                detail=(
                    f"hypothesis {hypothesis_id} claims static support with "
                    "no evidence"
                ),
                reference=hypothesis_id,
            ))

        if state == "contradicted_by_available_evidence" and not contra:
            findings.append(EvidenceFinding(
                kind=EvidenceFindingKind.CONTRADICTORY_EVIDENCE,
                dimension="root_cause_hypotheses",
                detail=(
                    f"hypothesis {hypothesis_id} is contradicted but cites "
                    "no contra evidence"
                ),
                reference=hypothesis_id,
            ))

        if state == "contradicted_by_available_evidence" and evidence:
            findings.append(EvidenceFinding(
                kind=EvidenceFindingKind.CONTRADICTORY_EVIDENCE,
                dimension="root_cause_hypotheses",
                detail=(
                    f"hypothesis {hypothesis_id} is contradicted yet carries "
                    "supporting evidence"
                ),
                reference=hypothesis_id,
            ))

    if findings:
        return EvidenceDimensionResult(
            dimension="root_cause_hypotheses",
            state=EvidenceState.PARTIAL,
            findings=tuple(findings),
        )

    return EvidenceDimensionResult(
        dimension="root_cause_hypotheses",
        state=EvidenceState.COMPLETE_WITHIN_MODEL,
    )


def validate_correlation(report):
    """Core 04: coverage is honest and matches do not contradict.

    An unsupplied source is a *gap*, not a defect: it lowers the dimension to
    ``PARTIAL`` and is recorded as a limitation. A finding is raised only for
    something the correlation itself asserts and that does not hold.
    """

    if report is None:
        return _not_run("context_correlation")

    consulted = tuple(getattr(report, "sources_consulted", ()))

    if not consulted:
        return EvidenceDimensionResult(
            dimension="context_correlation",
            state=EvidenceState.UNKNOWN,
            limitations=("no_correlation_sources_supplied",),
        )

    findings = []
    limitations = []

    coverage = getattr(report, "coverage", None)

    if coverage is not None and not getattr(coverage, "complete", True):
        # Honest incompleteness: report it as a gap, not a defect.
        not_run = tuple(getattr(report, "sources_not_run", ()))

        limitations.extend(
            f"source_not_run:{name}" for name in not_run
        )

    for match in getattr(report, "matches", ()):
        status = str(getattr(match, "status", ""))

        if status == "contradicted":
            findings.append(EvidenceFinding(
                kind=EvidenceFindingKind.CONTRADICTORY_EVIDENCE,
                dimension="context_correlation",
                detail="a correlation match is contradicted",
                reference=str(getattr(match, "dimension", "")),
            ))

        if status == "ambiguous":
            findings.append(EvidenceFinding(
                kind=EvidenceFindingKind.UNRESOLVED_IDENTITY,
                dimension="context_correlation",
                detail="a correlation match is ambiguous",
                reference=str(getattr(match, "dimension", "")),
            ))

    if findings or limitations:
        return EvidenceDimensionResult(
            dimension="context_correlation",
            state=EvidenceState.PARTIAL,
            findings=tuple(findings),
            limitations=tuple(sorted(set(limitations))),
        )

    return EvidenceDimensionResult(
        dimension="context_correlation",
        state=EvidenceState.COMPLETE_WITHIN_MODEL,
    )


def validate_resolution(report):
    """Core 05: a recommendation is conditional and self-describing."""

    if report is None:
        return _not_run("resolution")

    findings = []

    for item in getattr(report, "recommendations", ()):
        recommendation_id = str(getattr(item, "recommendation_id", "?"))
        status = str(getattr(item, "status", ""))
        statement = str(getattr(item, "statement", ""))
        risks = tuple(getattr(item, "risks", ()))
        prerequisites = tuple(getattr(item, "prerequisites", ()))
        destructive = bool(getattr(item, "destructive", False))

        if status.startswith("verify_") and not prerequisites:
            findings.append(EvidenceFinding(
                kind=EvidenceFindingKind.UNSUPPORTED_CLAIM,
                dimension="resolution",
                detail=(
                    f"recommendation {recommendation_id} asks for "
                    "verification but names no prerequisite"
                ),
                reference=recommendation_id,
            ))

        if destructive and not risks:
            findings.append(EvidenceFinding(
                kind=EvidenceFindingKind.UNSUPPORTED_CLAIM,
                dimension="resolution",
                detail=(
                    f"destructive recommendation {recommendation_id} names "
                    "no risk"
                ),
                reference=recommendation_id,
            ))

        lowered = statement.lower()

        if "drop" in lowered and "review" not in lowered:
            findings.append(EvidenceFinding(
                kind=EvidenceFindingKind.UNSUPPORTED_CLAIM,
                dimension="resolution",
                detail=(
                    f"recommendation {recommendation_id} suggests a drop "
                    "without requiring review"
                ),
                reference=recommendation_id,
            ))

        # A recommendation never claims execution.
        if "executed" in lowered and "not" not in lowered:
            findings.append(EvidenceFinding(
                kind=EvidenceFindingKind.UNSUPPORTED_CLAIM,
                dimension="resolution",
                detail=(
                    f"recommendation {recommendation_id} claims execution"
                ),
                reference=recommendation_id,
            ))

    if findings:
        return EvidenceDimensionResult(
            dimension="resolution",
            state=EvidenceState.PARTIAL,
            findings=tuple(findings),
        )

    return EvidenceDimensionResult(
        dimension="resolution",
        state=EvidenceState.COMPLETE_WITHIN_MODEL,
    )


def _not_run(dimension):
    return EvidenceDimensionResult(
        dimension=dimension,
        state=EvidenceState.NOT_RUN,
        limitations=("stage_not_supplied",),
    )


def _field(name):
    from .error_model import ErrorField

    try:
        return ErrorField[name.upper()]
    except KeyError as error:
        raise ErrorV2Error(f"Unknown error field: {name}") from error


__all__ = [
    "validate_correlation",
    "validate_error_parsing",
    "validate_resolution",
    "validate_root_causes",
    "validate_sqlstate",
    "validate_structural_identity",
]
