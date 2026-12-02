"""Historical object security declarations."""

from dataclasses import dataclass, replace
from enum import StrEnum

from .limits import ResourceBudget
from .model import Evidence, ObjectIdentity
from .state import StateStatus


class SearchPathMode(StrEnum):
    ABSENT = "absent"
    EXPLICIT = "explicit"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ObjectKey:
    kind: str
    schema: str
    name: str
    signature: tuple[str, ...] | None = None

    def __post_init__(self):
        if self.kind not in {
            "function", "view", "materialized_view"
        }:
            raise ValueError("Unsupported object kind")

        for value in (self.schema, self.name):
            if not isinstance(value, str) or not value:
                raise ValueError("Explicit identity required")

        if self.kind == "function":
            if not isinstance(self.signature, tuple):
                raise ValueError("Function signature required")

            if not all(
                isinstance(item, str) and item
                for item in self.signature
            ):
                raise ValueError("Invalid signature")

        elif self.signature is not None:
            raise ValueError("Unexpected signature")


@dataclass(frozen=True, slots=True)
class ObjectSecurityState:
    identity: ObjectIdentity
    evidence: Evidence
    security_definer: bool | None = None
    security_invoker: bool | None = None
    security_barrier: bool | None = None
    search_path_mode: SearchPathMode = SearchPathMode.ABSENT
    search_path: tuple[str, ...] = ()
    owner: str | None = None
    creation_evidence: Evidence | None = None
    definer_evidence: Evidence | None = None
    invoker_evidence: Evidence | None = None
    search_path_evidence: Evidence | None = None

    def __post_init__(self):
        if not isinstance(self.identity, ObjectIdentity):
            raise TypeError("ObjectIdentity required")

        if not isinstance(self.evidence, Evidence):
            raise TypeError("Evidence required")

        for value in (
            self.security_definer,
            self.security_invoker,
            self.security_barrier,
        ):
            if value is not None and type(value) is not bool:
                raise ValueError("Invalid security flag")

        if not isinstance(
            self.search_path_mode, SearchPathMode
        ):
            raise ValueError("Invalid path mode")

        if not isinstance(self.search_path, tuple):
            raise ValueError("Immutable path required")

        if not all(
            isinstance(item, str)
            for item in self.search_path
        ):
            raise ValueError("Invalid search path")

        if (
            self.search_path_mode != SearchPathMode.EXPLICIT
            and self.search_path
        ):
            raise ValueError("Unexpected search path")

        if self.owner is not None and (
            not isinstance(self.owner, str) or not self.owner
        ):
            raise ValueError("Invalid owner")


@dataclass(frozen=True, slots=True)
class ObjectTransition:
    action: str
    before: ObjectSecurityState | None
    after: ObjectSecurityState | None
    evidence: Evidence


class ObjectSecurityRegistry:
    """Bounded object declarations, not live catalog state."""

    def __init__(self, budget=None):
        self.budget = (
            ResourceBudget() if budget is None else budget
        )

        if not isinstance(self.budget, ResourceBudget):
            raise TypeError("ResourceBudget required")

        self._active = {}
        self._generations = {}
        self._history = []

    def lookup(self, key):
        if not isinstance(key, ObjectKey):
            raise TypeError("ObjectKey required")

        return self._active.get(key)

    def relation_exists(self, schema, name):
        return any(
            ObjectKey(kind, schema, name) in self._active
            for kind in ("view", "materialized_view")
        )

    def create(self, key, evidence, **attributes):
        before = self.lookup(key)

        if before is not None:
            return StateStatus.CONFLICT

        generation = self._generations.get(key, 0) + 1

        identity = ObjectIdentity(
            kind=key.kind,
            schema=key.schema,
            name=key.name,
            signature=key.signature,
            generation=generation,
        )

        state = ObjectSecurityState(
            identity=identity,
            evidence=evidence,
            creation_evidence=evidence,
            definer_evidence=evidence,
            invoker_evidence=evidence,
            search_path_evidence=evidence,
            **attributes,
        )

        if not self.budget.reserve_many(
            objects=1,
            declarations=1,
            evidence=1,
        ):
            return StateStatus.LIMIT_REACHED

        self._active[key] = state
        self._generations[key] = generation

        self._history.append(
            ObjectTransition(
                "create_object", None, state, evidence
            )
        )

        return StateStatus.APPLIED

    def alter(self, key, evidence, **changes):
        if not isinstance(evidence, Evidence):
            raise TypeError("Evidence required")

        before = self.lookup(key)

        if before is None:
            return StateStatus.UNKNOWN

        allowed = {
            "security_definer",
            "security_invoker",
            "security_barrier",
            "search_path_mode",
            "search_path",
            "owner",
        }

        if not changes or not set(changes).issubset(allowed):
            return StateStatus.UNSUPPORTED

        provenance = {}

        if "security_definer" in changes:
            provenance["definer_evidence"] = evidence

        if "security_invoker" in changes:
            provenance["invoker_evidence"] = evidence

        if (
            "search_path_mode" in changes
            or "search_path" in changes
        ):
            provenance["search_path_evidence"] = evidence

        after = replace(
            before,
            evidence=evidence,
            **changes,
            **provenance,
        )

        if not self.budget.reserve_many(
            declarations=1,
            evidence=1,
        ):
            return StateStatus.LIMIT_REACHED

        self._active[key] = after

        self._history.append(
            ObjectTransition(
                "alter_object", before, after, evidence
            )
        )

        return StateStatus.APPLIED

    def drop(self, key, evidence):
        if not isinstance(evidence, Evidence):
            raise TypeError("Evidence required")

        before = self.lookup(key)

        if before is None:
            return StateStatus.UNKNOWN

        if not self.budget.reserve_many(
            declarations=1,
            evidence=1,
        ):
            return StateStatus.LIMIT_REACHED

        del self._active[key]

        self._history.append(
            ObjectTransition(
                "drop_object", before, None, evidence
            )
        )

        return StateStatus.APPLIED

    @property
    def active_count(self):
        return len(self._active)

    @property
    def history_count(self):
        return len(self._history)

    def iter_active(self):
        return iter(self._active.values())

    def history(self):
        return tuple(self._history)
