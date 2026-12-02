"""Token counting for Core 05.

Three sources, three honest labels:

- **EXACT** — a ``TokenCounter`` supplied by the consumer. It is whatever
  tokenizer that consumer trusts; if it declares ``provider_equivalent`` the
  report can claim the provider's own count. A local tiktoken encoding is
  exact for *its* encoding, not automatically for a model.
- **ESTIMATED** — a local, dependency-free estimator. It is a documented
  heuristic with a spread; it is never presented as an exact count.
- **UNAVAILABLE** — the tokenizer failed, the input was too large, or no
  method applies. The count is ``None``, never zero.

A failure never yields ``0``. Zero is only produced when the input really is
empty and the method can say so.
"""

import math
import re

from .token_model import (
    TokenCount,
    TokenCountMode,
    TokenizerCapabilities,
)

#: Characters per token for the history of natural-language text this project
#: has seen. It is a *central* estimate, not a hard ratio.
_NATURAL_RATIO = 3.9

#: SQL and identifiers tokenize more densely than prose: punctuation, dots
#: and snake_case boundaries split more often.
_SQL_RATIO = 3.2

#: Below this length an estimate is too noisy to be meaningful.
_MIN_ESTIMATE_CHARS = 4

_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+|[^\sA-Za-z0-9_]")


class TokenizationError(ValueError):
    """A tokenizer or input failed to produce a valid count."""


class LocalEstimator:
    """Deterministic, dependency-free estimate with a documented spread.

    The method counts word-like runs and single punctuation/whitespace
    characters, then applies a characters-per-token ratio. The spread
    reflects the ratio uncertainty, not a mathematical bound: the true
    tokenizer may fall outside it.
    """

    capabilities = TokenizerCapabilities(
        name="migrivex_local_estimator",
        encoding=None,
        version="1",
        exact=False,
        offline=True,
        provider_equivalent=False,
        notes=(
            "Heuristic word/punctuation segmentation plus a ratio.",
            "Not a tokenizer for any provider; no maximum error is known.",
        ),
    )

    def count(self, text, *, max_input_bytes=1_048_576):
        if not isinstance(text, str):
            raise TokenizationError("Text required")

        if len(text.encode("utf-8")) > max_input_bytes:
            return _unavailable(
                text, "input_too_large", max_input_bytes,
            )

        if not text:
            return TokenCount(
                tokens=0,
                mode=TokenCountMode.ESTIMATED,
                encoding=None,
                method="local_estimator",
                characters=0,
                bytes=0,
                spread=(0, 0),
                notes=("empty input",),
            )

        if len(text) < _MIN_ESTIMATE_CHARS:
            return TokenCount(
                tokens=1,
                mode=TokenCountMode.ESTIMATED,
                encoding=None,
                method="local_estimator",
                characters=len(text),
                bytes=len(text.encode("utf-8")),
                spread=(1, 1),
                notes=("too short to estimate a ratio",),
            )

        segmented = len(_WORD.findall(text)) + text.count(" ")

        looks_sql = _looks_like_sql(text)

        ratio = _SQL_RATIO if looks_sql else _NATURAL_RATIO

        central = max(
            1,
            round(max(len(text) / ratio, segmented * 0.75)),
        )

        lower = max(1, central * 3 // 4)
        upper = max(lower, math.ceil(central * 1.35))

        return TokenCount(
            tokens=central,
            mode=TokenCountMode.ESTIMATED,
            encoding=None,
            method="local_estimator",
            characters=len(text),
            bytes=len(text.encode("utf-8")),
            spread=(lower, upper),
            notes=(
                (
                    f"ratio={'sql' if looks_sql else 'natural'}"
                    f" chars_per_token={ratio}"
                ),
                "estimate, not a provider count",
            ),
        )


def _looks_like_sql(text):
    lowered = text.lower()

    if any(
        token in lowered
        for token in (
            "table", "column", "constraint", "foreign key", "policy",
            "index", "type =", "schema", "rls", "not null", "primary",
        )
    ):
        return True

    return text.count(".") + text.count("_") > len(text) / 40


def _unavailable(text, reason, max_input_bytes):
    return TokenCount(
        tokens=None,
        mode=TokenCountMode.UNAVAILABLE,
        encoding=None,
        method="local_estimator",
        characters=len(text),
        bytes=len(text.encode("utf-8")),
        spread=None,
        notes=(f"{reason} (max_input_bytes={max_input_bytes})",),
    )


class InjectedCounter:
    """Wrap a consumer-supplied counter and trust its metadata."""

    def __init__(self, counter, capabilities, *, max_input_bytes=1_048_576):
        if not callable(getattr(counter, "count", None)) and not callable(
            counter
        ):
            raise TokenizationError(
                "A counter must expose count(text) or be callable",
            )

        if not isinstance(capabilities, TokenizerCapabilities):
            raise TokenizationError("TokenizerCapabilities required")

        self._counter = counter
        self.capabilities = capabilities
        self.max_input_bytes = max_input_bytes

    def count(self, text):
        if not isinstance(text, str):
            raise TokenizationError("Text required")

        if len(text.encode("utf-8")) > self.max_input_bytes:
            return _unavailable(text, "input_too_large", self.max_input_bytes)

        try:
            value = (
                self._counter.count(text)
                if callable(getattr(self._counter, "count", None))
                else self._counter(text)
            )
        except Exception as error:
            return TokenCount(
                tokens=None,
                mode=TokenCountMode.UNAVAILABLE,
                encoding=self.capabilities.encoding,
                method=self.capabilities.name,
                characters=len(text),
                bytes=len(text.encode("utf-8")),
                notes=(f"counter failed: {type(error).__name__}",),
            )

        if not isinstance(value, int) or isinstance(value, bool):
            return TokenCount(
                tokens=None,
                mode=TokenCountMode.UNAVAILABLE,
                encoding=self.capabilities.encoding,
                method=self.capabilities.name,
                characters=len(text),
                bytes=len(text.encode("utf-8")),
                notes=("counter returned a non-integer",),
            )

        if value < 0:
            return TokenCount(
                tokens=None,
                mode=TokenCountMode.UNAVAILABLE,
                encoding=self.capabilities.encoding,
                method=self.capabilities.name,
                characters=len(text),
                bytes=len(text.encode("utf-8")),
                notes=("counter returned a negative value",),
            )

        return TokenCount(
            tokens=value,
            mode=TokenCountMode.EXACT,
            encoding=self.capabilities.encoding,
            method=self.capabilities.name,
            characters=len(text),
            bytes=len(text.encode("utf-8")),
            notes=(
                ()
                if self.capabilities.provider_equivalent
                else ("local exact encoding, not provider-verified",)
            ),
        )


class CountingStrategy:
    """Choose the strongest available counter and label the result."""

    def __init__(self, supplied=None, *, max_input_bytes=1_048_576):
        self.max_input_bytes = max_input_bytes

        if supplied is not None and not isinstance(supplied, InjectedCounter):
            raise TokenizationError("InjectedCounter required")

        self.supplied = supplied
        self.estimator = LocalEstimator()

    def count(self, text):
        if self.supplied is not None:
            return self.supplied.count(text)

        return self.estimator.count(
            text, max_input_bytes=self.max_input_bytes,
        )

    def count_exact(self, text):
        """Count only if an exact tokenizer is available, else ``None``."""

        if self.supplied is None:
            return None

        result = self.supplied.count(text)

        return result if result.mode is TokenCountMode.EXACT else None

    @property
    def exact_available(self):
        return (
            self.supplied is not None
            and self.supplied.capabilities.exact
        )

    @property
    def provider_equivalent(self):
        return (
            self.supplied is not None
            and self.supplied.capabilities.provider_equivalent
        )

    def profile_limitations(self):
        if self.supplied is None:
            return (
                "no_exact_tokenizer_supplied",
                "counts_are_estimates",
                "estimator_spread_is_heuristic_not_a_bound",
            )

        if not self.supplied.capabilities.provider_equivalent:
            return (
                "exact_for_local_encoding_only",
                "provider_overhead_not_included",
            )

        return ()


def adapter_available():
    """Whether an optional tiktoken adapter could be imported."""

    try:
        import tiktoken  # noqa: F401
    except Exception:
        return False

    return True


def tiktoken_counter(encoding_name="cl100k_base"):
    """Optional adapter for a local ``tiktoken`` encoding.

    Never downloads a vocabulary (``tiktoken`` fetches on first use; this
    adapter does not force it), never contacts the network itself, and is
    never required. The encoding is a local tokenizer, not the provider's
    billing count, so ``provider_equivalent`` stays false.
    """

    try:
        import tiktoken
    except Exception as error:
        raise TokenizationError(
            "tiktoken is not installed; it is an optional extra",
        ) from error

    encoding = tiktoken.get_encoding(encoding_name)

    capabilities = TokenizerCapabilities(
        name=f"tiktoken:{encoding_name}",
        encoding=encoding_name,
        version=getattr(tiktoken, "__version__", None),
        exact=True,
        offline=False,
        provider_equivalent=False,
        notes=(
            "Local encoding; environment may cache the vocabulary.",
            "Not the provider's billing tokenizer unless stated.",
        ),
    )

    return InjectedCounter(
        lambda text: len(encoding.encode(text)), capabilities,
    )


__all__ = [
    "CountingStrategy",
    "InjectedCounter",
    "LocalEstimator",
    "TokenizationError",
    "adapter_available",
    "tiktoken_counter",
]
