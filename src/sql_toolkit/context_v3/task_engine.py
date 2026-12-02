"""Task Intelligence engine (Context Optimizer V3, Core 01).

``TaskIntelligenceEngine.analyze`` accepts either a free-text request or a
validated structured mapping, optionally resolves mentioned objects against a
reconstructed historical state, and returns a :class:`TaskReport`.

It is deliberately light: it never runs Preflight, never performs a security
review, never builds a dependency graph and never parses SQL with a second
parser. When the request embeds SQL, the existing AST engine options are
exposed only so a caller can reuse it — Core 01 itself reads the request.
"""

from dataclasses import dataclass

import sql_toolkit.dependency_graph_v2 as dependency_graph

from .limits import TaskLimits, TaskV3Error
from .task_classifier import TaskClassifier
from .task_model import TaskReport
from .task_parser import parse_structured, parse_text


@dataclass(frozen=True, slots=True)
class TaskContext:
    """Optional structural facts the classifier may consult.

    ``migrations`` is the ordered ``(filename, source)`` history. When it is
    supplied, the historical state is reconstructed with Motor 01 (Core 01 of
    Preflight) so a mentioned object can be marked as declared. Nothing is
    inferred when it is absent.
    """

    migrations: tuple = ()
    postgres_version: int | None = None
    project_type: str | None = None


def _state_for(context):
    if context is None or not context.migrations:
        return None

    from sql_toolkit.preflight_v2.migration_state import (
        MigrationStateOrchestrator,
    )

    report = MigrationStateOrchestrator().reconstruct(list(
        context.migrations
    ))

    return report.historical_state


class TaskIntelligenceEngine:
    """Classify one request as a deterministic task."""

    def __init__(self, limits=None):
        self.limits = TaskLimits() if limits is None else limits

        if not isinstance(self.limits, TaskLimits):
            raise TypeError("TaskLimits required")

    # -- public API -----------------------------------------------------

    def analyze(self, request, *, context=None, limits=None):
        """Classify ``request``.

        ``request`` is either a string or a mapping. Invalid input raises
        :class:`ValueError`; a request that cannot fit the limits raises
        :class:`TaskV3Error`. Neither returns a guessed answer.
        """

        if limits is not None and not isinstance(limits, TaskLimits):
            raise TypeError("TaskLimits required")

        effective = self.limits if limits is None else limits

        if isinstance(request, dict):
            parsed = parse_structured(request)
        elif isinstance(request, str):
            parsed = parse_text(request)
        else:
            raise ValueError("Request must be text or an object")

        state = _state_for(context)

        return TaskClassifier().classify(
            parsed, state=state, limits=effective,
        )

    def classify_text(self, text, *, state=None, limits=None):
        """Classify a text request against an already reconstructed state."""

        parsed = parse_text(text)

        return TaskClassifier().classify(
            parsed,
            state=state,
            limits=self.limits if limits is None else limits,
        )

    def classify_structured(self, request, *, state=None, limits=None):
        parsed = parse_structured(request)

        return TaskClassifier().classify(
            parsed,
            state=state,
            limits=self.limits if limits is None else limits,
        )

    # -- reuse helpers ---------------------------------------------------

    @staticmethod
    def extract_structured_sql(source, filename):
        """Expose Motor 02's structural extraction for embedded SQL.

        This is the existing engine, reused unchanged; Core 01 does not
        create a second graph.
        """

        return dependency_graph.extract_structured(source, filename)

    @staticmethod
    def require_report(report):
        if not isinstance(report, TaskReport):
            raise TaskV3Error("TaskReport required")

        return report


__all__ = [
    "TaskContext",
    "TaskIntelligenceEngine",
]
