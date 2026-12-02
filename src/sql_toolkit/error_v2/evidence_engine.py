"""Evidence Validation engine (Engine 06, Core 06).

Validates the evidence produced by Cores 01-05 and, optionally, runs the six
cores in order as one internal flow. It never adds evidence and never turns a
partial stage into a complete one: each dimension reports its own state.

The internal flow is the only place the six cores meet. It is deliberately
not a CLI and not an MCP tool; public integration belongs to a later batch.
"""

from . import evidence_validator as validator
from .evidence_model import (
    EVIDENCE_DIMENSIONS,
    EvidenceCoverage,
    EvidenceLimits,
    EvidenceReport,
    EvidenceState,
)
from .limits import ErrorV2Error

#: States that count as a completed dimension for coverage accounting.
_COMPLETE = frozenset({
    EvidenceState.COMPLETE_WITHIN_MODEL,
    EvidenceState.NOT_APPLICABLE,
})


class EvidenceEngine:
    """Validate evidence, and (optionally) run the six cores as one flow."""

    def validate(self, *, sqlstate=None, parse_report=None,
                 sqlstate_report=None, correlation=None,
                 root_cause=None, resolution=None, limits=None):
        """Return an :class:`EvidenceReport` over the supplied stage reports."""

        limits = limits if limits is not None else EvidenceLimits()

        results = [
            validator.validate_error_parsing(parse_report),
            validator.validate_sqlstate(sqlstate_report, parse_report),
            validator.validate_structural_identity(correlation),
            validator.validate_root_causes(root_cause),
            validator.validate_correlation(correlation),
            validator.validate_resolution(resolution),
        ]

        findings_total = sum(len(item.findings) for item in results)

        reasons = []

        if findings_total > limits.max_findings:
            reasons.append("finding_limit_reached")

        complete_count = sum(
            1 for item in results if item.state in _COMPLETE
        )

        reasons.extend(
            f"dimension_not_complete:{item.dimension}"
            for item in results
            if item.state is not EvidenceState.COMPLETE_WITHIN_MODEL
        )

        coverage = EvidenceCoverage(
            complete=not reasons,
            reasons=tuple(sorted(set(reasons))),
            dimensions_complete=complete_count,
            dimensions_total=len(results),
        )

        limitations = []

        for name, value in (
            ("no_parse_report", parse_report),
            ("no_sqlstate_report", sqlstate_report),
            ("no_correlation_report", correlation),
            ("no_root_cause_report", root_cause),
            ("no_resolution_report", resolution),
        ):
            if value is None:
                limitations.append(name)

        return EvidenceReport(
            sqlstate=sqlstate,
            dimensions=tuple(results),
            coverage=coverage,
            limitations=tuple(limitations),
            resources={
                "dimensions": len(results),
                "findings": findings_total,
            },
        )

    # -- integrated flow -------------------------------------------------

    def run(self, error_input, *, ast=None, graph=None, security=None,
            preflight=None, context=None, parse_limits=None,
            resolution_limits=None, limits=None):
        """Run the six cores in order and validate the result.

        Returns ``(evidence_report, stages)`` where ``stages`` maps each core
        to its report in pipeline order.
        """

        from .correlation_engine import CorrelationEngine
        from .error_model import ErrorField
        from .error_parser import ErrorParser
        from .resolution_engine import ResolutionEngine
        from .root_cause_engine import RootCauseEngine
        from .sqlstate_classifier import SQLStateClassifier

        parse_report = ErrorParser().parse(error_input, limits=parse_limits)

        record = parse_report.record
        sqlstate = None if record is None else record.text_of(
            ErrorField.SQLSTATE
        )

        # A syntactically invalid code is not a condition to look up; treating
        # it as one would make the pipeline raise instead of reporting the
        # invalid request. Only a recognized five-character code proceeds.
        if record is None or sqlstate is None or not _is_resolved(
            record, sqlstate
        ):
            report = self.validate(parse_report=parse_report)
            return report, {
                "error_parsing": parse_report,
                "evidence_validation": report,
            }

        sqlstate_report = SQLStateClassifier().classify_record(record)

        root_cause_report = RootCauseEngine().analyze(
            sqlstate, message=record.text_of(ErrorField.MESSAGE),
        )

        targets = _targets(record, sqlstate)

        correlation_report = CorrelationEngine().correlate(
            sqlstate, targets,
            ast=ast, graph=graph, security=security,
            preflight=preflight, context=context,
        )

        resolution_report = ResolutionEngine().recommend(
            sqlstate,
            hypotheses=getattr(root_cause_report, "hypotheses", ()),
            correlation=correlation_report,
            limits=resolution_limits,
        )

        evidence_report = self.validate(
            sqlstate=sqlstate,
            parse_report=parse_report,
            sqlstate_report=sqlstate_report,
            correlation=correlation_report,
            root_cause=root_cause_report,
            resolution=resolution_report,
            limits=limits,
        )

        stages = {
            "error_parsing": parse_report,
            "sqlstate_intelligence": sqlstate_report,
            "root_cause": root_cause_report,
            "context_correlation": correlation_report,
            "resolution_intelligence": resolution_report,
            "evidence_validation": evidence_report,
        }

        return evidence_report, stages


def _is_resolved(record, sqlstate):
    """Whether the record holds ``sqlstate`` as a valid, recognized code.

    An invalid code is preserved in the record for the reader to see, but it
    must not be used as a lookup key downstream.
    """

    from .error_model import ErrorField, ErrorKnowledge

    item = record.value_of(ErrorField.SQLSTATE)

    if item is None:
        return False

    return (
        item.value == sqlstate
        and item.knowledge is not ErrorKnowledge.INVALID
    )


def _targets(record, sqlstate):
    """Build correlation targets from structured identities only.

    A message is not used for identity: it can name an object that is merely
    mentioned, and turning that into a target would assert an identity the
    error never supplied. When no structured identity exists the code itself
    is the only target, which keeps the correlation honest.
    """

    from .correlation_adapter import target_from_text
    from .error_model import ErrorField

    objects = []

    table = record.text_of(ErrorField.TABLE)
    schema = record.text_of(ErrorField.SCHEMA)
    column = record.text_of(ErrorField.COLUMN)
    constraint = record.text_of(ErrorField.CONSTRAINT)

    table_text = f"{schema}.{table}" if schema and table else table

    if table_text:
        objects.append(target_from_text(table_text))

    if column and table_text:
        objects.append(target_from_text(f"{table_text}.{column}"))

    if constraint:
        objects.append(target_from_text(constraint))

    unique = {}

    for target in objects:
        unique.setdefault(target.identity_key(), target)

    ordered = tuple(unique[key] for key in sorted(unique, key=repr))

    if ordered:
        return ordered

    return (target_from_text(sqlstate),)


def run(error_input, **options):
    """Module-level convenience wrapper for the integrated flow."""

    return EvidenceEngine().run(error_input, **options)


def _field(name):
    from .error_model import ErrorField

    try:
        return ErrorField(name)
    except ValueError as error:
        raise ErrorV2Error(f"Unknown error field: {name}") from error


__all__ = [
    "EVIDENCE_DIMENSIONS",
    "EvidenceEngine",
    "run",
]
