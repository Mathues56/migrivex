"""Bounded resource accounting for static security analysis."""

from dataclasses import dataclass, fields
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class SecurityLimits:
    max_files: int = 2000
    max_bytes: int = 32 * 1024 * 1024
    max_declarations: int = 100000
    max_objects: int = 50000
    max_policies: int = 50000
    max_privileges: int = 100000
    max_memberships: int = 50000
    max_expression_nodes: int = 250000
    max_evidence: int = 200000
    max_findings: int = 10000
    max_response_bytes: int = 200000

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)

            if type(value) is not int or value < 0:
                raise ValueError(
                    f"Invalid resource limit: {field.name}"
                )


class ResourceBudget:
    """Atomic resource reservations for a single analysis."""

    __slots__ = (
        "_limits",
        "_reasons",
        "_used",
    )

    def __init__(self, limits=None):
        limits = SecurityLimits() if limits is None else limits

        if not isinstance(limits, SecurityLimits):
            raise TypeError("SecurityLimits required")

        self._limits = {
            field.name.removeprefix("max_"): getattr(
                limits, field.name
            )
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

        return (
            self._limits[resource]
            - self._used[resource]
        )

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
                f"{resource}_limit"
                for resource in exceeded
            )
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
            "truncation_reasons": list(
                self.truncation_reasons
            ),
        }
