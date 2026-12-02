"""Integrated security validation contracts."""

from dataclasses import dataclass
from enum import StrEnum

from .diagnostic_model import UnifiedDiagnosticReport


class ValidationStatus(StrEnum):
    ANALYZED = "analyzed"
    PARTIAL = "partial"
    EMPTY = "empty"


@dataclass(frozen=True, slots=True)
class MigrationSource:
    filename: str
    source: str

    def __post_init__(self):
        if not isinstance(self.filename, str):
            raise TypeError("Filename required")

        if (
            not self.filename
            or len(self.filename) > 1024
            or "/" in self.filename
            or chr(92) in self.filename
            or any(ord(c) < 32 for c in self.filename)
            or not self.filename.lower().endswith(".sql")
        ):
            raise ValueError("Invalid migration filename")

        if not isinstance(self.source, str):
            raise TypeError("SQL source required")


@dataclass(frozen=True, slots=True)
class ValidationOptions:
    max_analysis_work: int = 50000
    max_findings: int = 1000
    max_response_bytes: int = 200000

    def __post_init__(self):
        for value in (
            self.max_analysis_work,
            self.max_findings,
            self.max_response_bytes,
        ):
            if type(value) is not int or value < 0:
                raise ValueError("Invalid validation option")


@dataclass(frozen=True, slots=True)
class ValidationCoverage:
    files_received: int
    files_attempted: int
    files_analyzed: int
    statements_seen: int
    statements_applied: int
    analysis_work_reserved: int
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SecurityValidationResult:
    status: ValidationStatus
    coverage: ValidationCoverage
    diagnostics: UnifiedDiagnosticReport
    response: str | None
    contract_valid: bool
    effective_permissions_verified: bool = False
    tenant_isolation_verified: bool = False
    live_database_verified: bool = False
    sql_executed: bool = False
    database_modified: bool = False
