"""Loss analysis across the pipeline (Core 06).

A loss is recorded once, at the stage where it happened, with a consequence
for coverage. This module compares the identity sets each stage produced and
attributes a disappearance to the stage it occurred in, using the provenance
tracker rather than assuming the last stage is to blame.
"""

from .evidence_model import LossKind, Stage, loss_stage


class LossAnalysisError(ValueError):
    """Invalid loss input."""


def compare_stages(earlier, later, stage):
    """Identities present in ``earlier`` and absent from ``later``."""

    return tuple(sorted(frozenset(earlier) - frozenset(later)))


def losses_between(earlier, later, stage, kind_for=None):
    """Build one loss per identity that left the pipeline at ``stage``."""

    from .evidence_model import EvidenceLoss

    kind = kind_for or _DEFAULT_KIND.get(stage)

    losses = []

    for key in compare_stages(earlier, later, stage):
        losses.append(EvidenceLoss(
            identity_key=key,
            kind=kind or LossKind.RETRIEVAL_OMISSION,
            stage=stage,
            reason=f"absent_after_{stage.value}",
            consequence="object_not_in_final_context",
        ))

    return tuple(losses)


_DEFAULT_KIND = {
    Stage.RANKING: LossKind.RETRIEVAL_OMISSION,
    Stage.EXPANSION: LossKind.EXPANSION_OMISSION,
    Stage.COMPRESSION: LossKind.REPRESENTATION_OMISSION,
    Stage.BUDGET: LossKind.BUDGET_OMISSION,
}


def mandatory_evidence_losses(requirements, selected_keys, facts_by_unit):
    """Losses for mandatory requirements that are not actually satisfied."""

    from .evidence_model import EvidenceLoss
    from .evidence_validator import verify_requirement

    losses = []

    for requirement in requirements:
        if requirement.priority != "mandatory":
            continue

        result = verify_requirement(
            requirement, facts_by_unit, selected_keys,
        )

        if result.status.value.startswith("satisfied"):
            continue

        losses.append(EvidenceLoss(
            identity_key=None,
            kind=(
                LossKind.MANDATORY_EVIDENCE_MISSING
                if result.status.value == "unsatisfied"
                else LossKind.COVERAGE_INCOMPLETE
            ),
            stage=loss_stage(
                LossKind.MANDATORY_EVIDENCE_MISSING
                if result.status.value == "unsatisfied"
                else LossKind.COVERAGE_INCOMPLETE
            ),
            reason=result.reason,
            requirement_id=requirement.requirement_id,
            consequence=f"requirement_{result.status.value}",
        ))

    return tuple(losses)


def source_losses(units, available_files):
    """Losses for units whose evidence file is not among the sources."""

    from .evidence_model import EvidenceLoss

    known = frozenset(available_files)
    losses = []

    for unit in units:
        for item in unit.evidence:
            if item.file in known:
                continue

            losses.append(EvidenceLoss(
                identity_key=unit.identity.key(),
                kind=LossKind.SOURCE_UNAVAILABLE,
                stage=Stage.TASK,
                reason=f"file_not_in_history:{item.file}",
                consequence="evidence_site_cannot_be_verified",
            ))

    return tuple(losses)


def deduplicate_losses(losses):
    """One loss per (identity, kind, stage, reason), never repeated."""

    seen = set()
    result = []

    for loss in losses:
        key = loss.key()

        if key in seen:
            continue

        seen.add(key)
        result.append(loss)

    return tuple(result)


def cap(losses, limit):
    return tuple(losses[:limit])


__all__ = [
    "LossAnalysisError",
    "cap",
    "compare_stages",
    "deduplicate_losses",
    "losses_between",
    "mandatory_evidence_losses",
    "source_losses",
]
