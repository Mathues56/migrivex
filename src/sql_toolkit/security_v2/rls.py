"""Historical RLS policy declarations."""

from dataclasses import dataclass, replace
from enum import StrEnum

from .authorization import Principal
from .limits import ResourceBudget
from .model import Evidence, ObjectIdentity
from .state import StateStatus


class PolicyCommand(StrEnum):
    ALL = "all"
    SELECT = "select"
    INSERT = "insert"
    UPDATE = "update"
    DELETE = "delete"


class PolicyMode(StrEnum):
    PERMISSIVE = "permissive"
    RESTRICTIVE = "restrictive"


class ExpressionKind(StrEnum):
    ABSENT = "absent"
    CONSTANT_TRUE = "constant_true"
    CONSTANT_FALSE = "constant_false"
    CONSTANT_NULL = "constant_null"
    UNCLASSIFIED = "unclassified"


@dataclass(frozen=True, slots=True)
class PolicyIdentity:
    relation: ObjectIdentity
    name: str
    generation: int

    def __post_init__(self):
        if not isinstance(self.relation, ObjectIdentity):
            raise TypeError("ObjectIdentity required")

        if self.relation.kind != "table":
            raise ValueError("Table identity required")

        if self.relation.generation is None:
            raise ValueError("Table generation required")

        if not isinstance(self.name, str) or not self.name:
            raise ValueError("Policy name required")

        if (
            type(self.generation) is not int
            or self.generation < 1
        ):
            raise ValueError("Invalid policy generation")


@dataclass(frozen=True, slots=True)
class PolicyState:
    identity: PolicyIdentity
    command: PolicyCommand
    mode: PolicyMode
    principals: tuple[Principal, ...]
    using: ExpressionKind
    with_check: ExpressionKind
    evidence: Evidence

    def __post_init__(self):
        if not isinstance(self.identity, PolicyIdentity):
            raise TypeError("PolicyIdentity required")

        if not isinstance(self.command, PolicyCommand):
            raise ValueError("Invalid policy command")

        if not isinstance(self.mode, PolicyMode):
            raise ValueError("Invalid policy mode")

        if not isinstance(self.principals, tuple):
            raise ValueError("Principals must be immutable")

        if not self.principals or not all(
            isinstance(item, Principal)
            for item in self.principals
        ):
            raise ValueError("Policy principals required")

        if len(set(self.principals)) != len(self.principals):
            raise ValueError("Duplicate principal")

        if not isinstance(self.using, ExpressionKind):
            raise ValueError("Invalid USING expression")

        if not isinstance(self.with_check, ExpressionKind):
            raise ValueError("Invalid WITH CHECK expression")

        if not isinstance(self.evidence, Evidence):
            raise TypeError("Evidence required")


@dataclass(frozen=True, slots=True)
class PolicyTransition:
    action: str
    before: PolicyState | None
    after: PolicyState | None
    evidence: Evidence


@dataclass(frozen=True, slots=True)
class PolicyResult:
    status: StateStatus
    identity: PolicyIdentity | None = None


class PolicyRegistry:
    """Bounded registry for declared RLS policy state."""

    def __init__(self, budget=None):
        self.budget = (
            ResourceBudget() if budget is None else budget
        )

        if not isinstance(self.budget, ResourceBudget):
            raise TypeError("ResourceBudget required")

        self._active = {}
        self._by_relation = {}
        self._generations = {}
        self._history = []

    @staticmethod
    def _key(relation, name):
        if not isinstance(relation, ObjectIdentity):
            raise TypeError("ObjectIdentity required")

        if relation.kind != "table":
            raise ValueError("Table identity required")

        if relation.generation is None:
            raise ValueError("Table generation required")

        if not isinstance(name, str) or not name:
            raise ValueError("Policy name required")

        return relation, name

    def lookup(self, relation, name):
        return self._active.get(
            self._key(relation, name)
        )

    def create(
        self,
        relation,
        name,
        command,
        mode,
        principals,
        using,
        with_check,
        evidence,
    ):
        key = self._key(relation, name)

        existing = self._active.get(key)

        if existing is not None:
            return PolicyResult(
                StateStatus.CONFLICT,
                existing.identity,
            )

        generation = self._generations.get(key, 0) + 1

        identity = PolicyIdentity(
            relation,
            name,
            generation,
        )

        state = PolicyState(
            identity=identity,
            command=command,
            mode=mode,
            principals=principals,
            using=using,
            with_check=with_check,
            evidence=evidence,
        )

        if not self.budget.reserve_many(
            policies=1,
            declarations=1,
            evidence=1,
            expression_nodes=sum(
                expression != ExpressionKind.ABSENT
                for expression in (using, with_check)
            ),
        ):
            return PolicyResult(
                StateStatus.LIMIT_REACHED
            )

        self._active[key] = state

        self._by_relation.setdefault(
            relation, set()
        ).add(key)

        self._generations[key] = generation

        self._history.append(
            PolicyTransition(
                action="create_policy",
                before=None,
                after=state,
                evidence=evidence,
            )
        )

        return PolicyResult(
            StateStatus.APPLIED,
            identity,
        )

    def alter(self, relation, name, evidence, **changes):
        key = self._key(relation, name)

        allowed = {
            "principals",
            "using",
            "with_check",
        }

        if not changes or not set(changes).issubset(allowed):
            return PolicyResult(
                StateStatus.UNSUPPORTED
            )

        before = self._active.get(key)

        if before is None:
            return PolicyResult(StateStatus.UNKNOWN)

        after = replace(
            before,
            evidence=evidence,
            **changes,
        )

        expression_count = sum(
            key in changes
            and changes[key] != ExpressionKind.ABSENT
            for key in ("using", "with_check")
        )

        if not self.budget.reserve_many(
            declarations=1,
            evidence=1,
            expression_nodes=expression_count,
        ):
            return PolicyResult(
                StateStatus.LIMIT_REACHED,
                before.identity,
            )

        self._active[key] = after

        self._history.append(
            PolicyTransition(
                action="alter_policy",
                before=before,
                after=after,
                evidence=evidence,
            )
        )

        return PolicyResult(
            StateStatus.APPLIED,
            before.identity,
        )

    def drop(self, relation, name, evidence):
        if not isinstance(evidence, Evidence):
            raise TypeError("Evidence required")

        key = self._key(relation, name)

        before = self._active.get(key)

        if before is None:
            return PolicyResult(StateStatus.UNKNOWN)

        if not self.budget.reserve_many(
            declarations=1,
            evidence=1,
        ):
            return PolicyResult(
                StateStatus.LIMIT_REACHED,
                before.identity,
            )

        del self._active[key]

        keys = self._by_relation[relation]
        keys.remove(key)

        if not keys:
            del self._by_relation[relation]

        self._history.append(
            PolicyTransition(
                action="drop_policy",
                before=before,
                after=None,
                evidence=evidence,
            )
        )

        return PolicyResult(
            StateStatus.APPLIED,
            before.identity,
        )

    def retire_relation(self, relation):
        """Remove active policies belonging to a dropped table.

        Historical declarations remain available. Implicit
        removals are represented by the table drop, not by
        fabricated explicit DROP POLICY declarations.
        """

        keys = self._by_relation.pop(relation, ())

        retired = 0

        for key in keys:
            del self._active[key]
            retired += 1

        return retired

    @property
    def active_count(self):
        return len(self._active)

    @property
    def history_count(self):
        return len(self._history)

    def history(self):
        return tuple(self._history)

    def accounting(self):
        return {
            "scope": "historical_migrations",
            "registered_active_policies": self.active_count,
            "policy_transitions": self.history_count,
            "resources": self.budget.snapshot(),
            "policy_effectiveness_verified": False,
            "tenant_isolation_verified": False,
            "live_database_verified": False,
            "sql_executed": False,
            "database_modified": False,
        }
