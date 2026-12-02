"""Historical security state for static analysis."""

from dataclasses import dataclass, replace
from enum import StrEnum

from .limits import ResourceBudget
from .model import Evidence, ObjectIdentity


class StateStatus(StrEnum):
    APPLIED = "applied"
    UNKNOWN = "unknown"
    AMBIGUOUS = "ambiguous"
    CONFLICT = "conflict"
    LIMIT_REACHED = "limit_reached"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class RelationKey:
    schema: str
    name: str

    def __post_init__(self):
        if not isinstance(self.schema, str) or not self.schema:
            raise ValueError("Explicit schema required")

        if not isinstance(self.name, str) or not self.name:
            raise ValueError("Relation name required")


@dataclass(frozen=True, slots=True)
class RelationState:
    identity: ObjectIdentity
    active: bool
    rls_enabled: bool | None
    rls_forced: bool | None
    evidence: Evidence


@dataclass(frozen=True, slots=True)
class StateTransition:
    action: str
    identity: ObjectIdentity
    before: RelationState | None
    after: RelationState
    evidence: Evidence


@dataclass(frozen=True, slots=True)
class StateResult:
    status: StateStatus
    identity: ObjectIdentity | None = None


class SecurityStateRegistry:
    """Track supported declarations without executing SQL."""

    def __init__(self, budget=None):
        self.budget = (
            ResourceBudget() if budget is None else budget
        )

        if not isinstance(self.budget, ResourceBudget):
            raise TypeError("ResourceBudget required")

        self._active = {}
        self._generations = {}
        self._history = []

    @staticmethod
    def _validate_evidence(evidence):
        if not isinstance(evidence, Evidence):
            raise TypeError("Evidence required")

    def create_table(
        self,
        schema,
        name,
        evidence,
        *,
        initial_rls=None,
        initial_force=None,
    ):
        self._validate_evidence(evidence)
        key = RelationKey(schema, name)

        if initial_rls is not None and type(initial_rls) is not bool:
            raise ValueError("Invalid initial RLS state")

        if initial_force is not None and type(initial_force) is not bool:
            raise ValueError("Invalid initial FORCE RLS state")

        existing = self._active.get(key)

        if existing is not None:
            return StateResult(
                StateStatus.CONFLICT,
                existing.identity,
            )

        generation = self._generations.get(key, 0) + 1

        if not self.budget.reserve_many(
            objects=1,
            declarations=1,
            evidence=1,
        ):
            return StateResult(StateStatus.LIMIT_REACHED)

        identity = ObjectIdentity(
            kind="table",
            schema=schema,
            name=name,
            generation=generation,
        )

        state = RelationState(
            identity=identity,
            active=True,
            rls_enabled=initial_rls,
            rls_forced=initial_force,
            evidence=evidence,
        )

        self._generations[key] = generation
        self._active[key] = state

        self._history.append(
            StateTransition(
                action="create_table",
                identity=identity,
                before=None,
                after=state,
                evidence=evidence,
            )
        )

        return StateResult(StateStatus.APPLIED, identity)

    def lookup(self, schema, name):
        return self._active.get(RelationKey(schema, name))

    def set_rls(self, schema, name, enabled, evidence):
        if type(enabled) is not bool:
            raise ValueError("Boolean RLS state required")

        return self._update(
            schema,
            name,
            evidence,
            action="set_rls",
            rls_enabled=enabled,
        )

    def set_force_rls(self, schema, name, forced, evidence):
        if type(forced) is not bool:
            raise ValueError("Boolean FORCE RLS state required")

        return self._update(
            schema,
            name,
            evidence,
            action="set_force_rls",
            rls_forced=forced,
        )

    def drop_table(self, schema, name, evidence):
        return self._update(
            schema,
            name,
            evidence,
            action="drop_table",
            active=False,
        )

    def _update(self, schema, name, evidence, *, action, **changes):
        self._validate_evidence(evidence)
        key = RelationKey(schema, name)

        before = self._active.get(key)

        if before is None:
            return StateResult(StateStatus.UNKNOWN)

        if not self.budget.reserve_many(
            declarations=1,
            evidence=1,
        ):
            return StateResult(
                StateStatus.LIMIT_REACHED,
                before.identity,
            )

        after = replace(
            before,
            evidence=evidence,
            **changes,
        )

        transition = StateTransition(
            action=action,
            identity=before.identity,
            before=before,
            after=after,
            evidence=evidence,
        )

        if after.active:
            self._active[key] = after
        else:
            del self._active[key]

        self._history.append(transition)

        return StateResult(
            StateStatus.APPLIED,
            before.identity,
        )

    @property
    def active_count(self):
        return len(self._active)

    @property
    def history_count(self):
        return len(self._history)

    def active_relations(self):
        return tuple(
            self._active[key]
            for key in sorted(
                self._active,
                key=lambda item: (item.schema, item.name),
            )
        )

    def history(self):
        return tuple(self._history)

    def accounting(self):
        return {
            "scope": "historical_migrations",
            "active_relations": self.active_count,
            "historical_transitions": self.history_count,
            "resources": self.budget.snapshot(),
            "effective_permissions_verified": False,
            "live_database_verified": False,
            "sql_executed": False,
            "database_modified": False,
        }
