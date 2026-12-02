"""Deterministic catalog of compatibility rules.

Each rule has a stable identifier, one compatibility dimension, the
conditions it needs, its documented limitation and a technical reference.
Rules are not created to inflate a count: every entry is used by the engine.

Technical references are the PostgreSQL documentation (semantic authority),
plus the studied design references (pg-schema-diff MIT, squawk Apache-2.0,
pgfence MIT). Only identifiers and behaviour are mirrored; no code is copied.
"""

from dataclasses import dataclass
from types import MappingProxyType

from .compatibility_model import CompatibilityDimension


@dataclass(frozen=True, slots=True)
class CompatibilityRule:
    rule_id: str
    description: str
    dimension: CompatibilityDimension
    conditions: tuple[str, ...]
    limitations: tuple[str, ...]
    reference: str | None = None

    def __post_init__(self):
        if not isinstance(self.rule_id, str) or not self.rule_id:
            raise ValueError("Rule id required")

        if not isinstance(self.dimension, CompatibilityDimension):
            raise ValueError("Invalid dimension")


D_ = CompatibilityDimension

_RULES = (
    CompatibilityRule(
        "COMP-TYPE-WIDEN",
        "Proposed type has strictly larger capacity in the same family.",
        D_.TYPE_CONVERSION,
        ("both types resolved", "same family", "capacity strictly grows"),
        (
            ("Existing rows are not verified; only the declared type is "
            "compared."),
        ),
        "PostgreSQL docs: Data Types; Type Conversion",
    ),
    CompatibilityRule(
        "COMP-TYPE-NARROW",
        "Proposed type has smaller capacity; data may not fit.",
        D_.TYPE_CONVERSION,
        ("both types resolved", "same family", "capacity shrinks"),
        (
            "Whether existing values fit is unknown; the statement may fail.",
        ),
        "PostgreSQL docs: Data Types",
    ),
    CompatibilityRule(
        "COMP-TYPE-CROSS",
        "Types from different families with no documented safe path.",
        D_.TYPE_CONVERSION,
        ("both types resolved", "different families"),
        (
            ("Conversion outcome is not modelled; requires manual review and "
            "possibly a USING expression."),
        ),
        "PostgreSQL docs: CREATE CAST; Type Conversion",
    ),
    CompatibilityRule(
        "COMP-TYPE-USING",
        "An explicit USING expression is declared.",
        D_.TYPE_CONVERSION,
        ("ALTER COLUMN TYPE carries USING",),
        (
            "The expression is never evaluated; success cannot be assumed.",
        ),
        "PostgreSQL docs: ALTER TABLE",
    ),
    CompatibilityRule(
        "COMP-TYPE-UNRESOLVED",
        "A declared type could not be resolved (enum, domain, user type).",
        D_.TYPE_CONVERSION,
        ("type is not a known built-in",),
        (
            ("User-defined types are not resolved statically; no equivalence "
            "is assumed."),
        ),
        None,
    ),
    CompatibilityRule(
        "COMP-TYPE-MODIFIER",
        "Length/precision/scale modifier changed.",
        D_.TYPE_CONVERSION,
        ("both modifiers stated", "same canonical type"),
        (
            ("A missing modifier is unknown, not unlimited; data fit is not "
            "verified."),
        ),
        "PostgreSQL docs: Character Types; Numeric Types",
    ),
    CompatibilityRule(
        "COMP-COLUMN-ADD",
        "A column is added.",
        D_.STRUCTURAL,
        ("ADD COLUMN",),
        (
            "Backfill cost and default evaluation are unknown.",
        ),
        "PostgreSQL docs: ALTER TABLE",
    ),
    CompatibilityRule(
        "COMP-COLUMN-DROP",
        "A column is removed; consumers of the column may break.",
        D_.STRUCTURAL,
        ("DROP COLUMN",),
        (
            ("Dependent objects and external queries are not exhaustively "
            "known; data is discarded by PostgreSQL."),
        ),
        "PostgreSQL docs: ALTER TABLE",
    ),
    CompatibilityRule(
        "COMP-COLUMN-RENAME",
        "A column is renamed; references by old name break.",
        D_.STRUCTURAL,
        ("RENAME COLUMN",),
        (
            "External queries, views and ORM mappings are not analyzed.",
        ),
        "PostgreSQL docs: ALTER TABLE",
    ),
    CompatibilityRule(
        "COMP-NULL-SET",
        "NOT NULL is set; existing NULLs would prevent it.",
        D_.DATA,
        ("SET NOT NULL",),
        (
            "Presence of NULL values is not verified.",
        ),
        "PostgreSQL docs: ALTER TABLE; Constraints",
    ),
    CompatibilityRule(
        "COMP-NULL-DROP",
        "NOT NULL is dropped; the contract is relaxed.",
        D_.STRUCTURAL,
        ("DROP NOT NULL",),
        (
            "Consumers that rely on non-null values are not analyzed.",
        ),
        "PostgreSQL docs: ALTER TABLE",
    ),
    CompatibilityRule(
        "COMP-DEFAULT-SET",
        "A column default is set or changed.",
        D_.STRUCTURAL,
        ("SET DEFAULT",),
        (
            ("Existing rows are not rewritten; the expression is not "
            "evaluated."),
        ),
        "PostgreSQL docs: ALTER TABLE",
    ),
    CompatibilityRule(
        "COMP-DEFAULT-DROP",
        "A column default is removed.",
        D_.STRUCTURAL,
        ("DROP DEFAULT",),
        (
            "Future inserts relying on the default may fail.",
        ),
        "PostgreSQL docs: ALTER TABLE",
    ),
    CompatibilityRule(
        "COMP-OBJECT-DROP-TABLE",
        "A table is removed.",
        D_.STRUCTURAL,
        ("DROP TABLE",),
        (
            "Dependent objects are only known through the historical graph.",
        ),
        "PostgreSQL docs: DROP TABLE",
    ),
    CompatibilityRule(
        "COMP-OBJECT-RENAME",
        "A table or object is renamed.",
        D_.STRUCTURAL,
        ("RENAME",),
        (
            "External consumers are not analyzed.",
        ),
        "PostgreSQL docs: ALTER TABLE RENAME",
    ),
    CompatibilityRule(
        "COMP-DEPENDENCY-DIRECT",
        "Resolved dependent objects reference the changed target.",
        D_.DEPENDENT_OBJECTS,
        ("impact analysis found direct dependents",),
        (
            "A declared dependency is not a proven failure.",
        ),
        None,
    ),
    CompatibilityRule(
        "COMP-DEPENDENCY-TABLE-LEVEL",
        "Only table-level dependency evidence exists.",
        D_.DEPENDENT_OBJECTS,
        ("impact analysis found table-level dependents",),
        (
            ("Column-level incompatibility cannot be concluded from a "
            "table-level edge."),
        ),
        None,
    ),
    CompatibilityRule(
        "COMP-EXTERNAL-CONTRACT",
        "A declared structural contract changed; external consumers may "
        "break.",
        D_.EXTERNAL_APPLICATIONS,
        ("a structural contract change is declared",),
        (
            "Application code is not read; this is a potential risk only.",
        ),
        None,
    ),
    CompatibilityRule(
        "COMP-VERSION-UNKNOWN",
        "PostgreSQL server version is unknown.",
        D_.POSTGRES_VERSION,
        ("no server version supplied",),
        (
            ("Version-specific behaviour is not applied without a known "
            "version; the parser version is not the server version."),
        ),
        None,
    ),
    CompatibilityRule(
        "COMP-STATE-UNKNOWN",
        "Previous declared state for the target is unknown.",
        D_.STRUCTURAL,
        ("prior state could not be resolved",),
        (
            "No previous type, default or nullability is invented.",
        ),
        None,
    ),
)

CATALOG = MappingProxyType({
    rule.rule_id: rule for rule in _RULES
})


def get_rule(rule_id):
    return CATALOG.get(rule_id)


def registered_rules():
    return tuple(sorted(CATALOG.values(), key=lambda item: item.rule_id))


__all__ = [
    "CATALOG",
    "CompatibilityRule",
    "get_rule",
    "registered_rules",
]
