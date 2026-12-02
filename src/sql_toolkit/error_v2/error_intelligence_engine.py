"""Unified Error Intelligence V2 entry point (Engine 06, Core 08).

One call runs the whole pipeline:

    input validation -> parsing -> SQLSTATE -> root cause -> correlation
    -> resolution -> evidence validation -> diagnostic assembly
    -> contract validation -> bounded serialization

It reuses `EvidenceEngine().run(...)`; it does not reimplement a core. The
only re-evaluation is the bounded one the spec allows: when correlation admits
new facts, root-cause hypotheses are re-analyzed once with those facts, never
in a loop. Reports supplied by the caller are counted as work, not as zero.

Everything here is static. No SQL is executed, no database is contacted, and
no recommendation is applied.
"""

from .diagnostic_assembly import (
    DiagnosticAssembly,
    identity_from_target,
)
from .diagnostic_contract import (
    serialize,
)
from .diagnostic_model import (
    DiagnosticLimits,
    DiagnosticOptions,
    DiagnosticRequest,
    DiagnosticStatus,
)
from .limits import ErrorV2Error

#: Statuses a caller may reasonably expect without a defect.
_OK_STATUSES = frozenset({
    DiagnosticStatus.COMPLETE_WITHIN_MODEL,
    DiagnosticStatus.PARTIAL,
    DiagnosticStatus.UNSUPPORTED,
    DiagnosticStatus.EMPTY,
})


class DiagnosticResponseLimitError(ErrorV2Error):
    """Even the minimal diagnostic does not fit the transport limit."""


class ErrorIntelligenceV2:
    """Public API for Error Intelligence V2."""

    def __init__(self, limits=None):
        self.limits = limits if limits is not None else DiagnosticLimits()

        if not isinstance(self.limits, DiagnosticLimits):
            raise TypeError("DiagnosticLimits required")

    def diagnose(self, error, *, ast=None, graph=None, security=None,
                 preflight=None, context=None, options=None, limits=None,
                 request=None):
        """Diagnose one error and return a :class:`DiagnosticResult`.

        ``error`` is a text message or a structured mapping. The optional
        report arguments are reports the caller already holds; each is used
        only when supplied. ``request`` overrides the auto-built request when
        a caller wants to state the condition or identity explicitly.
        """

        effective = self.limits if limits is None else limits

        if not isinstance(effective, DiagnosticLimits):
            raise TypeError("DiagnosticLimits required")

        options = options if options is not None else DiagnosticOptions()

        if not isinstance(options, DiagnosticOptions):
            raise TypeError("DiagnosticOptions required")

        self._guard_input(error, effective)

        from .evidence_engine import EvidenceEngine

        evidence_report, stages = EvidenceEngine().run(
            error,
            ast=ast, graph=graph, security=security,
            preflight=preflight, context=context,
            limits=_evidence_limits(effective),
        )

        return self._assemble(
            stages, evidence_report,
            request=request, options=options, limits=effective,
        )

    def diagnose_document(self, error, *, ast=None, graph=None,
                          security=None, preflight=None, context=None,
                          options=None, limits=None, request=None):
        """Run :meth:`diagnose` and return ``(text, document)``.

        The text is the validated JSON contract, bounded in UTF-8 bytes.
        """

        options = options if options is not None else DiagnosticOptions()
        effective = self.limits if limits is None else limits

        result = self.diagnose(
            error,
            ast=ast, graph=graph, security=security,
            preflight=preflight, context=context,
            options=options, limits=effective, request=request,
        )

        max_bytes = (
            options.max_output_bytes
            if options.max_output_bytes is not None
            else effective.max_diagnostic_bytes
        )

        max_bytes = min(max_bytes, effective.max_diagnostic_bytes)

        return serialize(
            result,
            max_bytes=max_bytes,
            limit_error=DiagnosticResponseLimitError,
        )

    # -- internals -------------------------------------------------------

    def _guard_input(self, error, limits):
        if isinstance(error, str):
            size = len(error.encode("utf-8"))

            if size > limits.max_input_bytes:
                raise ErrorV2Error("Error input exceeds byte limit")

            if not error.strip():
                raise ErrorV2Error("Error input is empty")

            return

        if isinstance(error, dict):
            if not error:
                raise ErrorV2Error("Error input is empty")

            total = 0

            for key, value in error.items():
                total += len(str(key).encode("utf-8", "replace"))

                if isinstance(value, str):
                    total += len(value.encode("utf-8", "replace"))

                if total > limits.max_input_bytes:
                    raise ErrorV2Error("Error input exceeds byte limit")

            return

        raise ErrorV2Error("Error input must be text or a mapping")

    def _assemble(self, stages, evidence_report, *, request, options,
                  limits):
        parse_report = stages.get("error_parsing")
        record = getattr(parse_report, "record", None)

        root_cause = stages.get("root_cause")
        correlation = stages.get("context_correlation")
        resolution = stages.get("resolution_intelligence")

        # Bounded re-evaluation: if correlation admitted facts, re-analyze the
        # hypotheses once with them. Never a fixed-point loop.
        facts = _facts_from_correlation(correlation)

        if facts:
            # The identity the facts are keyed by may come from a structured
            # field rather than the message text. Re-analysis must still see
            # that identity, or the admitted fact is never applied.
            message = _identity_text(record, correlation)

            root_cause = _reanalyze(
                root_cause, facts, message, limits,
            )

            resolution = _re_resolve(
                resolution, root_cause, correlation,
            )

        request = (
            request
            if request is not None
            else self._build_request(record, correlation)
        )

        assembled = DiagnosticAssembly(limits).assemble(
            request=request,
            root_cause=root_cause,
            correlation=correlation,
            resolution=resolution,
            evidence=evidence_report,
            limits=limits,
        )

        return assembled

    def _build_request(self, record, correlation):
        sqlstate = None
        condition = None
        severity = None
        source = "unknown"

        if record is not None:
            from .error_model import ErrorField

            sqlstate = record.text_of(ErrorField.SQLSTATE)
            severity = record.text_of(ErrorField.SEVERITY)
            source = str(getattr(record, "source", "unknown"))

        if sqlstate is not None:
            from .sqlstate_classifier import classify_code

            classified = classify_code(sqlstate)

            if classified is not None:
                condition = classified.condition

        identity = None

        for target in getattr(correlation, "targets", ()):
            identity = identity_from_target(target)

            if identity is not None:
                break

        return DiagnosticRequest(
            sqlstate=sqlstate,
            condition=condition,
            severity=severity,
            source=source,
            identity=identity,
        )


def _evidence_limits(limits):
    """Map the diagnostic budget onto the evidence stage's own bounds.

    The diagnostic budget is the outer envelope; the evidence stage still
    charges its own findings budget derived from it, so a diagnostic run
    cannot silently exceed the work the caller admitted.
    """

    from .evidence_model import EvidenceLimits

    return EvidenceLimits(
        max_findings=min(128, limits.max_evidence),
        max_dimensions=16,
        max_work=limits.max_work,
    )


def _facts_from_correlation(correlation):
    """Extract admissible facts from exact correlation matches only.

    A partial or ambiguous match is not a fact; turning it into one would be
    identity by similarity. Only ``exact_match`` contributes, and the fact it
    contributes is exactly what the source established: an AST declaration
    means "declared in the analyzed history", nothing more.
    """

    facts = {}

    for match in getattr(correlation, "matches", ()):
        if str(getattr(match, "status", "")) != "exact_match":
            continue

        target = getattr(match, "target", None)

        if target is None:
            continue

        key = target.qualified() or target.text

        if not key:
            continue

        entry = facts.setdefault(key, {})

        for fact in getattr(match, "facts", ()):
            source = str(getattr(fact, "source", "unknown"))

            if source == "ast":
                entry.setdefault("declared", True)
            elif source == "graph":
                entry.setdefault("referenced", True)

            entry.setdefault(f"correlated_{source}", True)

    return facts


def _reanalyze(root_cause, facts, message, limits):
    """Re-analyze hypotheses once with the admitted facts.

    ``message`` is preserved so a hypothesis keeps its object identity; only
    the facts change. The run is single-pass, never a fixed point.
    """

    from .root_cause_engine import RootCauseEngine
    from .root_cause_model import RootCauseLimits

    sqlstate = getattr(root_cause, "sqlstate", None)

    if sqlstate is None:
        return root_cause

    try:
        return RootCauseEngine().analyze(
            sqlstate,
            message=message,
            facts=facts,
            limits=RootCauseLimits(
                max_rules=min(64, limits.max_evidence),
                max_hypotheses=min(32, limits.max_hypotheses),
                max_evidence=min(64, limits.max_evidence),
                max_comparisons=4096,
                max_work=limits.max_work,
            ),
        )
    except (ErrorV2Error, TypeError, ValueError):
        # A failed re-analysis must not silently become a different
        # diagnosis; keep the original report.
        return root_cause


def _re_resolve(resolution, root_cause, correlation):
    """Re-resolve with the re-evaluated hypotheses."""

    from .resolution_engine import ResolutionEngine

    sqlstate = getattr(resolution, "sqlstate", None)

    if sqlstate is None:
        return resolution

    try:
        return ResolutionEngine().recommend(
            sqlstate,
            hypotheses=getattr(root_cause, "hypotheses", ()),
            correlation=correlation,
        )
    except (ErrorV2Error, TypeError, ValueError):
        return resolution


def _identity_text(record, correlation):
    """Build the identity text the re-analysis must see.

    Root-cause analysis extracts object identities from a message. When the
    identity was supplied structurally (``schema``/``table``), there may be no
    identity in the message at all, so the qualified targets from correlation
    are joined into the text the extractor reads. This does not invent an
    assertion: the targets are the very identities the facts were keyed by.
    """

    from .error_model import ErrorField

    parts = []

    if record is not None:
        message = record.text_of(ErrorField.MESSAGE)

        if message:
            parts.append(message)

    for target in getattr(correlation, "targets", ()):
        qualified = target.qualified() or target.text

        if qualified and qualified not in parts:
            parts.append(qualified)

    return " ".join(parts) if parts else None


def _message_field():
    from .error_model import ErrorField

    return ErrorField.MESSAGE


def diagnose(error, **options):
    """Module-level convenience wrapper."""

    return ErrorIntelligenceV2().diagnose(error, **options)


def diagnose_document(error, **options):
    """Module-level convenience wrapper for the serialized contract."""

    return ErrorIntelligenceV2().diagnose_document(error, **options)


__all__ = [
    "DiagnosticResponseLimitError",
    "ErrorIntelligenceV2",
    "diagnose",
    "diagnose_document",
]
