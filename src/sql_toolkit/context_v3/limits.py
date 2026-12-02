"""Bounded resource accounting for Context Optimizer V3, Core 01.

The atomic reservation semantics mirror the existing engines: a reservation
either succeeds for every requested resource or reserves nothing and records
``<resource>_limit``. The budget is implemented locally rather than imported
from ``preflight_v2.limits`` because that package imports every Preflight
engine (about 900 ms at first import), and Task Intelligence is meant to be
light enough to run on every request.
"""

from dataclasses import dataclass, fields
from types import MappingProxyType


class TaskV3Error(ValueError):
    """A Context Optimizer V3 contract was violated."""


@dataclass(frozen=True, slots=True)
class TaskLimits:
    """Admission limits for one task classification."""

    max_bytes: int = 16384
    max_characters: int = 8192
    max_terms: int = 2048
    max_rules: int = 4096
    max_intents: int = 8
    max_targets: int = 64
    max_ambiguities: int = 16
    max_evidence: int = 64
    max_requirements: int = 64
    max_work: int = 20000

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid limit: {field.name}")


class TaskBudget:
    """Atomic resource reservations for one classification."""

    __slots__ = ("_limits", "_reasons", "_used")

    def __init__(self, limits=None):
        limits = TaskLimits() if limits is None else limits

        if not isinstance(limits, TaskLimits):
            raise TypeError("TaskLimits required")

        self._limits = {
            field.name.removeprefix("max_"): getattr(limits, field.name)
            for field in fields(limits)
        }
        self._used = dict.fromkeys(self._limits, 0)
        self._reasons = set()

    def _validate(self, resource, amount):
        if resource not in self._limits:
            raise TaskV3Error("Unknown resource")

        if type(amount) is not int or amount < 0:
            raise TaskV3Error("Invalid resource amount")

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
            self._reasons.update(f"{resource}_limit" for resource in exceeded)
            return False

        for resource, amount in amounts.items():
            self._used[resource] += amount

        return True

    @property
    def used(self):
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


def build_budget(limits=None):
    return TaskBudget(limits)


__all__ = [
    "TaskBudget",
    "TaskLimits",
    "TaskV3Error",
    "build_budget",
]
