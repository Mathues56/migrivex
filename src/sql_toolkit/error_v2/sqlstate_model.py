"""SQLSTATE contracts (Engine 06, Core 02).

A SQLSTATE is exactly five characters from ``[0-9A-Z]``. Recognition is not
causation: a classified code names the condition the server reported, not the
event that caused it.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from .limits import ErrorV2Error


class SQLStateKnowledge(StrEnum):
    """How a code relates to the catalog."""

    KNOWN_CODE = "known_code"        # an exact condition in the catalog
    KNOWN_CLASS = "known_class"      # only the class is catalogued
    UNKNOWN = "unknown"              # not in the catalog
    INVALID = "invalid"              # not a valid five-character code
    EXTENSION = "extension"          # a class known to belong to an extension
    USER_DEFINED = "user_defined"    # a 'P0'/user-defined class


@dataclass(frozen=True, slots=True)
class SQLStateCode:
    """One catalogued SQLSTATE condition."""

    code: str
    class_code: str
    condition: str
    category: str
    reference: str
    source: str = "postgresql"
    supported: bool = True

    def __post_init__(self):
        for name in ("code", "class_code", "condition", "category"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value:
                raise ErrorV2Error(f"SQLStateCode {name} required")

        if len(self.code) != 5:
            raise ErrorV2Error("SQLState code must be five characters")


@dataclass(frozen=True, slots=True)
class SQLStateClass:
    """One catalogued SQLSTATE class."""

    class_code: str
    category: str
    reference: str

    def __post_init__(self):
        if not isinstance(self.class_code, str) or len(self.class_code) != 2:
            raise ErrorV2Error("SQLState class must be two characters")


@dataclass(frozen=True, slots=True)
class SQLStateCondition:
    """A resolved condition for an input code."""

    sqlstate: str
    class_code: str
    condition: str | None
    category: str | None
    knowledge: SQLStateKnowledge
    specialized_support: bool = False

    def __post_init__(self):
        if not isinstance(self.sqlstate, str) or len(self.sqlstate) != 5:
            raise ErrorV2Error("SQLState must be five characters")

        if not isinstance(self.knowledge, SQLStateKnowledge):
            raise ErrorV2Error("SQLStateKnowledge required")

    def as_report(self):
        return {
            "sqlstate": self.sqlstate,
            "class": self.class_code,
            "condition": self.condition,
            "category": self.category,
            "knowledge": str(self.knowledge),
            "catalog_match": self.knowledge is SQLStateKnowledge.KNOWN_CODE,
            "specialized_root_cause_support": self.specialized_support,
        }


@dataclass(frozen=True, slots=True)
class SQLStateClassification:
    """The Core 02 result for one error record."""

    condition: SQLStateCondition | None
    the_class: SQLStateClass | None = None

    def as_report(self):
        return {
            "evaluated": self.condition is not None,
            "condition": (
                None if self.condition is None
                else self.condition.as_report()
            ),
            "class": (
                None if self.the_class is None
                else {
                    "class": self.the_class.class_code,
                    "category": self.the_class.category,
                    "reference": self.the_class.reference,
                }
            ),
        }


@dataclass(frozen=True, slots=True)
class SQLStateReport:
    """The Core 02 envelope."""

    classification: SQLStateClassification
    catalog_version: str
    catalog_size: int
    limitations: tuple[str, ...] = ()
    resources: dict = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.classification, SQLStateClassification):
            raise ErrorV2Error("SQLStateClassification required")

    def to_payload(self):
        return {
            "core": "sqlstate_intelligence",
            "classification": self.classification.as_report(),
            "catalog_version": self.catalog_version,
            "catalog_size": self.catalog_size,
            "limitations": list(self.limitations),
            "resources": dict(self.resources),
            "sql_executed": False,
            "database_modified": False,
        }


__all__ = [
    "SQLStateClass",
    "SQLStateClassification",
    "SQLStateCode",
    "SQLStateCondition",
    "SQLStateKnowledge",
    "SQLStateReport",
]
