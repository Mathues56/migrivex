"""Developer Experience layer (Phase 01).

Local diagnostics and setup for installing and operating Migrivex. Nothing
here executes SQL, contacts a database, reads credentials or sends telemetry.
"""

from .doctor import run_doctor
from .model import (
    CapabilityReport,
    CheckCategory,
    CheckResult,
    CheckState,
    ConfigReport,
    DetectedProject,
    DevError,
    DistributionInfo,
    DoctorReport,
    EngineAvailability,
    EngineCapability,
    InitPlan,
    OptionalDependency,
)

__all__ = [
    "CapabilityReport",
    "CheckCategory",
    "CheckResult",
    "CheckState",
    "ConfigReport",
    "DetectedProject",
    "DevError",
    "DistributionInfo",
    "DoctorReport",
    "EngineAvailability",
    "EngineCapability",
    "InitPlan",
    "OptionalDependency",
    "run_doctor",
]
