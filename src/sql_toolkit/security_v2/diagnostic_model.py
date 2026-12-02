"""Unified security diagnostic contracts."""

from dataclasses import dataclass
from enum import StrEnum

from .change_model import ChangeDirection
from .model import SecurityFinding


class DiagnosticSource(StrEnum):
    RLS = "rls"
    OBJECT = "object"
    SUPABASE = "supabase"
    CHANGE = "change"


@dataclass(frozen=True, slots=True)
class DiagnosticLimits:
    max_examined: int = 20000
    max_findings: int = 1000
    max_response_bytes: int = 200000

    def __post_init__(self):
        for value in (
            self.max_examined,
            self.max_findings,
            self.max_response_bytes,
        ):
            if type(value) is not int or value < 0:
                raise ValueError("Invalid diagnostic limit")


@dataclass(frozen=True, slots=True)
class DiagnosticEntry:
    source: DiagnosticSource
    finding: SecurityFinding
    direction: ChangeDirection | None = None

    def __post_init__(self):
        if not isinstance(
            self.source, DiagnosticSource
        ):
            raise TypeError("DiagnosticSource required")

        if not isinstance(
            self.finding, SecurityFinding
        ):
            raise TypeError("SecurityFinding required")

        if self.source == DiagnosticSource.CHANGE:
            if not isinstance(
                self.direction, ChangeDirection
            ):
                raise ValueError("Change direction required")

        elif self.direction is not None:
            raise ValueError("Unexpected change direction")


@dataclass(frozen=True, slots=True)
class DiagnosticBatch:
    source: DiagnosticSource
    entries: tuple[DiagnosticEntry, ...]
    complete: bool
    reasons: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(
            self.source, DiagnosticSource
        ):
            raise TypeError("DiagnosticSource required")

        if type(self.complete) is not bool:
            raise ValueError("Invalid coverage state")

        if not isinstance(self.entries, tuple):
            raise TypeError("Immutable entries required")

        if not all(
            isinstance(item, DiagnosticEntry)
            and item.source == self.source
            for item in self.entries
        ):
            raise ValueError("Invalid batch entries")

        if not isinstance(self.reasons, tuple):
            raise TypeError("Immutable reasons required")

        if not all(
            isinstance(item, str) and item
            for item in self.reasons
        ):
            raise ValueError("Invalid coverage reasons")

        if self.complete and self.reasons:
            raise ValueError("Conflicting coverage state")


@dataclass(frozen=True, slots=True)
class UnifiedDiagnosticReport:
    entries: tuple[DiagnosticEntry, ...]
    examined: int
    duplicates: int
    complete: bool
    reasons: tuple[str, ...]
    sources: tuple[str, ...]
    effective_permissions_verified: bool = False
    tenant_isolation_verified: bool = False
    live_database_verified: bool = False
    sql_executed: bool = False
    database_modified: bool = False
