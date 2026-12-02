"""Diagnostic assembly engine (Engine 06, Core 07).

Consolidates the reports of Cores 01-06 into one diagnostic. It copies facts;
it never derives a new cause. Three invariants are enforced here because a
truncated or reordered diagnostic could otherwise mislead:

1. Every evidence id a hypothesis cites exists in the delivered evidence set,
   or the hypothesis says it is unavailable and is downgraded.
2. A removed hypothesis takes its recommendations with it; no recommendation
   survives as an orphan.
3. A hypothesis that lost its supporting evidence is no longer described as
   evidence-backed, whatever state it arrived in.
"""

from .diagnostic_catalog import (
    NEXT_CHECK,
    SECTION_TITLES,
    hypothesis_key,
    recommendation_key,
)
from .diagnostic_model import (
    DiagnosticCoverage,
    DiagnosticEvidence,
    DiagnosticHypothesis,
    DiagnosticIdentity,
    DiagnosticLimits,
    DiagnosticRecommendation,
    DiagnosticResult,
    DiagnosticSection,
    DiagnosticStatistics,
    DiagnosticStatus,
)

#: States that assert support and must be downgraded if that support is gone.
_SUPPORTED = frozenset({"supported_by_static_evidence"})

#: Dimension order for coverage, stable across runs.
_COVERAGE_DIMENSIONS = (
    "error_parsing",
    "sqlstate_classification",
    "structural_identity",
    "root_cause_hypotheses",
    "context_correlation",
    "resolution",
    "evidence_validation",
)


class DiagnosticAssembly:
    """Assemble one diagnostic from stage reports."""

    def __init__(self, limits=None):
        self.limits = limits if limits is not None else DiagnosticLimits()

        if not isinstance(self.limits, DiagnosticLimits):
            raise TypeError("DiagnosticLimits required")

    def assemble(self, *, request, root_cause=None, correlation=None,
                 resolution=None, evidence=None, limits=None):
        """Return a :class:`DiagnosticResult` built from the stage reports."""

        effective = self.limits if limits is None else limits

        evidence_items, evidence_index = self._evidence(
            root_cause, effective,
        )

        # Ids, not objects: a hypothesis cites an id and membership must be
        # checked against the ids actually delivered.
        kept_evidence = {
            item.evidence_id for item in evidence_items
        }

        hypotheses = self._hypotheses(
            root_cause, evidence_index, kept_evidence, effective,
        )

        kept_hypotheses = {
            item.hypothesis_id: item for item in hypotheses
        }

        recommendations = self._recommendations(
            resolution, kept_hypotheses, evidence_items, effective,
            raw_categories=_raw_categories(root_cause),
        )

        contradictions = tuple(sorted(
            item.detail
            for item in evidence_items
            if not item.supports
        ))

        required = self._required_information(
            hypotheses, recommendations, effective,
        )

        coverage = self._coverage(evidence, effective)

        limitations = self._limitations(
            root_cause, correlation, resolution, evidence,
        )

        omitted_evidence = max(
            0, len(evidence_index) - len(evidence_items)
        )

        omitted_hypotheses = max(
            0, self._raw_hypothesis_count(root_cause)
            - len(hypotheses),
        )

        omitted_recommendations = max(
            0, self._raw_recommendation_count(resolution)
            - len(recommendations),
        )

        status = self._status(
            coverage, hypotheses, omitted_evidence, omitted_hypotheses,
            omitted_recommendations,
        )

        sections = self._sections(
            request, hypotheses, evidence_items, contradictions,
            recommendations, required, coverage, limitations,
        )

        statistics = DiagnosticStatistics(
            hypotheses=len(hypotheses),
            evidence=len(evidence_items),
            contradictions=len(contradictions),
            recommendations=len(recommendations),
            sections=len(sections),
            omitted_evidence=omitted_evidence,
            omitted_hypotheses=omitted_hypotheses,
            omitted_recommendations=omitted_recommendations,
            truncated=bool(
                omitted_evidence or omitted_hypotheses
                or omitted_recommendations
            ),
        )

        return DiagnosticResult(
            status=status,
            request=request,
            hypotheses=hypotheses,
            evidence=evidence_items,
            recommendations=recommendations,
            contradictions=contradictions,
            required_information=required,
            coverage=coverage,
            statistics=statistics,
            limitations=limitations,
            resources={
                "evidence": len(evidence_items),
                "hypotheses": len(hypotheses),
                "recommendations": len(recommendations),
            },
            sections=sections,
            classification=_classification(request),
        )

    # -- evidence --------------------------------------------------------

    def _evidence(self, root_cause, limits):
        """Collect evidence and assign stable ids.

        An id is derived from position in a sorted view, so the same stage
        report always yields the same ids. ``evidence_index`` maps a raw
        ``(rule_id, hypothesis_id, ordinal, direction)`` key to the assigned
        id, letting hypotheses link to the right entry.
        """

        raw = []

        for hypothesis in getattr(root_cause, "hypotheses", ()):
            rule = getattr(hypothesis, "rule_id", "?")
            hid = getattr(hypothesis, "hypothesis_id", "?")

            for ordinal, item in enumerate(
                getattr(hypothesis, "evidence", ())
            ):
                raw.append((rule, hid, ordinal, True, item))

            for ordinal, item in enumerate(
                getattr(hypothesis, "contra_evidence", ())
            ):
                raw.append((rule, hid, ordinal, False, item))

        raw.sort(key=lambda entry: (
            entry[0], entry[1], 0 if entry[3] else 1, entry[2],
            getattr(entry[4], "kind", ""),
            getattr(entry[4], "detail", ""),
        ))

        selected = raw[: limits.max_evidence]

        items = []
        index = {}

        for position, (rule, hid, ordinal, supports, item) in enumerate(
            selected, start=1
        ):
            evidence_id = f"ev-{position:04d}"

            items.append(DiagnosticEvidence(
                evidence_id=evidence_id,
                kind=str(getattr(item, "kind", "unknown")),
                detail=str(getattr(item, "detail", "")),
                source=str(getattr(item, "source", "unknown")),
                supports=supports,
                rule=rule,
                hypothesis=hid,
            ))

            index[(rule, hid, ordinal, supports)] = evidence_id

        # Record omitted keys too so callers can tell "omitted" from "never
        # existed"; they map to None and the hypothesis downgrades.
        for rule, hid, ordinal, supports, _item in raw[limits.max_evidence:]:
            index.setdefault((rule, hid, ordinal, supports), "")

        return tuple(items), index

    # -- hypotheses ------------------------------------------------------

    def _hypotheses(self, root_cause, evidence_index, kept_evidence, limits):
        raw = list(getattr(root_cause, "hypotheses", ()))

        raw.sort(key=lambda item: (
            str(getattr(item, "rule_id", "")),
            str(getattr(item, "hypothesis_id", "")),
            str(getattr(item, "object_ref", "")),
        ))

        result = []

        for hypothesis in raw[: limits.max_hypotheses]:
            rule = str(getattr(hypothesis, "rule_id", "?"))
            hid = str(getattr(hypothesis, "hypothesis_id", "?"))

            evidence_ids = tuple(
                evidence_index.get((rule, hid, ordinal, True))
                for ordinal in range(
                    len(getattr(hypothesis, "evidence", ()))
                )
            )

            contra_ids = tuple(
                evidence_index.get((rule, hid, ordinal, False))
                for ordinal in range(
                    len(getattr(hypothesis, "contra_evidence", ()))
                )
            )

            resolved = tuple(
                item for item in evidence_ids if item in kept_evidence
            )

            resolved_contra = tuple(
                item for item in contra_ids if item in kept_evidence
            )

            state, extra = self._resolve_state(
                str(getattr(hypothesis, "state", "unknown")),
                len(evidence_ids),
                len(resolved),
                len(resolved_contra),
            )

            limitations = list(getattr(hypothesis, "limitations", ()))

            if extra:
                limitations.append(extra)

            result.append(DiagnosticHypothesis(
                hypothesis_id=hid,
                rule=rule,
                category=str(getattr(hypothesis, "category", "unknown")),
                statement=str(getattr(hypothesis, "statement", "")),
                state=state,
                object_ref=getattr(hypothesis, "object_ref", None),
                evidence_ids=resolved,
                contra_evidence_ids=resolved_contra,
                limitations=tuple(sorted(set(limitations))),
                needs=tuple(getattr(hypothesis, "needs", ())),
            ))

        result.sort(key=hypothesis_key)

        ranked = []

        for rank, item in enumerate(result):
            ranked.append(_with_rank(item, rank))

        return tuple(ranked)

    def _resolve_state(self, state, total, resolved, contra):
        """Never keep a support claim whose evidence was omitted."""

        if state in _SUPPORTED and total and not resolved:
            return "unknown", "supporting_evidence_omitted"

        if state in _SUPPORTED and total == 0:
            return "unknown", "support_claim_without_evidence"

        if state == "contradicted_by_available_evidence" and not contra:
            return "unknown", "contradiction_evidence_unavailable"

        return state, None

    # -- recommendations ------------------------------------------------

    def _recommendations(self, resolution, kept_hypotheses, evidence_items,
                         limits, raw_categories=frozenset()):
        raw = list(getattr(resolution, "recommendations", ()))

        raw.sort(key=lambda item: (
            str(getattr(item, "rule_id", "")),
            str(getattr(item, "recommendation_id", "")),
        ))

        # A resolution rule names evidence *kinds* ("sqlstate", "object_identity"),
        # not delivered ids. Index the delivered evidence by kind so a
        # recommendation binds to facts the document actually carries.
        kind_index = {}

        for evidence in evidence_items:
            kind_index.setdefault(evidence.kind, []).append(
                evidence.evidence_id
            )

        kept_evidence = {item.evidence_id for item in evidence_items}

        mapped = []

        for item in raw:
            linked = self._link_hypothesis(
                item, kept_hypotheses, raw_categories,
            )

            if linked is False:
                # Its hypothesis was dropped: an orphan recommendation would
                # claim a context the diagnostic no longer carries.
                continue

            evidence_ids = []

            for name in getattr(item, "evidence", ()) or ():
                if not isinstance(name, str) or not name:
                    continue

                if name in kept_evidence:
                    evidence_ids.append(name)
                else:
                    evidence_ids.extend(kind_index.get(name, ()))

            deduped = tuple(dict.fromkeys(evidence_ids))

            status = str(getattr(item, "status", "review_required"))

            mapped.append(DiagnosticRecommendation(
                recommendation_id=str(
                    getattr(item, "recommendation_id", "?")
                ),
                rule=str(getattr(item, "rule_id", "?")),
                category=str(getattr(item, "category", "unknown")),
                status=status,
                statement=str(getattr(item, "statement", "")),
                hypothesis=linked,
                evidence_ids=deduped,
                prerequisites=tuple(
                    (str(getattr(pre, "name", "")),
                     str(getattr(pre, "reason", "")))
                    for pre in getattr(item, "prerequisites", ())
                ),
                risks=tuple(
                    (str(getattr(risk, "name", "")),
                     str(getattr(risk, "detail", "")))
                    for risk in getattr(item, "risks", ())
                ),
                limitations=tuple(getattr(item, "limitations", ())),
                needs=tuple(getattr(item, "needs", ())),
                destructive=bool(getattr(item, "destructive", False)),
                next_check=NEXT_CHECK.get(status, "review_before_acting"),
            ))

            if len(mapped) >= limits.max_recommendations:
                break

        mapped.sort(key=recommendation_key)

        return tuple(mapped)

    def _link_hypothesis(self, recommendation, kept_hypotheses, raw_categories):
        """Return the linked hypothesis id, ``None`` if unlinked, or False.

        A diagnostic must not invent a relation. The resolution catalog is
        keyed by SQLSTATE, not by a root-cause rule, so a recommendation and a
        hypothesis are only linked when exactly one kept hypothesis shares its
        category — anything else (zero, or several competing candidates) is
        reported as unlinked rather than guessed.

        ``False`` is returned only when the category *had* hypotheses in the
        untruncated report and none survived: that recommendation would point
        at a context the delivered diagnostic no longer carries.
        """

        category = str(getattr(recommendation, "category", ""))

        candidates = [
            item for item in kept_hypotheses.values()
            if item.category == category
        ]

        if len(candidates) == 1:
            return candidates[0].hypothesis_id

        if not candidates and category in raw_categories:
            return False

        return None

    # -- aggregates ------------------------------------------------------

    def _required_information(self, hypotheses, recommendations, limits):
        names = set()

        for item in hypotheses:
            names.update(item.needs)

        for item in recommendations:
            names.update(item.needs)

        ordered = sorted(name for name in names if name)

        return tuple(ordered[: limits.max_sections * 8])

    def _coverage(self, evidence, limits):
        dimensions = []

        report = getattr(evidence, "dimensions", None)

        if report is None:
            complete = False
            reasons = ("evidence_validation_not_run",)
        else:
            complete = bool(getattr(evidence.coverage, "complete", False))
            reasons = tuple(getattr(evidence.coverage, "reasons", ()))

            for dimension in report:
                dimensions.append((
                    str(getattr(dimension, "dimension", "unknown")),
                    str(getattr(dimension, "state", "unknown")),
                ))

        if not dimensions:
            dimensions = [
                (name, "not_run") for name in _COVERAGE_DIMENSIONS
            ]

        dimensions.sort(key=lambda item: item[0])

        if not complete and not reasons:
            reasons = ("coverage_incomplete",)

        return DiagnosticCoverage(
            complete=complete,
            reasons=reasons,
            dimensions=tuple(dimensions[: limits.max_sections * 4]),
        )

    def _limitations(self, root_cause, correlation, resolution, evidence):
        merged = set()

        for report in (root_cause, correlation, resolution, evidence):
            merged.update(getattr(report, "limitations", ()) or ())

        # A stage that never ran is a limitation of the diagnosis, and saying
        # so is the difference between "nothing found" and "not looked for".
        if correlation is None:
            merged.add("no_correlation_report")

        if evidence is None:
            merged.add("no_evidence_report")

        return tuple(sorted(name for name in merged if name))

    def _status(self, coverage, hypotheses, omitted_evidence,
                omitted_hypotheses, omitted_recommendations):
        if omitted_evidence or omitted_hypotheses or omitted_recommendations:
            return DiagnosticStatus.RESOURCE_LIMIT

        if not coverage.complete:
            return DiagnosticStatus.PARTIAL

        if not hypotheses:
            return DiagnosticStatus.UNSUPPORTED

        return DiagnosticStatus.COMPLETE_WITHIN_MODEL

    def _sections(self, request, hypotheses, evidence, contradictions,
                  recommendations, required, coverage, limitations):
        items = []

        items.append(DiagnosticSection(
            kind="reported_condition",
            title=SECTION_TITLES["reported_condition"],
            items=tuple(_condition_items(request)),
        ))

        classification = _classification(request)

        items.append(DiagnosticSection(
            kind="classification",
            title=SECTION_TITLES["classification"],
            items=tuple(_classification_items(classification)),
        ))

        identity = request.identity if request is not None else None

        items.append(DiagnosticSection(
            kind="identity",
            title=SECTION_TITLES["identity"],
            items=(
                (identity.text,)
                if identity is not None
                else ("identity_not_reported",)
            ),
        ))

        items.append(DiagnosticSection(
            kind="hypotheses",
            title=SECTION_TITLES["hypotheses"],
            items=tuple(
                f"{item.hypothesis_id} [{item.state}] {item.statement}"
                for item in hypotheses
            ),
        ))

        items.append(DiagnosticSection(
            kind="evidence",
            title=SECTION_TITLES["evidence"],
            items=tuple(
                f"{item.evidence_id} [{item.source}] {item.detail}"
                for item in evidence
            ),
        ))

        items.append(DiagnosticSection(
            kind="contradictions",
            title=SECTION_TITLES["contradictions"],
            items=tuple(contradictions),
        ))

        items.append(DiagnosticSection(
            kind="recommendations",
            title=SECTION_TITLES["recommendations"],
            items=tuple(
                f"{item.recommendation_id} [{item.status}] {item.statement}"
                for item in recommendations
            ),
        ))

        items.append(DiagnosticSection(
            kind="required_information",
            title=SECTION_TITLES["required_information"],
            items=tuple(required),
        ))

        items.append(DiagnosticSection(
            kind="coverage",
            title=SECTION_TITLES["coverage"],
            items=tuple(
                f"{name}={state}"
                for name, state in coverage.dimensions
            ),
        ))

        items.append(DiagnosticSection(
            kind="limitations",
            title=SECTION_TITLES["limitations"],
            items=tuple(limitations),
        ))

        return tuple(items)

    # -- raw counts ------------------------------------------------------

    def _raw_hypothesis_count(self, root_cause):
        return len(getattr(root_cause, "hypotheses", ()) or ())

    def _raw_recommendation_count(self, resolution):
        return len(getattr(resolution, "recommendations", ()) or ())


def _raw_categories(root_cause):
    """Categories present in the untruncated root-cause report."""

    return frozenset(
        str(getattr(item, "category", ""))
        for item in getattr(root_cause, "hypotheses", ()) or ()
        if getattr(item, "category", None)
    )


def _with_rank(item, rank):
    return DiagnosticHypothesis(
        hypothesis_id=item.hypothesis_id,
        rule=item.rule,
        category=item.category,
        statement=item.statement,
        state=item.state,
        object_ref=item.object_ref,
        evidence_ids=item.evidence_ids,
        contra_evidence_ids=item.contra_evidence_ids,
        limitations=item.limitations,
        needs=item.needs,
        rank=rank,
    )


def _classification(request):
    if request is None or request.sqlstate is None:
        return {}

    try:
        from .sqlstate_classifier import classify_code
    except ImportError:
        return {}

    classified = classify_code(request.sqlstate)

    if classified is None:
        return {}

    return {
        "catalog_version": "17",
        "catalog_match": bool(classified.condition),
        "specialized_support": bool(classified.specialized_support),
    }


def _classification_items(classification):
    if not classification:
        return ("classification_unavailable",)

    return (
        f"catalog_version={classification.get('catalog_version')}",
        f"catalog_match={str(classification.get('catalog_match')).lower()}",
        (
            "specialized_support="
            + str(classification.get("specialized_support")).lower()
        ),
    )


def _condition_items(request):
    if request is None:
        return ("condition_unavailable",)

    parts = []

    if request.sqlstate:
        parts.append(f"sqlstate={request.sqlstate}")

    if request.condition:
        parts.append(f"condition={request.condition}")

    if request.severity:
        parts.append(f"severity={request.severity}")

    if request.identity is not None:
        parts.append(f"identity={request.identity.text}")

    return parts or ("condition_unavailable",)


# -- evidence-id linking -----------------------------------------------------
#
# The diagnostic unifies evidence ids across three sources. A hypothesis
# already has (rule, hypothesis_id); a resolution recommendation has a rule
# and may or may not correspond to a hypothesis. These helpers let the
# diagnostic map any raw evidence id into the delivered set, so no reference
# points at something that was dropped.

def link_evidence(source_report, evidence_items):
    """Return ``raw_id -> delivered_id`` from a Core 06 report plus evidence."""

    mapping = {}

    index = getattr(source_report, "dimension_index", None)

    if isinstance(index, dict):
        for raw, delivered in index.items():
            if isinstance(raw, str) and isinstance(delivered, str):
                mapping.setdefault(raw, delivered)

    # Fall back to positional matching by evidence content.
    by_detail = {}

    for item in evidence_items:
        by_detail.setdefault((item.kind, item.detail), item.evidence_id)

    return mapping, by_detail


def resolve_reference(raw, mapping, by_detail):
    """Resolve one evidence reference, or return an explicit unavailable id."""

    if not isinstance(raw, str) or not raw:
        return None

    if raw in mapping:
        return mapping[raw]

    if ":" in raw:
        kind, detail = raw.split(":", 1)

        if (kind, detail) in by_detail:
            return by_detail[(kind, detail)]

    return "unavailable"


def identity_from_target(target):
    """Adapt a Core 04 target to a diagnostic identity."""

    if target is None:
        return None

    text = target.qualified() or target.text

    if not text:
        return None

    return DiagnosticIdentity(
        text=text,
        kind=getattr(target, "kind", None),
        schema=getattr(target, "schema", None),
        name=getattr(target, "name", None),
        subobject=getattr(target, "subobject", None),
        generation=getattr(target, "generation", None),
    )


def assemble(request, **reports):
    """Module-level convenience wrapper."""

    return DiagnosticAssembly().assemble(request=request, **reports)


__all__ = [
    "DiagnosticAssembly",
    "assemble",
    "identity_from_target",
    "link_evidence",
    "resolve_reference",
]
