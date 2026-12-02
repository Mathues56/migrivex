"""Error Intelligence V2 (Engine 06) - Cores 01-08.

Core 01 Error Parsing, Core 02 SQLSTATE Intelligence, Core 03 Root Cause
Analysis, Core 04 Context Correlation, Core 05 Resolution Intelligence,
Core 06 Evidence Validation, Core 07 Diagnostic Assembly and Core 08 Unified
Integration.

This package parses untrusted PostgreSQL error text and structured objects,
classifies the SQLSTATE against a verified offline catalog, produces bounded
evidence-bound hypotheses, correlates them with earlier engines' reports,
offers conditional recommendations for review, and validates the evidence.
It never executes SQL, never contacts a database, never generates an
executable fix and never claims a confirmed root cause or resolution.
"""

from .correlation_adapter import (
    target_from_identity,
    target_from_text,
)
from .correlation_engine import CorrelationEngine, correlate
from .correlation_model import (
    CORRELATION_DIMENSIONS,
    CorrelationCoverage,
    CorrelationFact,
    CorrelationMatch,
    CorrelationReport,
    CorrelationSource,
    CorrelationStatus,
    CorrelationTarget,
)
from .correlation_policy import CorrelationPolicy
from .diagnostic_assembly import (
    DiagnosticAssembly,
    identity_from_target,
)
from .diagnostic_contract import (
    SCHEMA_VERSION,
    ContractError,
    build_document,
    serialize,
    validate_document,
)
from .diagnostic_model import (
    DIAGNOSTIC_SECTIONS,
    DiagnosticCoverage,
    DiagnosticEvidence,
    DiagnosticHypothesis,
    DiagnosticIdentity,
    DiagnosticLimits,
    DiagnosticOptions,
    DiagnosticRecommendation,
    DiagnosticRequest,
    DiagnosticResult,
    DiagnosticSection,
    DiagnosticStatistics,
    DiagnosticStatus,
)
from .error_intelligence_engine import (
    DiagnosticResponseLimitError,
    ErrorIntelligenceV2,
    diagnose,
    diagnose_document,
)
from .error_model import (
    FIELD_ORDER,
    ErrorField,
    ErrorKnowledge,
    ErrorLocation,
    ErrorParseCoverage,
    ErrorParseLimits,
    ErrorParseReport,
    ErrorRecord,
    ErrorSeverity,
    ErrorSource,
    TypedValue,
)
from .error_parser import ErrorParseError, ErrorParser, parse_error
from .evidence_engine import EvidenceEngine
from .evidence_model import (
    EVIDENCE_DIMENSIONS,
    EvidenceCoverage,
    EvidenceDimensionResult,
    EvidenceFinding,
    EvidenceFindingKind,
    EvidenceLimits,
    EvidenceReport,
    EvidenceState,
)
from .limits import ErrorV2Error
from .resolution_catalog import RULES as RESOLUTION_RULES
from .resolution_catalog import ResolutionRule, rules_for
from .resolution_engine import ResolutionEngine, sort_key
from .resolution_model import (
    ResolutionCoverage,
    ResolutionLimits,
    ResolutionPrerequisite,
    ResolutionRecommendation,
    ResolutionReport,
    ResolutionRisk,
    ResolutionStatus,
)
from .root_cause_engine import (
    RootCauseEngine,
    analyze_root_cause,
    extract_identities,
)
from .root_cause_model import (
    HypothesisState,
    RootCauseCoverage,
    RootCauseEvidence,
    RootCauseHypothesis,
    RootCauseLimits,
    RootCauseReport,
)
from .sqlstate_catalog import (
    CATALOG_SOURCE,
    CATALOG_VERSION,
    CLASSES,
    SPECIALIZED_SUPPORT,
    build_catalog,
)
from .sqlstate_classifier import SQLStateClassifier, classify_code
from .sqlstate_model import (
    SQLStateClass,
    SQLStateClassification,
    SQLStateCode,
    SQLStateCondition,
    SQLStateKnowledge,
    SQLStateReport,
)

__all__ = [
    "CATALOG_SOURCE",
    "CATALOG_VERSION",
    "CLASSES",
    "CORRELATION_DIMENSIONS",
    "DIAGNOSTIC_SECTIONS",
    "EVIDENCE_DIMENSIONS",
    "FIELD_ORDER",
    "RESOLUTION_RULES",
    "SCHEMA_VERSION",
    "SPECIALIZED_SUPPORT",
    "ContractError",
    "CorrelationCoverage",
    "CorrelationEngine",
    "CorrelationFact",
    "CorrelationMatch",
    "CorrelationPolicy",
    "CorrelationReport",
    "CorrelationSource",
    "CorrelationStatus",
    "CorrelationTarget",
    "DiagnosticAssembly",
    "DiagnosticCoverage",
    "DiagnosticEvidence",
    "DiagnosticHypothesis",
    "DiagnosticIdentity",
    "DiagnosticLimits",
    "DiagnosticOptions",
    "DiagnosticRecommendation",
    "DiagnosticRequest",
    "DiagnosticResponseLimitError",
    "DiagnosticResult",
    "DiagnosticSection",
    "DiagnosticStatistics",
    "DiagnosticStatus",
    "ErrorField",
    "ErrorIntelligenceV2",
    "ErrorKnowledge",
    "ErrorLocation",
    "ErrorParseCoverage",
    "ErrorParseError",
    "ErrorParseLimits",
    "ErrorParseReport",
    "ErrorParser",
    "ErrorRecord",
    "ErrorSeverity",
    "ErrorSource",
    "ErrorV2Error",
    "EvidenceCoverage",
    "EvidenceDimensionResult",
    "EvidenceEngine",
    "EvidenceFinding",
    "EvidenceFindingKind",
    "EvidenceLimits",
    "EvidenceReport",
    "EvidenceState",
    "HypothesisState",
    "ResolutionCoverage",
    "ResolutionEngine",
    "ResolutionLimits",
    "ResolutionPrerequisite",
    "ResolutionRecommendation",
    "ResolutionReport",
    "ResolutionRisk",
    "ResolutionRule",
    "ResolutionStatus",
    "RootCauseCoverage",
    "RootCauseEngine",
    "RootCauseEvidence",
    "RootCauseHypothesis",
    "RootCauseLimits",
    "RootCauseReport",
    "SQLStateClass",
    "SQLStateClassification",
    "SQLStateClassifier",
    "SQLStateCode",
    "SQLStateCondition",
    "SQLStateKnowledge",
    "SQLStateReport",
    "TypedValue",
    "analyze_root_cause",
    "build_catalog",
    "build_document",
    "classify_code",
    "correlate",
    "diagnose",
    "diagnose_document",
    "extract_identities",
    "identity_from_target",
    "parse_error",
    "rules_for",
    "serialize",
    "sort_key",
    "target_from_identity",
    "target_from_text",
    "validate_document",
]
