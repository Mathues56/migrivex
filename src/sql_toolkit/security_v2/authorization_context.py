"""Bounded queries over historical authorization declarations."""

from dataclasses import dataclass
from enum import StrEnum

from .default_adapter import DefaultPrivilegeAstAdapter
from .model import ObjectIdentity


class QueryStatus(StrEnum):
    RESOLVED = "resolved"
    UNKNOWN = "unknown"
    PARTIAL = "partial"


@dataclass(frozen=True, slots=True)
class QueryLimits:
    max_examined: int = 10000
    max_results: int = 1000

    def __post_init__(self):
        for value in (
            self.max_examined,
            self.max_results,
        ):
            if type(value) is not int or value < 0:
                raise ValueError("Invalid query limit")


@dataclass(frozen=True, slots=True)
class DeclarationQuery:
    status: QueryStatus
    identity: ObjectIdentity | None
    declarations: tuple
    examined: int
    complete: bool
    reasons: tuple[str, ...]


class AuthorizationContext:
    """Query historical declarations, not effective permissions."""

    def __init__(self, adapter):
        if not isinstance(
            adapter, DefaultPrivilegeAstAdapter
        ):
            raise TypeError(
                "DefaultPrivilegeAstAdapter required"
            )

        self.adapter = adapter

    @staticmethod
    def _validate_limits(limits):
        if limits is None:
            return QueryLimits()

        if not isinstance(limits, QueryLimits):
            raise TypeError("QueryLimits required")

        return limits

    def _stream_reasons(self):
        reasons = set(
            self.adapter.budget.truncation_reasons
        )

        if self.adapter._stream_blocked:
            reasons.add("historical_stream_incomplete")

        return reasons

    def _collect(
        self,
        source,
        predicate,
        identity,
        limits,
    ):
        limits = self._validate_limits(limits)
        reasons = self._stream_reasons()

        declarations = []
        examined = 0

        iterator = iter(source)

        while examined < limits.max_examined:
            try:
                declaration = next(iterator)
            except StopIteration:
                break

            examined += 1

            if not predicate(declaration):
                continue

            if len(declarations) >= limits.max_results:
                reasons.add("result_limit")
                break

            declarations.append(declaration)

        else:
            # Conservative when the examination budget
            # is exhausted: do not inspect an extra item.
            reasons.add("examination_limit")

        return DeclarationQuery(
            status=(
                QueryStatus.PARTIAL
                if reasons
                else QueryStatus.RESOLVED
            ),
            identity=identity,
            declarations=tuple(declarations),
            examined=examined,
            complete=not reasons,
            reasons=tuple(sorted(reasons)),
        )

    def _unknown(self):
        reasons = self._stream_reasons()
        reasons.add("identity_unknown")

        return DeclarationQuery(
            status=QueryStatus.UNKNOWN,
            identity=None,
            declarations=(),
            examined=0,
            complete=False,
            reasons=tuple(sorted(reasons)),
        )

    def role(self, name):
        return self.adapter.authorization.lookup_role(
            name
        )

    def relation(self, schema, name):
        return self.adapter.registry.lookup(
            schema,
            name,
        )

    def relation_privileges(
        self,
        schema,
        name,
        limits=None,
    ):
        limits = self._validate_limits(limits)

        relation = self.relation(schema, name)

        if relation is None:
            return self._unknown()

        identity = relation.identity
        registry = self.adapter.privileges

        # Use the existing target index without
        # materializing an unbounded result tuple.
        indices = registry._by_target.get(
            identity, ()
        )

        source = (
            registry._history[index]
            for index in indices
        )

        return self._collect(
            source,
            lambda item: item.target == identity,
            identity,
            limits,
        )

    def role_privileges(self, name, limits=None):
        limits = self._validate_limits(limits)

        role = self.role(name)

        if role is None:
            return self._unknown()

        identity = role.identity

        return self._collect(
            self.adapter.privileges._history,
            lambda item: (
                item.principal_identity == identity
            ),
            identity,
            limits,
        )

    def role_memberships(self, name, limits=None):
        limits = self._validate_limits(limits)

        role = self.role(name)

        if role is None:
            return self._unknown()

        identity = role.identity

        return self._collect(
            self.adapter.authorization._membership_history,
            lambda item: (
                item.granted_role == identity
                or item.member_role == identity
            ),
            identity,
            limits,
        )

    def default_declarations(
        self,
        schema=None,
        limits=None,
    ):
        if schema is not None and (
            not isinstance(schema, str) or not schema
        ):
            raise ValueError("Invalid schema")

        return self._collect(
            self.adapter.defaults._history,
            lambda item: (
                schema is None
                or item.schema == schema
            ),
            None,
            limits,
        )

    def summary(self):
        result = self.adapter.accounting()

        reasons = self._stream_reasons()

        result.update({
            "authorization_model": "declarations_only",
            "historical_stream_complete": not reasons,
            "completeness_reasons": sorted(reasons),
            "effective_permissions_verified": False,
            "membership_effective_verified": False,
            "tenant_isolation_verified": False,
            "defaults_applied_to_objects": False,
            "live_database_verified": False,
            "sql_executed": False,
            "database_modified": False,
        })

        return result
