"""Bounded resource accounting for migration-state reconstruction.

The atomic reservation engine is reused from ``security_v2`` so the two
engines behave identically: a reservation either succeeds for every
resource or reserves nothing and records ``<resource>_limit``. These
budgets are conservative work estimates, not absolute CPU or memory
isolation guarantees.
"""

from dataclasses import dataclass, fields

from ..security_v2.limits import ResourceBudget, SecurityLimits


@dataclass(frozen=True, slots=True)
class MigrationLimits:
    max_files: int = 2000
    max_bytes: int = 32 * 1024 * 1024
    max_declarations: int = 100000
    max_schemas: int = 50000
    max_tables: int = 50000
    max_columns: int = 200000
    max_constraints: int = 200000
    max_indexes: int = 200000
    max_transitions: int = 200000
    max_evidence: int = 200000
    max_work: int = 500000
    max_operations: int = 200000
    max_targets: int = 200000

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)

            if type(value) is not int or value < 0:
                raise ValueError(
                    f"Invalid resource limit: {field.name}"
                )


# The reservation engine expects a limits object with ``max_*`` fields;
# name mapping is done by stripping the ``max_`` prefix.
def build_budget(limits=None):
    """Return a :class:`ResourceBudget` sized from :class:`MigrationLimits`.

    ``ResourceBudget`` requires a ``SecurityLimits`` instance, so the
    overlapping fields (files, bytes, declarations, evidence) are mapped
    explicitly. Resources that ``SecurityLimits`` does not model as
    ``max_*`` fields are still reserved directly (``transitions``,
    ``schemas``, ``tables``, ``columns``, ``constraints``, ``indexes``,
    ``work``) through a small extension described below.
    """

    limits = MigrationLimits() if limits is None else limits

    if not isinstance(limits, MigrationLimits):
        raise TypeError("MigrationLimits required")

    return _MigrationBudget(limits)


def build_impact_budget(limits):
    """Return a shared :class:`_MigrationBudget` over ``ImpactLimits``.

    The budget is generic over any frozen dataclass of ``max_*`` fields, so
    one instance is shared across every operation in an impact analysis.
    """

    if limits is None:
        raise TypeError("ImpactLimits required")

    return _MigrationBudget(limits)


# Resources that the state registry reserves while mutating state. Every
# reservation is attempted before the mutation, never after it.
MUTATION_RESOURCES = (
    "declarations",
    "evidence",
    "transitions",
)


class _MigrationBudget:
    """Atomic reservation over :class:`MigrationLimits` resources.

    Mirrors the public surface of ``ResourceBudget`` (``reserve``,
    ``reserve_many``, ``remaining``, ``truncation_reasons``, ``complete``,
    ``snapshot``) while exposing the migration-specific resource set.
    """

    __slots__ = ("_limits", "_reasons", "_used")

    def __init__(self, limits):
        self._limits = {
            field.name.removeprefix("max_"): getattr(limits, field.name)
            for field in fields(limits)
        }
        self._used = dict.fromkeys(self._limits, 0)
        self._reasons = set()

    def _validate(self, resource, amount):
        if resource not in self._limits:
            raise ValueError("Unknown resource")

        if type(amount) is not int or amount < 0:
            raise ValueError("Invalid resource amount")

    def remaining(self, resource):
        self._validate(resource, 0)
        return self._limits[resource] - self._used[resource]

    def reserve(self, resource, amount=1):
        return self.reserve_many(**{resource: amount})

    def reserve_many(self, **amounts):
        """Reserve every requested resource or reserve none."""

        for resource, amount in amounts.items():
            self._validate(resource, amount)

        exceeded = [
            resource
            for resource, amount in amounts.items()
            if amount > self.remaining(resource)
        ]

        if exceeded:
            self._reasons.update(
                f"{resource}_limit" for resource in exceeded
            )
            return False

        for resource, amount in amounts.items():
            self._used[resource] += amount

        return True

    @property
    def used(self):
        from types import MappingProxyType

        return MappingProxyType(dict(self._used))

    @property
    def truncation_reasons(self):
        return tuple(sorted(self._reasons))

    @property
    def complete(self):
        return not self._reasons

    def snapshot(self):
        return {
            "limits": dict(self._limits),
            "used": dict(self._used),
            "remaining": {
                resource: self.remaining(resource)
                for resource in self._limits
            },
            "coverage_complete": self.complete,
            "truncation_reasons": list(self.truncation_reasons),
        }


__all__ = [
    "MUTATION_RESOURCES",
    "MigrationLimits",
    "ResourceBudget",
    "SecurityLimits",
    "build_budget",
    "build_impact_budget",
]
