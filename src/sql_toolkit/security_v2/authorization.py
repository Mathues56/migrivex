"""Conservative authorization declaration registry."""

from dataclasses import dataclass, replace
from enum import StrEnum

from .limits import ResourceBudget
from .model import Evidence, ObjectIdentity
from .state import StateStatus


class PrincipalKind(StrEnum):
    NAMED_ROLE = "named_role"
    PUBLIC = "public"


@dataclass(frozen=True, slots=True)
class Principal:
    kind: PrincipalKind
    name: str | None = None

    def __post_init__(self):
        if not isinstance(self.kind, PrincipalKind):
            raise ValueError("Invalid principal kind")

        if self.kind == PrincipalKind.NAMED_ROLE:
            if not isinstance(self.name, str) or not self.name:
                raise ValueError("Role name required")

        elif self.name is not None:
            raise ValueError("PUBLIC cannot have a role name")


@dataclass(frozen=True, slots=True)
class RoleAttributes:
    can_login: bool | None = None
    inherit: bool | None = None
    bypass_rls: bool | None = None
    superuser: bool | None = None

    def __post_init__(self):
        for value in (
            self.can_login,
            self.inherit,
            self.bypass_rls,
            self.superuser,
        ):
            if value is not None and type(value) is not bool:
                raise ValueError("Invalid role attribute")


@dataclass(frozen=True, slots=True)
class RoleState:
    identity: ObjectIdentity
    attributes: RoleAttributes
    evidence: Evidence


@dataclass(frozen=True, slots=True)
class RoleTransition:
    action: str
    before: RoleState | None
    after: RoleState | None
    evidence: Evidence


@dataclass(frozen=True, slots=True)
class MembershipDeclaration:
    granted_role: ObjectIdentity
    member_role: ObjectIdentity
    is_grant: bool
    evidence: Evidence


@dataclass(frozen=True, slots=True)
class AuthorizationResult:
    status: StateStatus
    identity: ObjectIdentity | None = None


class AuthorizationRegistry:
    """Record declarations without claiming effective access."""

    def __init__(self, budget=None):
        self.budget = (
            ResourceBudget() if budget is None else budget
        )

        if not isinstance(self.budget, ResourceBudget):
            raise TypeError("ResourceBudget required")

        self._roles = {}
        self._generations = {}
        self._role_history = []
        self._membership_history = []

    @staticmethod
    def _validate_name(name):
        if not isinstance(name, str) or not name:
            raise ValueError("Role name required")

    @staticmethod
    def _validate_evidence(evidence):
        if not isinstance(evidence, Evidence):
            raise TypeError("Evidence required")

    def lookup_role(self, name):
        self._validate_name(name)
        return self._roles.get(name)

    def create_role(self, name, attributes, evidence):
        self._validate_name(name)
        self._validate_evidence(evidence)

        if not isinstance(attributes, RoleAttributes):
            raise TypeError("RoleAttributes required")

        existing = self._roles.get(name)

        if existing is not None:
            return AuthorizationResult(
                StateStatus.CONFLICT,
                existing.identity,
            )

        generation = self._generations.get(name, 0) + 1

        if not self.budget.reserve_many(
            objects=1,
            declarations=1,
            evidence=1,
        ):
            return AuthorizationResult(
                StateStatus.LIMIT_REACHED
            )

        identity = ObjectIdentity(
            kind="role",
            schema=None,
            name=name,
            generation=generation,
        )

        state = RoleState(
            identity=identity,
            attributes=attributes,
            evidence=evidence,
        )

        self._roles[name] = state
        self._generations[name] = generation

        self._role_history.append(
            RoleTransition(
                action="create_role",
                before=None,
                after=state,
                evidence=evidence,
            )
        )

        return AuthorizationResult(
            StateStatus.APPLIED,
            identity,
        )

    def alter_role(self, name, evidence, **changes):
        self._validate_name(name)
        self._validate_evidence(evidence)

        allowed = {
            "can_login",
            "inherit",
            "bypass_rls",
            "superuser",
        }

        if not changes or not set(changes).issubset(allowed):
            return AuthorizationResult(
                StateStatus.UNSUPPORTED
            )

        before = self._roles.get(name)

        if before is None:
            return AuthorizationResult(StateStatus.UNKNOWN)

        attributes = replace(before.attributes, **changes)

        if not self.budget.reserve_many(
            declarations=1,
            evidence=1,
        ):
            return AuthorizationResult(
                StateStatus.LIMIT_REACHED,
                before.identity,
            )

        after = replace(
            before,
            attributes=attributes,
            evidence=evidence,
        )

        self._roles[name] = after

        self._role_history.append(
            RoleTransition(
                action="alter_role",
                before=before,
                after=after,
                evidence=evidence,
            )
        )

        return AuthorizationResult(
            StateStatus.APPLIED,
            after.identity,
        )

    def drop_role(self, name, evidence):
        self._validate_name(name)
        self._validate_evidence(evidence)

        before = self._roles.get(name)

        if before is None:
            return AuthorizationResult(StateStatus.UNKNOWN)

        if not self.budget.reserve_many(
            declarations=1,
            evidence=1,
        ):
            return AuthorizationResult(
                StateStatus.LIMIT_REACHED,
                before.identity,
            )

        del self._roles[name]

        self._role_history.append(
            RoleTransition(
                action="drop_role",
                before=before,
                after=None,
                evidence=evidence,
            )
        )

        return AuthorizationResult(
            StateStatus.APPLIED,
            before.identity,
        )

    def record_membership(
        self,
        granted_role,
        member_role,
        is_grant,
        evidence,
    ):
        self._validate_evidence(evidence)

        if type(is_grant) is not bool:
            raise ValueError("Boolean membership action required")

        granted = self.lookup_role(granted_role)
        member = self.lookup_role(member_role)

        if granted is None or member is None:
            return AuthorizationResult(StateStatus.UNKNOWN)

        if granted.identity == member.identity:
            return AuthorizationResult(StateStatus.CONFLICT)

        if not self.budget.reserve_many(
            memberships=1,
            declarations=1,
            evidence=1,
        ):
            return AuthorizationResult(
                StateStatus.LIMIT_REACHED
            )

        self._membership_history.append(
            MembershipDeclaration(
                granted_role=granted.identity,
                member_role=member.identity,
                is_grant=is_grant,
                evidence=evidence,
            )
        )

        return AuthorizationResult(StateStatus.APPLIED)

    @property
    def active_role_count(self):
        return len(self._roles)

    @property
    def membership_count(self):
        return len(self._membership_history)

    def active_roles(self):
        return tuple(
            self._roles[name]
            for name in sorted(self._roles)
        )

    def role_history(self):
        return tuple(self._role_history)

    def membership_history(self):
        return tuple(self._membership_history)

    def accounting(self):
        return {
            "scope": "historical_migrations",
            "active_roles": self.active_role_count,
            "role_transitions": len(self._role_history),
            "membership_declarations": self.membership_count,
            "resources": self.budget.snapshot(),
            "membership_effective_verified": False,
            "effective_permissions_verified": False,
            "live_database_verified": False,
            "sql_executed": False,
            "database_modified": False,
        }
