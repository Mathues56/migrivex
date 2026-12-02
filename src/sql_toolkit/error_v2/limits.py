"""Error Intelligence V2 — shared limits and error types (Engine 06).

Every core in this package charges one shared budget. Nothing here restarts
a budget between parsing, classification and root-cause analysis.
"""


class ErrorV2Error(ValueError):
    """An Error Intelligence V2 contract was violated."""


__all__ = [
    "ErrorV2Error",
]
