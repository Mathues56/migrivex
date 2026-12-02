"""Bounded snapshots of Motor 03 security results for Core 07.

Core 07 never re-implements security analysis. It asks the Engine 03
``SecurityValidationEngine`` to review two isolated snapshots:

- the **historical** snapshot: the ordered migration history only,
- the **proposed** snapshot: the same history plus the candidate migration.

Each review owns independent state, so the historical snapshot is never
mutated by the candidate and no object generation is mixed. The adapter
charges the work Motor 03 reports into the single Core 07 budget instead of
starting a second, silent budget.
"""

from dataclasses import dataclass

from ..security_v2.diagnostic_model import DiagnosticEntry
from ..security_v2.supabase_context import SupabaseContext
from ..security_v2.validation_engine import SecurityValidationEngine
from ..security_v2.validation_model import (
    MigrationSource,
    ValidationOptions,
)
from .security_impact_model import (
    SecurityImpactLimits,
    SecurityImpactV2Error,
    SecuritySnapshotSummary,
)

#: Motor 03 defaults; Core 07 never raises them, only lowers them.
_MAX_ANALYSIS_WORK = ValidationOptions().max_analysis_work
_MAX_FINDINGS = ValidationOptions().max_findings


@dataclass(frozen=True, slots=True)
class SecuritySnapshot:
    """One Motor 03 review plus its non-leaking summary."""

    role: str
    entries: tuple[DiagnosticEntry, ...]
    summary: SecuritySnapshotSummary
    sources: tuple[str, ...]

    def entries_for_source(self, source):
        return tuple(
            entry for entry in self.entries
            if entry.source == source
        )

    def comparable(self, source):
        return self.summary.comparable_source(str(source))


class SecurityImpactAdapter:
    """Run both Motor 03 snapshots under one shared Core 07 budget."""

    def __init__(self, limits=None, *, context=None, budget=None,
                 reasons=None):
        self.limits = (
            SecurityImpactLimits() if limits is None else limits
        )

        if not isinstance(self.limits, SecurityImpactLimits):
            raise TypeError("SecurityImpactLimits required")

        self.context = (
            SupabaseContext() if context is None else context
        )

        if not isinstance(self.context, SupabaseContext):
            raise TypeError("SupabaseContext required")

        if budget is None:
            raise TypeError("Shared budget required")

        self.budget = budget
        self.reasons = set() if reasons is None else reasons

    # -- public API -----------------------------------------------------

    def historical(self, migrations):
        return self.snapshot("historical", migrations)

    def proposed(self, migrations, candidate):
        combined = (*migrations, candidate)

        return self.snapshot("proposed", combined)

    def snapshot(self, role, migrations):
        """Review ``migrations`` and charge the work into the budget.

        The Motor 03 result is always preserved. If the shared budget cannot
        cover the reported work, the snapshot is kept and the truncation is
        recorded, so no coverage is ever claimed after exhaustion.
        """

        if role not in ("historical", "proposed"):
            raise ValueError("Invalid snapshot role")

        sources = tuple(
            _source(filename, sql) for filename, sql in migrations
        )

        options = ValidationOptions(
            max_analysis_work=min(
                self.limits.max_work, _MAX_ANALYSIS_WORK
            ),
            max_findings=min(
                self.limits.max_findings, _MAX_FINDINGS
            ),
        )

        result = SecurityValidationEngine(
            options=options,
            context=self.context,
        ).review(sources)

        coverage = result.coverage

        entries = tuple(result.diagnostics.entries)

        self._charge(role, coverage, entries)

        summary = SecuritySnapshotSummary(
            role=role,
            status=str(result.status),
            complete=(
                result.diagnostics.complete
                and not coverage.reasons
            ),
            reasons=tuple(sorted(set(coverage.reasons))),
            files_received=coverage.files_received,
            files_analyzed=coverage.files_analyzed,
            statements_seen=coverage.statements_seen,
            statements_applied=coverage.statements_applied,
            analysis_work_reserved=coverage.analysis_work_reserved,
            diagnostics_examined=result.diagnostics.examined,
            findings_observed=len(entries),
            sources=tuple(sorted(result.diagnostics.sources)),
        )

        return SecuritySnapshot(
            role=role,
            entries=entries,
            summary=summary,
            sources=result.diagnostics.sources,
        )

    # -- accounting -----------------------------------------------------

    def _charge(self, role, coverage, entries):
        files = coverage.files_received
        work = coverage.analysis_work_reserved
        findings = len(entries)
        evidence = len(entries)

        if not self.budget.reserve_many(
            files=files,
            snapshots=1,
            work=work,
        ):
            self.reasons.add(f"{role}_snapshot_work_limit")

        if findings and not self.budget.reserve_many(
            findings=findings,
            evidence=evidence,
        ):
            self.reasons.add(f"{role}_snapshot_findings_limit")


def _source(filename, sql):
    try:
        return MigrationSource(filename=filename, source=sql)
    except (TypeError, ValueError) as error:
        raise SecurityImpactV2Error(
            "Invalid migration source for security snapshot"
        ) from error


__all__ = [
    "SecurityImpactAdapter",
    "SecuritySnapshot",
]
