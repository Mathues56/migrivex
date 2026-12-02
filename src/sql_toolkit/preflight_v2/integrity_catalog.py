"""Deterministic catalog of integrity rules.

Stable ``INT-*`` identifiers. Each rule states its condition, dimension,
limitations and a technical reference. Rules carry no severity.
"""

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class IntegrityRule:
    rule_id: str
    description: str
    condition: str
    dimension: str
    limitations: tuple[str, ...]
    reference: str | None = None

    def __post_init__(self):
        if not isinstance(self.rule_id, str) or not self.rule_id:
            raise ValueError("Rule id required")

        if not isinstance(self.limitations, tuple):
            raise ValueError("Limitations must be immutable")


_RULES = (
    IntegrityRule(
        "INT-PK-DECLARED",
        "A primary key is declared for the table.",
        "PRIMARY KEY present",
        "constraint",
        ("Uniqueness of existing rows is not verified.",),
        "PostgreSQL: Constraints (Primary Keys)",
    ),
    IntegrityRule(
        "INT-PK-MISSING",
        "A table has no declared primary key.",
        "no PRIMARY KEY in declared history",
        "constraint",
        (
            ("Absence in the analyzed history is not proof of absence in a "
            "live database."),
        ),
        "PostgreSQL: Constraints",
    ),
    IntegrityRule(
        "INT-FK-DECLARED",
        "A foreign key is declared.",
        "FOREIGN KEY present",
        "constraint",
        ("Referential state of existing rows is not verified.",),
        "PostgreSQL: Constraints (Foreign Keys)",
    ),
    IntegrityRule(
        "INT-FK-TARGET-UNKNOWN",
        "The referenced table could not be resolved in declared history.",
        "referenced table not in declared tables",
        "foreign_key",
        (
            "The referenced table may exist outside the analyzed migrations.",
        ),
        "PostgreSQL: Constraints (Foreign Keys)",
    ),
    IntegrityRule(
        "INT-FK-TARGET-AMBIGUOUS",
        "The referenced columns were omitted and no unambiguous key exists.",
        "REFERENCES without column list, no unique/PK target",
        "foreign_key",
        (
            ("PostgreSQL requires a unique or primary key on the referenced "
            "columns; it is not assumed here."),
        ),
        "PostgreSQL: Constraints (Foreign Keys)",
    ),
    IntegrityRule(
        "INT-FK-TARGET-RESOLVED",
        "The referenced columns were omitted and an unambiguous primary key "
        "resolves them.",
        "REFERENCES without column list, single PK target",
        "foreign_key",
        (
            ("Only resolution against a declared primary key is attempted; "
            "type compatibility is checked separately."),
        ),
        "PostgreSQL: Constraints (Foreign Keys)",
    ),
    IntegrityRule(
        "INT-FK-COLUMN-COUNT-MISMATCH",
        "The referencing and referenced column counts differ.",
        "len(FK columns) != len(referenced columns)",
        "foreign_key",
        ("PostgreSQL would reject this; it is reported, not asserted.",),
        "PostgreSQL: CREATE TABLE (Foreign Keys)",
    ),
    IntegrityRule(
        "INT-FK-TYPE-UNKNOWN",
        "Column type compatibility for the foreign key is not verified.",
        "types not resolvable from declared state",
        "foreign_key",
        (
            ("Equal types are not sufficient by themselves; casts matter "
            "too, which are not modelled."),
        ),
        "PostgreSQL: CREATE CAST",
    ),
    IntegrityRule(
        "INT-FK-TYPE-COMPATIBLE",
        "The referencing and referenced columns share a canonical declared "
        "type.",
        "all FK column types resolve to the same canonical type",
        "foreign_key",
        (
            ("Compatibility is declared-type equality only; casts and "
             "existing row values are not verified."),
        ),
        "PostgreSQL: Constraints (Foreign Keys)",
    ),
    IntegrityRule(
        "INT-FK-NOT-VALID",
        "A foreign key was declared NOT VALID.",
        "NOT VALID on FOREIGN KEY",
        "validation",
        (
            ("Existing rows are unchecked until VALIDATE; new rows are "
            "still checked."),
        ),
        "PostgreSQL: ALTER TABLE",
    ),
    IntegrityRule(
        "INT-UNIQUE-DECLARED",
        "A UNIQUE constraint is declared.",
        "UNIQUE present",
        "constraint",
        ("Uniqueness of existing rows is not verified.",),
        "PostgreSQL: Constraints (Unique)",
    ),
    IntegrityRule(
        "INT-CHECK-DECLARED",
        "A CHECK constraint is declared.",
        "CHECK present",
        "constraint",
        (
            ("The expression is not evaluated; existing rows are not "
            "verified."),
        ),
        "PostgreSQL: Constraints (Check)",
    ),
    IntegrityRule(
        "INT-CHECK-NOT-VALID",
        "A CHECK constraint was declared NOT VALID.",
        "NOT VALID on CHECK",
        "validation",
        ("Existing rows are unchecked until VALIDATE.",),
        "PostgreSQL: ALTER TABLE",
    ),
    IntegrityRule(
        "INT-NULL-DECLARED",
        "A NOT NULL constraint is declared.",
        "NOT NULL present",
        "constraint",
        ("Null presence in existing rows is not verified.",),
        "PostgreSQL: Constraints (Not-Null)",
    ),
    IntegrityRule(
        "INT-VALIDATION-DECLARED",
        "A constraint is declared valid at creation.",
        "NOT VALID absent",
        "validation",
        (
            ("Declared validation is not proof that the database enforced it; "
            "existing rows are not read."),
        ),
        "PostgreSQL: ALTER TABLE",
    ),
    IntegrityRule(
        "INT-VALIDATION-VALIDATED",
        "A constraint is validated by a later VALIDATE CONSTRAINT.",
        "VALIDATE CONSTRAINT",
        "validation",
        (
            "The scan itself and its success are not observed.",
        ),
        "PostgreSQL: ALTER TABLE",
    ),
    IntegrityRule(
        "INT-STATE-UNNAMED",
        "A constraint has no declared name.",
        "constraint without explicit name",
        "state",
        (
            "PostgreSQL generates a name; it is not invented here.",
        ),
        "PostgreSQL: Constraints (names)",
    ),
    IntegrityRule(
        "INT-STATE-RECREATED",
        "A constraint name was dropped and re-created (new generation).",
        "generation > 1",
        "state",
        ("Historic generations are preserved, not merged.",),
        None,
    ),
    IntegrityRule(
        "INT-INDEX-UNIQUE",
        "A unique index is declared.",
        "CREATE UNIQUE INDEX",
        "index",
        (
            ("A unique index is not automatically a valid foreign-key target; "
            "that depends on the referenced constraint."),
        ),
        "PostgreSQL: Indexes (Unique)",
    ),
    IntegrityRule(
        "INT-INDEX-PARTIAL",
        "A partial index is declared.",
        "WHERE predicate on index",
        "index",
        ("The predicate is not evaluated.",),
        "PostgreSQL: Indexes (Partial)",
    ),
    IntegrityRule(
        "INT-INDEX-EXPRESSION",
        "An expression index is declared.",
        "non-column index element",
        "index",
        ("The expression is not evaluated.",),
        "PostgreSQL: Indexes (Expression)",
    ),
    IntegrityRule(
        "INT-INDEX-INCLUDE",
        "An index declares INCLUDE columns.",
        "INCLUDE (…) on index",
        "index",
        ("Include columns are not usable as key columns.",),
        "PostgreSQL: CREATE INDEX",
    ),
    IntegrityRule(
        "INT-INDEX-CONCURRENTLY",
        "An index is created CONCURRENTLY.",
        "CONCURRENTLY on CREATE INDEX",
        "index",
        (
            ("Concurrent build validity is not observed; a failed build can "
            "leave an invalid index."),
        ),
        "PostgreSQL: CREATE INDEX",
    ),
    IntegrityRule(
        "INT-INDEX-DROPPED",
        "An index is dropped.",
        "DROP INDEX",
        "index",
        ("Whether the index was a constraint's index is not always known.",),
        "PostgreSQL: DROP INDEX",
    ),
    IntegrityRule(
        "INT-DEPENDENCY-DECLARED",
        "A declared dependency links the target to the constraint.",
        "impact analysis found dependents",
        "dependency",
        ("A declared dependency is not a proven integrity violation.",),
        None,
    ),
    IntegrityRule(
        "INT-STATE-INCOMPLETE",
        "Declared history for constraints or indexes is incomplete.",
        "prior declared state unknown",
        "state",
        (
            "No constraint or index is invented from incomplete history.",
        ),
        None,
    ),
)

CATALOG = MappingProxyType({rule.rule_id: rule for rule in _RULES})


def get_rule(rule_id):
    return CATALOG.get(rule_id)


def registered_rules():
    return tuple(sorted(CATALOG.values(), key=lambda item: item.rule_id))


__all__ = [
    "CATALOG",
    "IntegrityRule",
    "get_rule",
    "registered_rules",
]
