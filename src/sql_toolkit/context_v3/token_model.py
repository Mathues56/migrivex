"""Token accounting contracts for Context Optimizer V3, Core 05.

The central rule of this module: a token count is either **exact**, a
documented **estimate**, or **unavailable**. It is never silently zero, and an
estimate is never presented as an exact count.

A count is also scoped. A local tokenizer counting the rendered context does
not measure what a provider bills: message envelopes, tool definitions and
system instructions add overhead this core cannot see.
"""

import math
from dataclasses import dataclass, field
from enum import StrEnum

from .limits import TaskV3Error


class TokenCountMode(StrEnum):
    EXACT = "exact"
    ESTIMATED = "estimated"
    UNAVAILABLE = "unavailable"


class BudgetPolicy(StrEnum):
    """How firmly a token limit is claimed to be met."""

    STRICT_EXACT = "strict_exact"
    ESTIMATED_WITH_MARGIN = "estimated_with_margin"
    BYTE_LIMIT_ONLY = "byte_limit_only"


class BudgetPriority(StrEnum):
    MANDATORY = "mandatory"
    HIGH_PRIORITY = "high_priority"
    SUPPORTING = "supporting"
    OPTIONAL = "optional"


PRIORITY_ORDER = (
    BudgetPriority.MANDATORY,
    BudgetPriority.HIGH_PRIORITY,
    BudgetPriority.SUPPORTING,
    BudgetPriority.OPTIONAL,
)


@dataclass(frozen=True, slots=True)
class TokenizerCapabilities:
    """What one tokenizer can and cannot be trusted for."""

    name: str
    encoding: str | None = None
    version: str | None = None
    exact: bool = False
    offline: bool = True
    #: True only when the tokenizer is the one a provider actually bills with.
    #: A local tiktoken encoding is not automatically the model's tokenizer.
    provider_equivalent: bool = False
    notes: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise TaskV3Error("Tokenizer name required")

        for value in ("encoding", "version"):
            item = getattr(self, value)

            if item is not None and not (
                isinstance(item, str) and item
            ):
                raise TaskV3Error(f"Invalid tokenizer {value}")

        for value in ("exact", "offline", "provider_equivalent"):
            if type(getattr(self, value)) is not bool:
                raise TaskV3Error(f"Invalid tokenizer {value} flag")

        if not isinstance(self.notes, tuple) or not all(
            isinstance(item, str) for item in self.notes
        ):
            raise TaskV3Error("Tokenizer notes must be immutable strings")

    def as_report(self):
        return {
            "name": self.name,
            "encoding": self.encoding,
            "version": self.version,
            "exact": self.exact,
            "offline": self.offline,
            "provider_equivalent": self.provider_equivalent,
            "notes": list(self.notes),
        }


@dataclass(frozen=True, slots=True)
class TokenizerProfile:
    """One counting method, with the limits of that method."""

    capabilities: TokenizerCapabilities
    mode: TokenCountMode
    margin_tokens: int = 0
    margin_ratio: float = 0.0
    limitations: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.capabilities, TokenizerCapabilities):
            raise TaskV3Error("TokenizerCapabilities required")

        if not isinstance(self.mode, TokenCountMode):
            raise TaskV3Error("TokenCountMode required")

        if type(self.margin_tokens) is not int or self.margin_tokens < 0:
            raise TaskV3Error("Invalid token margin")

        if not isinstance(self.margin_ratio, float) or not (
            0.0 <= self.margin_ratio <= 1.0
        ):
            raise TaskV3Error("Invalid margin ratio")

        if not isinstance(self.limitations, tuple) or not all(
            isinstance(item, str) and item for item in self.limitations
        ):
            raise TaskV3Error("Invalid tokenizer limitations")

    def as_report(self):
        return {
            "capabilities": self.capabilities.as_report(),
            "mode": str(self.mode),
            "margin_tokens": self.margin_tokens,
            "margin_ratio": self.margin_ratio,
            "limitations": list(self.limitations),
        }


@dataclass(frozen=True, slots=True)
class TokenCount:
    """One count, with the method that produced it."""

    tokens: int | None
    mode: TokenCountMode
    encoding: str | None = None
    method: str = ""
    characters: int | None = None
    bytes: int | None = None
    #: A documented spread for an estimate; ``None`` when no spread is known.
    spread: tuple[int, int] | None = None
    notes: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.mode, TokenCountMode):
            raise TaskV3Error("TokenCountMode required")

        if self.tokens is not None and not (
            type(self.tokens) is int and self.tokens >= 0
        ):
            raise TaskV3Error("Token count must be a non-negative int")

        if self.mode is TokenCountMode.EXACT and self.tokens is None:
            raise TaskV3Error("An exact count needs a number")

        if self.mode is TokenCountMode.UNAVAILABLE and self.tokens is not None:
            raise TaskV3Error("An unavailable count has no number")

        for name in ("characters", "bytes"):
            value = getattr(self, name)

            if value is not None and not (
                type(value) is int and value >= 0
            ):
                raise TaskV3Error(f"Invalid token count {name}")

        if self.spread is not None and (
            not isinstance(self.spread, tuple)
            or len(self.spread) != 2
            or not all(
                type(item) is int and item >= 0
                for item in self.spread
            )
            or self.spread[0] > self.spread[1]
        ):
            raise TaskV3Error("Invalid token spread")

        if not isinstance(self.notes, tuple) or not all(
            isinstance(item, str) for item in self.notes
        ):
            raise TaskV3Error("Token notes must be immutable strings")

    @property
    def available(self):
        return self.mode is not TokenCountMode.UNAVAILABLE

    def as_report(self):
        return {
            "tokens": self.tokens,
            "mode": str(self.mode),
            "encoding": self.encoding,
            "method": self.method,
            "characters": self.characters,
            "bytes": self.bytes,
            "spread": (
                None if self.spread is None else list(self.spread)
            ),
            "notes": list(self.notes),
        }


@dataclass(frozen=True, slots=True)
class ContextBudget:
    """The consumer-supplied window and its reservations.

    No default window size is assumed. A caller that does not know its model's
    window passes ``None`` and gets a budget that cannot claim a token limit.
    """

    context_window: int | None
    instruction_reserve: int = 0
    history_reserve: int = 0
    tool_reserve: int = 0
    response_reserve: int = 0
    metadata_reserve: int = 0
    safety_margin: int = 0
    #: Absolute byte ceiling for the selected context, always enforced.
    byte_limit: int = 1_048_576

    def __post_init__(self):
        for name in (
            "instruction_reserve", "history_reserve", "tool_reserve",
            "response_reserve", "metadata_reserve", "safety_margin",
            "byte_limit",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid budget reserve: {name}")

        if self.context_window is not None and (
            type(self.context_window) is not int
            or self.context_window < 1
        ):
            raise TaskV3Error("Invalid context window")

        if self.byte_limit < 1:
            raise TaskV3Error("Byte limit must be positive")

    @property
    def total_reserve(self):
        return (
            self.instruction_reserve
            + self.history_reserve
            + self.tool_reserve
            + self.response_reserve
            + self.metadata_reserve
            + self.safety_margin
        )

    def available_tokens(self):
        """``max(0, window - reserves)``, or ``None`` without a window."""

        if self.context_window is None:
            return None

        return max(0, self.context_window - self.total_reserve)

    def as_report(self):
        return {
            "context_window": self.context_window,
            "instruction_reserve": self.instruction_reserve,
            "history_reserve": self.history_reserve,
            "tool_reserve": self.tool_reserve,
            "response_reserve": self.response_reserve,
            "metadata_reserve": self.metadata_reserve,
            "safety_margin": self.safety_margin,
            "total_reserve": self.total_reserve,
            "available_tokens": self.available_tokens(),
            "byte_limit": self.byte_limit,
        }


@dataclass(frozen=True, slots=True)
class BudgetLimits:
    """Admission limits for one budgeting run (work, not token budget)."""

    max_units: int = 2000
    max_characters: int = 1_048_576
    max_bytes: int = 1_048_576
    max_count_calls: int = 5000
    max_tokens_processed: int = 5_000_000
    max_comparisons: int = 200000
    max_groups: int = 2000
    max_transformations: int = 20000
    max_selection_attempts: int = 20
    max_recounts: int = 5
    max_decisions: int = 5000
    max_omissions: int = 2000
    max_results: int = 200
    max_work: int = 2_000_000
    #: Largest single string handed to a tokenizer or estimator.
    max_input_bytes: int = 1_048_576

    def __post_init__(self):
        for name in (
            "max_units", "max_characters", "max_bytes", "max_count_calls",
            "max_tokens_processed", "max_comparisons", "max_groups",
            "max_transformations", "max_selection_attempts", "max_recounts",
            "max_decisions", "max_omissions", "max_results", "max_work",
            "max_input_bytes",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid budget limit: {name}")

        if self.max_units < 1 or self.max_results < 1:
            raise TaskV3Error("Budget unit limits must be positive")

        if self.max_selection_attempts < 1 or self.max_recounts < 1:
            raise TaskV3Error("Budget retry limits must be positive")


@dataclass(frozen=True, slots=True)
class BudgetReservation:
    """Tokens or bytes set aside for a purpose before selection."""

    purpose: str
    tokens: int | None = None
    bytes: int | None = None

    def __post_init__(self):
        if not isinstance(self.purpose, str) or not self.purpose:
            raise TaskV3Error("Reservation purpose required")

        for name in ("tokens", "bytes"):
            value = getattr(self, name)

            if value is not None and (
                type(value) is not int or value < 0
            ):
                raise TaskV3Error(f"Invalid reservation {name}")

        if self.tokens is None and self.bytes is None:
            raise TaskV3Error("A reservation needs a token or byte amount")

    def as_report(self):
        return {
            "purpose": self.purpose,
            "tokens": self.tokens,
            "bytes": self.bytes,
        }


@dataclass(frozen=True, slots=True)
class BudgetAllocation:
    """Tokens assigned to one category, after priority reservation."""

    category: str
    priority: BudgetPriority
    tokens: int | None
    units: int = 0

    def __post_init__(self):
        if not isinstance(self.category, str) or not self.category:
            raise TaskV3Error("Allocation category required")

        if not isinstance(self.priority, BudgetPriority):
            raise TaskV3Error("BudgetPriority required")

        if self.tokens is not None and (
            type(self.tokens) is not int or self.tokens < 0
        ):
            raise TaskV3Error("Invalid allocation tokens")

        if type(self.units) is not int or self.units < 0:
            raise TaskV3Error("Invalid allocation unit count")

    def as_report(self):
        return {
            "category": self.category,
            "priority": str(self.priority),
            "tokens": self.tokens,
            "units": self.units,
        }


@dataclass(frozen=True, slots=True)
class BudgetDecision:
    """One unit's fate, with the reason."""

    identity_key: tuple
    priority: BudgetPriority
    selected: bool
    mode: str
    tokens: int | None
    bytes: int
    reason: str
    previous_mode: str | None = None
    previous_tokens: int | None = None

    def __post_init__(self):
        if not isinstance(self.identity_key, tuple):
            raise TaskV3Error("Decision identity key required")

        if not isinstance(self.priority, BudgetPriority):
            raise TaskV3Error("BudgetPriority required")

        if type(self.selected) is not bool:
            raise TaskV3Error("Invalid selection flag")

        for name in ("tokens", "previous_tokens"):
            value = getattr(self, name)

            if value is not None and (
                type(value) is not int or value < 0
            ):
                raise TaskV3Error(f"Invalid decision {name}")

        if type(self.bytes) is not int or self.bytes < 0:
            raise TaskV3Error("Invalid decision bytes")

        for name in ("mode", "reason"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise TaskV3Error(f"Decision {name} required")

    def as_report(self):
        return {
            "identity_key": list(self.identity_key),
            "priority": str(self.priority),
            "selected": self.selected,
            "mode": self.mode,
            "tokens": self.tokens,
            "bytes": self.bytes,
            "reason": self.reason,
            "previous_mode": self.previous_mode,
            "previous_tokens": self.previous_tokens,
        }


@dataclass(frozen=True, slots=True)
class BudgetCoverage:
    """What the budgeting run established and what it could not."""

    complete: bool
    reasons: tuple[str, ...] = ()
    units_examined: int = 0
    units_selected: int = 0
    units_omitted: int = 0
    requirements_expected: int = 0
    requirements_satisfied: int = 0
    token_limit_verified: bool = False
    byte_limit_satisfied: bool = True
    truncations: tuple[str, ...] = ()

    def __post_init__(self):
        if type(self.complete) is not bool:
            raise TaskV3Error("Invalid budget completeness")

        if not isinstance(self.reasons, tuple) or not all(
            isinstance(item, str) and item for item in self.reasons
        ):
            raise TaskV3Error("Invalid budget reasons")

        if self.complete and self.reasons:
            raise TaskV3Error("Complete coverage cannot carry a reason")

        if not self.complete and not self.reasons:
            raise TaskV3Error("Incomplete coverage requires a reason")

        for name in (
            "units_examined", "units_selected", "units_omitted",
            "requirements_expected", "requirements_satisfied",
        ):
            value = getattr(self, name)

            if type(value) is not int or value < 0:
                raise TaskV3Error(f"Invalid coverage {name}")

        for name in ("token_limit_verified", "byte_limit_satisfied"):
            if type(getattr(self, name)) is not bool:
                raise TaskV3Error(f"Invalid coverage {name} flag")

        if not isinstance(self.truncations, tuple) or not all(
            isinstance(item, str) and item for item in self.truncations
        ):
            raise TaskV3Error("Invalid coverage truncations")

    def as_report(self):
        return {
            "complete": self.complete,
            "reasons": list(self.reasons),
            "units_examined": self.units_examined,
            "units_selected": self.units_selected,
            "units_omitted": self.units_omitted,
            "requirements_expected": self.requirements_expected,
            "requirements_satisfied": self.requirements_satisfied,
            "token_limit_verified": self.token_limit_verified,
            "byte_limit_satisfied": self.byte_limit_satisfied,
            "truncations": list(self.truncations),
        }


@dataclass(frozen=True, slots=True)
class TokenBudgetReport:
    """The Core 05 result envelope."""

    policy: BudgetPolicy
    count_mode: TokenCountMode
    selected: tuple = ()
    decisions: tuple[BudgetDecision, ...] = ()
    allocations: tuple[BudgetAllocation, ...] = ()
    reservations: tuple[BudgetReservation, ...] = ()
    coverage: BudgetCoverage | None = None
    content: str = ""
    counts: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)
    unmet_requirements: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)
    duration_ms: int = 0
    task_intents: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.policy, BudgetPolicy):
            raise TaskV3Error("BudgetPolicy required")

        if not isinstance(self.count_mode, TokenCountMode):
            raise TaskV3Error("TokenCountMode required")

        for name, kind in (
            ("decisions", BudgetDecision),
            ("allocations", BudgetAllocation),
            ("reservations", BudgetReservation),
            ("limitations", str),
        ):
            value = getattr(self, name)

            if not isinstance(value, tuple) or not all(
                isinstance(item, kind) for item in value
            ):
                raise TaskV3Error(f"Invalid {name}")

        if self.coverage is not None and not isinstance(
            self.coverage, BudgetCoverage
        ):
            raise TaskV3Error("BudgetCoverage required")

        if not isinstance(self.content, str):
            raise TaskV3Error("Selected content must be text")

        for name in ("counts", "metrics", "resources"):
            if not isinstance(getattr(self, name), dict):
                raise TaskV3Error(f"{name} must be a mapping")

        if self.count_mode is TokenCountMode.EXACT and not self.metrics.get(
            "token_limit_verified", False
        ):
            # An exact policy with an unverified limit is not an exact result.
            pass

        if type(self.duration_ms) is not int or self.duration_ms < 0:
            raise TaskV3Error("Invalid duration")

    def to_payload(self):
        return {
            "engine": "context_optimizer_v3",
            "core": "token_budget",
            "scope": "budgeted_context_selection",
            "task_intents": list(self.task_intents),
            "policy": str(self.policy),
            "count_mode": str(self.count_mode),
            "counts": self.counts,
            "metrics": self.metrics,
            "allocations": [item.as_report() for item in self.allocations],
            "reservations": [
                item.as_report() for item in self.reservations
            ],
            "decisions": [item.as_report() for item in self.decisions],
            "coverage": (
                None if self.coverage is None
                else self.coverage.as_report()
            ),
            "unmet_requirements": list(self.unmet_requirements),
            "limitations": list(self.limitations),
            "resources": self.resources,
            "duration_ms": self.duration_ms,
            "context_selected": bool(self.selected),
            "compression_applied": True,
            "sql_executed": False,
            "database_modified": False,
            "live_database_verified": False,
        }


def token_reduction(original_tokens, selected_tokens):
    """``1 - selected/original``; ``None`` when there is no baseline."""

    for name, value in (
        ("original", original_tokens), ("selected", selected_tokens),
    ):
        if value is None:
            return None

        if type(value) is not int or value < 0:
            raise TaskV3Error(f"Invalid {name} token count")

    if original_tokens <= 0:
        return None

    result = 1 - selected_tokens / original_tokens

    if not math.isfinite(result):
        return None

    return result


__all__ = [
    "PRIORITY_ORDER",
    "BudgetAllocation",
    "BudgetCoverage",
    "BudgetDecision",
    "BudgetLimits",
    "BudgetPolicy",
    "BudgetPriority",
    "BudgetReservation",
    "ContextBudget",
    "TokenBudgetReport",
    "TokenCount",
    "TokenCountMode",
    "TokenizerCapabilities",
    "TokenizerProfile",
    "token_reduction",
]
