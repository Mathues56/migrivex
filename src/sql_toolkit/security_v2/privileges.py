"""Historical privilege declarations for static security analysis."""

from dataclasses import dataclass
from enum import StrEnum

from .authorization import Principal, PrincipalKind
from .limits import ResourceBudget
from .model import Evidence, ObjectIdentity
from .state import StateStatus


class PrivilegeAction(StrEnum):
    GRANT = "grant"
    REVOKE = "revoke"


class PrivilegeScope(StrEnum):
    OBJECT = "object"
    COLUMN = "column"


@dataclass(frozen=True, slots=True)
class PrivilegeDeclaration:
    target: ObjectIdentity
    principal: Principal
    action: PrivilegeAction
    operation: str
    evidence: Evidence
    principal_identity: ObjectIdentity | None = None
    columns: tuple[str, ...] | None = None
    grant_option: bool = False

    def __post_init__(self):
        if not isinstance(self.target, ObjectIdentity):
            raise TypeError("ObjectIdentity required")

        if not isinstance(self.principal, Principal):
            raise TypeError("Principal required")

        if not isinstance(self.action, PrivilegeAction):
            raise ValueError("Invalid privilege action")

        if not isinstance(self.evidence, Evidence):
            raise TypeError("Evidence required")

        if not isinstance(self.operation, str):
            raise ValueError("Privilege operation required")

        if not self.operation or not self.operation.isascii():
            raise ValueError("Invalid privilege operation")

        if self.operation != self.operation.upper():
            raise ValueError("Operation must be normalized")

        if type(self.grant_option) is not bool:
            raise ValueError("Invalid grant option")

        if self.principal.kind == PrincipalKind.PUBLIC:
            if self.principal_identity is not None:
                raise ValueError("PUBLIC has no role identity")

        elif self.principal_identity is not None:
            identity = self.principal_identity

            if not isinstance(identity, ObjectIdentity):
                raise TypeError("Invalid principal identity")

            if identity.kind != "role":
                raise ValueError("Role identity required")

            if identity.name != self.principal.name:
                raise ValueError("Principal identity mismatch")

        if self.columns is not None:
            if not isinstance(self.columns, tuple):
                raise ValueError("Columns must be immutable")

            if not self.columns:
                raise ValueError("Empty column declaration")

            if not all(
                isinstance(column, str) and column
                for column in self.columns
            ):
                raise ValueError("Invalid column identifier")

            if len(set(self.columns)) != len(self.columns):
                raise ValueError("Duplicate column identifier")

    @property
    def scope(self):
        if self.columns is not None:
            return PrivilegeScope.COLUMN

        return PrivilegeScope.OBJECT


SUPPORTED_OPERATIONS = {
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
    "schema": frozenset({
        "USAGE",
        "CREATE",
        "ALL",
    }),
    "function": frozenset({
        "EXECUTE",
        "ALL",
    }),
    "procedure": frozenset({
        "EXECUTE",
        "ALL",
    }),
    "sequence": frozenset({
        "USAGE",
        "SELECT",
        "UPDATE",
        "ALL",
    }),
}


COLUMN_OPERATIONS = frozenset({
    "SELECT",
    "INSERT",
    "UPDATE",
    "REFERENCES",
    "ALL",
})


class PrivilegeRegistry:
    """Store bounded declarations, never effective ACL claims."""

    def __init__(self, budget=None):
        self.budget = (
            ResourceBudget() if budget is None else budget
        )

        if not isinstance(self.budget, ResourceBudget):
            raise TypeError("ResourceBudget required")

        self._history = []
        self._by_target = {}
        self._by_principal = {}

    @staticmethod
    def _supported(declaration):
        operations = SUPPORTED_OPERATIONS.get(
            declaration.target.kind
        )

        if operations is None:
            return False

        if declaration.operation not in operations:
            return False

        if declaration.scope == PrivilegeScope.COLUMN:
            return (
                declaration.target.kind == "table"
                and declaration.operation in COLUMN_OPERATIONS
            )

        return True

    def record(self, declaration):
        if not isinstance(declaration, PrivilegeDeclaration):
            raise TypeError("PrivilegeDeclaration required")

        if not self._supported(declaration):
            return StateStatus.UNSUPPORTED

        column_count = (
            len(declaration.columns)
            if declaration.columns is not None
            else 1
        )

        if not self.budget.reserve_many(
            privileges=column_count,
            declarations=1,
            evidence=1,
        ):
            return StateStatus.LIMIT_REACHED

        index = len(self._history)

        self._history.append(declaration)

        self._by_target.setdefault(
            declaration.target, []
        ).append(index)

        self._by_principal.setdefault(
            (
                declaration.principal,
                declaration.principal_identity,
            ),
            [],
        ).append(index)

        return StateStatus.APPLIED

    @property
    def count(self):
        return len(self._history)

    def history(self):
        return tuple(self._history)

    def for_target(self, identity):
        if not isinstance(identity, ObjectIdentity):
            raise TypeError("ObjectIdentity required")

        return tuple(
            self._history[index]
            for index in self._by_target.get(identity, ())
        )

    def for_principal(self, principal, identity=None):
        if not isinstance(principal, Principal):
            raise TypeError("Principal required")

        return tuple(
            self._history[index]
            for index in self._by_principal.get(
                (principal, identity), ()
            )
        )

    def accounting(self):
        return {
            "scope": "historical_migrations",
            "privilege_declarations": self.count,
            "indexed_targets": len(self._by_target),
            "indexed_principals": len(self._by_principal),
            "resources": self.budget.snapshot(),
            "effective_permissions_verified": False,
            "live_database_verified": False,
            "sql_executed": False,
            "database_modified": False,
        }
