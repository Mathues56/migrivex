"""Historical default privilege declarations."""

from dataclasses import dataclass

from .authorization import Principal
from .limits import ResourceBudget
from .model import Evidence
from .privileges import PrivilegeAction
from .state import StateStatus

SUPPORTED_DEFAULTS = {
    "table": frozenset({
        "SELECT",
        "INSERT",
        "UPDATE",
        "DELETE",
        "TRUNCATE",
        "REFERENCES",
        "TRIGGER",
        "ALL",
    }),
    "function": frozenset({
        "EXECUTE",
        "ALL",
    }),
}


@dataclass(frozen=True, slots=True)
class DefaultPrivilegeDeclaration:
    object_kind: str
    schema: str | None
    creator_role: str | None
    principal: Principal
    operation: str
    action: PrivilegeAction
    evidence: Evidence

    def __post_init__(self):
        if not isinstance(self.principal, Principal):
            raise TypeError("Principal required")

        if not isinstance(self.evidence, Evidence):
            raise TypeError("Evidence required")

        if not isinstance(self.action, PrivilegeAction):
            raise ValueError("Invalid action")

        for value in (self.schema, self.creator_role):
            if value is not None and (
                not isinstance(value, str) or not value
            ):
                raise ValueError("Invalid identifier")

        if not isinstance(self.operation, str):
            raise ValueError("Invalid operation")

        if not isinstance(self.object_kind, str):
            raise ValueError("Invalid object kind")

    @property
    def scope(self):
        return (
            "global"
            if self.schema is None
            else "schema"
        )

    @property
    def creator_context_known(self):
        return self.creator_role is not None


class DefaultPrivilegeRegistry:
    """Store declarations separately from existing object grants."""

    def __init__(self, budget=None):
        self.budget = (
            ResourceBudget() if budget is None else budget
        )

        if not isinstance(self.budget, ResourceBudget):
            raise TypeError("ResourceBudget required")

        self._history = []

    def record(self, declaration):
        if not isinstance(
            declaration, DefaultPrivilegeDeclaration
        ):
            raise TypeError(
                "DefaultPrivilegeDeclaration required"
            )

        supported = SUPPORTED_DEFAULTS.get(
            declaration.object_kind, ()
        )

        if declaration.operation not in supported:
            return StateStatus.UNSUPPORTED

        if not self.budget.reserve_many(
            privileges=1,
            declarations=1,
            evidence=1,
        ):
            return StateStatus.LIMIT_REACHED

        self._history.append(declaration)

        return StateStatus.APPLIED

    @property
    def count(self):
        return len(self._history)

    def history(self):
        return tuple(self._history)

    def accounting(self):
        return {
            "scope": "historical_migrations",
            "default_privilege_declarations": self.count,
            "resources": self.budget.snapshot(),
            "defaults_applied_to_objects": False,
            "effective_permissions_verified": False,
            "live_database_verified": False,
            "sql_executed": False,
            "database_modified": False,
        }
