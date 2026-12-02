"""Orchestrate historical reconstruction and candidate proposal.

The historical registry is folded once from the ordered migration history
and then *kept pristine*. The candidate migration is replayed on an
independent copy, so the historical snapshot is never mutated by it. The
result states explicitly that nothing ran against a database and that no
declared state is a live or effective state.
"""

from dataclasses import dataclass

from .ast_adapter import MigrationAstAdapter
from .limits import MigrationLimits, build_budget
from .model import (
    CoverageState,
    DomainState,
    MigrationStateReport,
    SchemaState,
)
from .transitions import _Registry

#: Structural domains this core can reason about. ``constraints`` and
#: ``indexes`` are tracked only as known/unknown here; their semantics
#: belong to the future integrity core.
DOMAINS = ("schemas", "tables", "columns", "constraints", "indexes")


@dataclass
class _Folded:
    state: SchemaState
    transitions: tuple
    reasons: set
    unknown_domains: set
    declarations_seen: int


def _coverage(reasons, unknown_domains):
    complete = not reasons and not unknown_domains

    domains = tuple(
        (
            name,
            DomainState.UNKNOWN
            if name in unknown_domains
            else DomainState.KNOWN,
        )
        for name in DOMAINS
    )

    # ``columns`` is unknown whenever ``tables`` is, because a column
    # cannot be trusted if its table could not be reconstructed.
    if "tables" in unknown_domains and "columns" not in unknown_domains:
        domains = tuple(
            (name, DomainState.UNKNOWN if name == "columns" else state)
            for name, state in domains
        )

    return CoverageState(
        complete=complete,
        reasons=tuple(sorted(reasons)),
        domains=domains,
    )


class MigrationStateOrchestrator:
    """Reconstruct historical state and propose one candidate against it."""

    def __init__(self, limits=None):
        self.limits = MigrationLimits() if limits is None else limits

        if not isinstance(self.limits, MigrationLimits):
            raise TypeError("MigrationLimits required")

    # -- internal -------------------------------------------------------

    def _registry(self):
        return _Registry(build_budget(self.limits))

    def _fold(self, migrations, registry):
        adapter = MigrationAstAdapter(registry)

        reasons = set()
        unknown = set()
        declarations = 0
        seen_names = set()

        for filename, source in migrations:

            if not isinstance(filename, str) or not filename:
                raise ValueError("Migration filename required")

            if filename in seen_names:
                reasons.add("duplicate_migration_filename")
                unknown.add("tables")
                break

            seen_names.add(filename)

            report = adapter.ingest(source, filename)

            declarations += report.statements_seen

            if not report.coverage_complete:
                reasons.update(report.reasons)
                reasons.add("ingestion_incomplete")

            unknown.update(report.unknown_domains)

            if report.parse_failed:
                # A parse failure loses the rest of the file and every
                # later migration cannot be ordered reliably.
                reasons.add("parse_error")
                unknown.add("tables")
                break

            if not registry.budget.complete:
                reasons.update(registry.budget.truncation_reasons)
                break

        return _Folded(
            state=registry.snapshot(),
            transitions=registry.transitions,
            reasons=reasons,
            unknown_domains=unknown,
            declarations_seen=declarations,
        )

    # -- public API -----------------------------------------------------

    def reconstruct(self, migrations):
        """Fold an ordered history into a declared historical state.

        ``migrations`` is an iterable of ``(filename, source_text)`` pairs
        in application order. Returns a :class:`MigrationStateReport` whose
        ``proposed_state`` equals the historical state.
        """

        migrations = self._normalize(migrations)

        registry = self._registry()
        folded = self._fold(migrations, registry)

        coverage = _coverage(folded.reasons, folded.unknown_domains)

        return MigrationStateReport(
            historical_state=folded.state,
            proposed_state=folded.state,
            transitions=folded.transitions,
            coverage=coverage,
            resources=self._resources(registry, folded.declarations_seen),
            candidate_isolated=True,
        )

    def propose(self, migrations, candidate):
        """Replay historical migrations, then one candidate, on a copy.

        ``candidate`` is ``(filename, source_text)``. The returned report
        carries both the untouched historical state and the proposed state
        after the candidate. The historical registry is never mutated by
        the candidate because the candidate runs on a separate registry
        seeded from the historical snapshot.
        """

        migrations = self._normalize(migrations)

        if (
            not isinstance(candidate, tuple)
            or len(candidate) != 2
        ):
            raise ValueError("Candidate must be (filename, source)")

        filename, source = candidate

        if not isinstance(filename, str) or not filename:
            raise ValueError("Candidate filename required")

        if not isinstance(source, str):
            raise ValueError("Candidate source required")

        history_registry = self._registry()
        folded = self._fold(migrations, history_registry)

        historical_state = folded.state
        historical_transitions = folded.transitions

        reasons = set(folded.reasons)
        unknown = set(folded.unknown_domains)

        # Replay the candidate on a copy so the historical registry and its
        # state objects stay untouched.
        candidate_registry = self._registry()
        candidate_registry.restore(
            historical_state, historical_transitions
        )

        candidate_adapter = MigrationAstAdapter(candidate_registry)
        candidate_report = candidate_adapter.ingest(source, filename)

        reasons.update(candidate_report.reasons)
        unknown.update(candidate_report.unknown_domains)

        if not candidate_report.coverage_complete:
            reasons.add("candidate_incomplete")

        if candidate_report.parse_failed:
            reasons.add("candidate_parse_error")
            unknown.add("tables")

        proposed_state = candidate_registry.snapshot()

        candidate_transitions = tuple(
            transition
            for transition in candidate_registry.transitions[
                len(historical_transitions):
            ]
        )

        # The historical state snapshot must remain untouched: the candidate
        # ran on a separate registry, so the historical object is the same
        # instance it was before. Report isolation as a verified fact only
        # when that holds.
        isolated = (
            history_registry.state is historical_state
            and historical_state is folded.state
        )

        if not isolated:
            reasons.add("candidate_isolation_violated")

        coverage = _coverage(reasons, unknown)

        resources = self._resources(
            history_registry,
            folded.declarations_seen + candidate_report.statements_seen,
        )

        return MigrationStateReport(
            historical_state=historical_state,
            proposed_state=proposed_state,
            transitions=candidate_transitions,
            coverage=coverage,
            resources=resources,
            candidate_isolated=isolated,
        )

    # -- helpers --------------------------------------------------------

    @staticmethod
    def _normalize(migrations):
        if migrations is None:
            return ()

        normalized = []

        for item in migrations:
            if not isinstance(item, tuple) or len(item) != 2:
                raise ValueError("Migrations must be (filename, source)")

            normalized.append(item)

        return tuple(normalized)

    @staticmethod
    def _resources(registry, declarations_seen):
        snapshot = registry.budget.snapshot()

        return {
            "declarations_seen": declarations_seen,
            "transitions_recorded": registry.transition_count,
            "budget": snapshot,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
            "effective_schema_verified": False,
        }


__all__ = [
    "DOMAINS",
    "MigrationStateOrchestrator",
]
