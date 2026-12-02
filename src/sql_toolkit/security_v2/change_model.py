"""Historical security change contracts."""

from dataclasses import dataclass
from enum import StrEnum

from .model import SecurityFinding


class ChangeDirection(StrEnum):
    POTENTIAL_WEAKENING = "potential_weakening"
    POTENTIAL_STRENGTHENING = "potential_strengthening"
    REVIEW_REQUIRED = "review_required"


@dataclass(frozen=True, slots=True)
class SecurityChange:
    direction: ChangeDirection
    finding: SecurityFinding

    def __post_init__(self):
        if not isinstance(
            self.direction, ChangeDirection
        ):
            raise ValueError("Invalid change direction")

        if not isinstance(
            self.finding, SecurityFinding
        ):
            raise TypeError("SecurityFinding required")


@dataclass(frozen=True, slots=True)
class ChangeLimits:
    max_examined: int = 20000
    max_findings: int = 1000

    def __post_init__(self):
        for value in (
            self.max_examined,
            self.max_findings,
        ):
            if type(value) is not int or value < 0:
                raise ValueError("Invalid change limit")


@dataclass(frozen=True, slots=True)
class SecurityChangeReport:
    changes: tuple[SecurityChange, ...]
    examined: int
    complete: bool
    reasons: tuple[str, ...]
    effective_permissions_verified: bool = False
    tenant_isolation_verified: bool = False
    live_database_verified: bool = False
    sql_executed: bool = False
    database_modified: bool = False
