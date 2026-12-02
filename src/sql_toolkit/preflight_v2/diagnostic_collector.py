"""Deduplication, correlation and coverage assembly for preflight findings.

The collector is the single place where consolidated findings become a
:class:`PreflightResult`. It never classifies and never invents a finding: it
merges observations of the *same* structural fact, keeps observations of
different objects apart, orders the output deterministically and states
coverage per domain.

The deduplication key is :meth:`RiskFinding.identity_key`, which already
includes the rule, dimension, subject, statement, consequence class and the
sorted evidence identities. Two findings collapse only when every one of
those agrees, so distinct objects, generations and candidate operations are
never merged into one alert.
"""

from collections import Counter

from .risk_model import (
    COVERAGE_DOMAINS,
    DiagnosticCoverage,
    DiagnosticState,
    PreflightResult,
    RiskFinding,
    RiskSeverity,
)

#: Ordering of states, most complete first, used to pick the strongest
#: statement when the same domain is reported twice.
_STATE_ORDER = {
    DiagnosticState.COMPLETE_WITHIN_MODEL: 0,
    DiagnosticState.NOT_APPLICABLE: 1,
    DiagnosticState.PARTIAL: 2,
    DiagnosticState.UNKNOWN: 3,
    DiagnosticState.UNSUPPORTED: 4,
    DiagnosticState.NOT_RUN: 5,
}

_COVERAGE_LIMITATION = (
    (
        "A domain reported as complete is complete only within this model; "
        "it is not a statement about a live database."
    ),
    (
        "The absence of a finding in a domain is not evidence that the "
        "corresponding risk is absent."
    ),
)


def _evidence_order(evidence):
    """Ordering key for one evidence item, tolerating an absent generation."""

    key = evidence.identity_key()

    return (*key[:-1], -1 if key[-1] is None else key[-1])


def structural_key(finding):
    """The identity used to decide whether two findings are the same fact.

    This is :meth:`RiskFinding.identity_key` with the optional evidence
    ``generation`` normalized so an absent generation is orderable alongside
    an integer one. Two observations of the same fact still collapse; two
    different objects still do not.
    """

    return (
        finding.rule_id,
        str(finding.dimension),
        finding.subject,
        finding.statement_index,
        finding.consequence,
        tuple(sorted(
            _evidence_order(item) for item in finding.evidence
        )),
    )


def _severity_rank(severity):
    for index, value in enumerate(RiskSeverity):
        if value == severity:
            return index

    raise ValueError("Unknown severity")


def _confidence_rank(confidence):
    from .risk_model import RiskConfidence

    return {value: index for index, value in enumerate(RiskConfidence)}[
        confidence
    ]


def _merge(first, second):
    """Merge two findings of identical structural identity.

    The identity (rule, dimension, subject, statement, consequence and
    evidence) is equal by construction, so this keeps the stronger severity,
    the stronger confidence and the union of the collected metadata.
    """

    if _severity_rank(second.severity) < _severity_rank(first.severity):
        stronger, weaker = second, first
    else:
        stronger, weaker = first, second

    confidence = (
        stronger.confidence
        if _confidence_rank(stronger.confidence)
        <= _confidence_rank(weaker.confidence)
        else weaker.confidence
    )

    evidence = {
        item.identity_key(): item
        for item in (*first.evidence, *second.evidence)
    }

    return RiskFinding(
        finding_id=stronger.finding_id,
        rule_id=stronger.rule_id,
        dimension=stronger.dimension,
        severity=stronger.severity,
        confidence=confidence,
        subject=stronger.subject,
        statement_index=stronger.statement_index,
        message=stronger.message,
        consequence=stronger.consequence,
        evidence=tuple(
            evidence[key] for key in sorted(evidence)
        ),
        recommendations=tuple(
            recommendations
            for recommendations in dict.fromkeys(
                (*first.recommendations, *second.recommendations)
            )
        ),
        origin_rules=tuple(dict.fromkeys(
            (*stronger.origin_rules, *weaker.origin_rules)
        )),
        origin_cores=tuple(dict.fromkeys(
            (*stronger.origin_cores, *weaker.origin_cores)
        )),
        conditions=tuple(dict.fromkeys(
            (*stronger.conditions, *weaker.conditions)
        )),
        unknowns=tuple(dict.fromkeys(
            (*stronger.unknowns, *weaker.unknowns)
        )),
        limitations=tuple(dict.fromkeys(
            (*stronger.limitations, *weaker.limitations)
        )),
    )


def merge_findings(findings):
    """Collapse identical structural identities, strongest observation wins."""

    merged = {}

    for finding in findings:
        key = structural_key(finding)

        if key in merged:
            merged[key] = _merge(merged[key], finding)
        else:
            merged[key] = finding

    return tuple(merged.values())


def rank_findings(findings):
    """Deterministic order: severity, rule, statement, subject, id."""

    return tuple(sorted(
        findings,
        key=lambda item: (
            _severity_rank(item.severity),
            item.rule_id,
            item.statement_index,
            item.subject,
            item.finding_id,
        ),
    ))


def correlate(findings):
    """Group findings that describe the same subject and statement.

    The correlation is reported as a count so a reader can see that several
    dimensions pointed at one object. Findings are never merged across
    dimensions or rules: different consequences stay different findings.
    """

    groups = {}

    for finding in findings:
        groups.setdefault(
            (finding.subject, finding.statement_index), []
        ).append(finding)

    return {
        key: tuple(items) for key, items in groups.items()
    }


#: Coverage domain -> the risk dimensions whose findings it accounts for.
#: A domain with no mapped dimension reports no finding count of its own; it
#: still reports its state, because coverage is not a finding count.
_DOMAIN_DIMENSIONS = {
    "ast": (),
    "structural_state": ("STRUCTURAL",),
    "operations": (),
    "dependencies": ("DEPENDENCY",),
    "compatibility": ("COMPATIBILITY",),
    "integrity": ("INTEGRITY",),
    "locks": ("AVAILABILITY", "TRANSACTION"),
    "security": ("SECURITY",),
    "diagnostics": ("COVERAGE",),
    "serialization": (),
}


def _domain_findings(counted, domain):
    return sum(
        counted.get(dimension, 0)
        for dimension in _DOMAIN_DIMENSIONS.get(domain, ())
    )


class DiagnosticCollector:
    """Assemble a :class:`PreflightResult` from classified findings."""

    def __init__(self, limits=None):
        self.limits = limits

    # -- public API -----------------------------------------------------

    def collect(
        self,
        *,
        findings,
        sources,
        domains,
        resources=None,
        limitations=(),
        budget_exhausted=(),
        serialization=DiagnosticState.NOT_RUN,
        serialization_reason="serialization_not_attempted",
    ):
        """Return the consolidated result.

        ``domains`` maps a coverage domain name to ``(state, reasons)``.
        A missing domain is reported as ``NOT_RUN`` with the reason
        ``not_reported``, never silently omitted.
        """

        merged = merge_findings(findings)

        counted = Counter(
            finding.dimension.value for finding in merged
        )

        limit = (
            20000 if self.limits is None else self.limits.max_findings
        )

        excluded = ()

        if len(merged) > limit:
            ordered = rank_findings(merged)
            merged = ordered[:limit]
            excluded = ("findings_limit",)

        findings_ranked = rank_findings(merged)

        coverage = self._coverage(
            findings_ranked, tuple(sources), dict(domains), excluded,
            serialization, serialization_reason,
        )

        criticals = sum(
            1 for finding in findings_ranked
            if finding.severity == RiskSeverity.CRITICAL
        )

        correlation_groups = correlate(findings_ranked)

        usage = dict(resources or {})

        usage.setdefault("findings_returned", len(findings_ranked))
        usage.setdefault("findings_offered", len(merged) + len(excluded))
        usage.setdefault(
            "correlated_subjects",
            sum(
                1 for items in correlation_groups.values()
                if len({item.rule_id for item in items}) > 1
            ),
        )
        usage.setdefault(
            "dimensions_with_findings",
            len({finding.dimension.value for finding in findings_ranked}),
        )
        usage.setdefault("budget_exhausted", bool(budget_exhausted))
        usage.setdefault("dimension_counts", dict(sorted(counted.items())))

        return PreflightResult(
            findings=findings_ranked,
            coverage=coverage,
            sources=tuple(sources),
            resources=usage,
            limitations=tuple(dict.fromkeys(
                (*limitations, *_COVERAGE_LIMITATION)
            )),
            criticals=criticals,
        )

    # -- coverage -------------------------------------------------------

    @staticmethod
    def _coverage(findings, sources, domains, excluded, serialization,
                  serialization_reason):
        counted = Counter(
            finding.dimension.value for finding in findings
        )

        entries = []

        for domain in COVERAGE_DOMAINS:
            if domain == "serialization":
                if serialization in (
                    DiagnosticState.COMPLETE_WITHIN_MODEL,
                    DiagnosticState.NOT_APPLICABLE,
                ):
                    entries.append(DiagnosticCoverage(
                        domain=domain,
                        state=serialization,
                        findings=_domain_findings(counted, domain),
                    ))
                else:
                    entries.append(DiagnosticCoverage(
                        domain=domain,
                        state=serialization,
                        reasons=(serialization_reason,),
                        findings=_domain_findings(counted, domain),
                    ))
                continue

            state, reasons = domains.get(
                domain, (DiagnosticState.NOT_RUN, ("not_reported",))
            )

            if not isinstance(state, DiagnosticState):
                raise TypeError("Coverage state required")

            if domain == "diagnostics" and excluded:
                state = DiagnosticState.PARTIAL
                reasons = (*reasons, *excluded)

            entries.append(DiagnosticCoverage(
                domain=domain,
                state=state,
                reasons=tuple(reasons),
                findings=_domain_findings(counted, domain),
            ))

        return tuple(entries)


def coverage_state(complete, reasons, *, ran=True, applicable=True):
    """Translate one core's completeness statement into a domain state.

    Returns ``(state, reasons)``. A component that did not run is
    ``NOT_RUN`` with a reason, never ``COMPLETE``; an incomplete component is
    ``PARTIAL`` with its own reasons, never silently clean.
    """

    reasons = tuple(dict.fromkeys(
        item for item in reasons if isinstance(item, str) and item
    ))

    if not applicable:
        return DiagnosticState.NOT_APPLICABLE, ()

    if not ran:
        return (
            DiagnosticState.NOT_RUN,
            reasons or ("component_not_executed",),
        )

    if complete:
        return DiagnosticState.COMPLETE_WITHIN_MODEL, ()

    return (
        DiagnosticState.PARTIAL,
        reasons or ("component_incomplete",),
    )


__all__ = [
    "DiagnosticCollector",
    "correlate",
    "coverage_state",
    "merge_findings",
    "rank_findings",
    "structural_key",
]
