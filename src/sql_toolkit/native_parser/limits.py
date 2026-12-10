"""Resource limits for the native parser.

These limits bound what Migrivex *accepts* and *copies*, not what the C library
uses while parsing. That distinction matters and is documented here and in
``docs/native-parser/RESOURCE_LIMITS.md``:

- :attr:`Limits.max_input_bytes` is enforced **before** the C call, so an
  oversized input never reaches libpg_query.
- :attr:`Limits.max_output_bytes` is enforced **after** the call, on the JSON
  string the library returned. The library already allocated it by then, so this
  does not bound the library's own peak memory.
- :attr:`Limits.max_nodes` and :attr:`Limits.max_depth` are enforced while
  building the typed tree, again after the C call.

Therefore none of these is an absolute memory/CPU bound during native execution.
A real bound must come from the operating system (address-space limits, a worker
process, or a thread with a resource cap). That work belongs to Phase 03
(Safety & Reliability).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    """Verifiable limits for a single parse call.

    The defaults are generous enough for real migrations but small enough that a
    pathological input is rejected quickly.
    """

    #: Maximum input size in UTF-8 bytes accepted before the C call.
    max_input_bytes: int = 8 * 1024 * 1024
    #: Maximum JSON output size in UTF-8 bytes copied into Python.
    max_output_bytes: int = 64 * 1024 * 1024
    #: Maximum scan protobuf size in bytes copied into Python.
    max_scan_bytes: int = 64 * 1024 * 1024
    #: Maximum number of AST nodes materialised in the typed tree.
    max_nodes: int = 2_000_000
    #: Maximum nesting depth of the typed tree.
    max_depth: int = 500

    def __post_init__(self):
        if self.max_input_bytes <= 0:
            raise ValueError("max_input_bytes must be positive")
        if self.max_output_bytes <= 0:
            raise ValueError("max_output_bytes must be positive")
        if self.max_scan_bytes <= 0:
            raise ValueError("max_scan_bytes must be positive")
        if self.max_nodes <= 0:
            raise ValueError("max_nodes must be positive")
        if self.max_depth <= 0:
            raise ValueError("max_depth must be positive")


DEFAULT_LIMITS = Limits()

__all__ = ["DEFAULT_LIMITS", "Limits"]
