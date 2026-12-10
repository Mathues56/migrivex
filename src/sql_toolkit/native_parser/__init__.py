"""Independent native PostgreSQL parser for Migrivex.

Phase 02 built the typed binding; Phase 03 adds safety infrastructure: crash
isolation via a supervised worker subprocess, a strict JSON wire protocol,
platform resource controls, bounded concurrency, and a proof of the
use-after-free defect that Phase 02 shipped.

It is *not* wired into the six engines yet and ``pglast`` remains the production
parser. All source is derived from libpg_query's public C header and Protobuf
schema (both permissive). Nothing here executes SQL or connects to a database.
"""

from .capabilities import EXPERIMENTAL, PRODUCTION_SAFE, Capabilities
from .limits import DEFAULT_LIMITS, Limits
from .native_errors import (
    NativeABIError,
    NativeDepthLimitError,
    NativeInputError,
    NativeInputLimitError,
    NativeLibraryError,
    NativeLibraryNotFound,
    NativeNodeLimitError,
    NativeOutputLimitError,
    NativeParseError,
    NativeParserError,
    NativeVersionMismatch,
)
from .parser import NativeParser, open_parser
from .scanner import Token

__version__ = "0.2.0"

__all__ = [
    "DEFAULT_LIMITS",
    "EXPERIMENTAL",
    "PRODUCTION_SAFE",
    "Capabilities",
    "Limits",
    "NativeABIError",
    "NativeDepthLimitError",
    "NativeInputError",
    "NativeInputLimitError",
    "NativeLibraryError",
    "NativeLibraryNotFound",
    "NativeNodeLimitError",
    "NativeOutputLimitError",
    "NativeParseError",
    "NativeParser",
    "NativeParserError",
    "NativeVersionMismatch",
    "Token",
    "open_parser",
]
