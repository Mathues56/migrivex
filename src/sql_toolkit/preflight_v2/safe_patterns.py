"""Advisory "safer pattern" hints for risky PostgreSQL statements.

The hints are derived from the statement text only. They are suggestions
shown by the text report; they never change a finding, a severity or the
JSON contract, and nothing here executes SQL.
"""

import re
from dataclasses import dataclass

_FLAGS = re.IGNORECASE | re.DOTALL
_NAME = r'((?:"[^"]+"|[\w.]+))'


@dataclass(frozen=True)
class Advice:
    """One suggestion: a short title, an explanation and optional SQL."""

    key: str
    title: str
    detail: str
    example: str = ""


def _squash(sql):
    return re.sub(r"\s+", " ", sql).strip()


def _search(pattern, text):
    return re.search(pattern, text, _FLAGS)


def _create_index(text):
    if not _search(r"^CREATE\s+(UNIQUE\s+)?INDEX\b", text):
        return None

    if _search(r"^CREATE\s+(UNIQUE\s+)?INDEX\s+CONCURRENTLY\b", text):
        return None

    example = re.sub(
        r"^(CREATE\s+(?:UNIQUE\s+)?INDEX)\b",
        r"\1 CONCURRENTLY",
        text,
        count=1,
        flags=_FLAGS,
    )

    return Advice(
        "create-index-concurrently",
        "Build the index without blocking writes",
        "A plain CREATE INDEX blocks INSERT/UPDATE/DELETE on the table "
        "while it builds. CONCURRENTLY avoids that, but it cannot run "
        "inside a transaction block: put it in its own migration or use "
        "your tool's no-transaction mode.",
        example,
    )


def _drop_index(text):
    if not _search(r"^DROP\s+INDEX\b", text):
        return None

    if _search(r"^DROP\s+INDEX\s+CONCURRENTLY\b", text):
        return None

    return Advice(
        "drop-index-concurrently",
        "Drop the index without a heavy lock",
        "DROP INDEX takes an ACCESS EXCLUSIVE lock on the table. "
        "DROP INDEX CONCURRENTLY waits for running queries instead "
        "(not allowed inside a transaction block).",
        re.sub(
            r"^DROP\s+INDEX\b", "DROP INDEX CONCURRENTLY", text,
            count=1, flags=_FLAGS,
        ),
    )


def _add_column(text):
    match = _search(
        r"^ALTER\s+TABLE\s+(?:ONLY\s+)?(?:IF\s+EXISTS\s+)?"
        + _NAME + r".*?\bADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?"
        + _NAME + r"\s+(.+)$",
        text,
    )

    if not match:
        return None

    table, column, definition = match.groups()
    not_null = _search(r"\bNOT\s+NULL\b", definition)
    default = _search(r"\bDEFAULT\s+(.+?)(?:\s+NOT\s+NULL|$)", definition)

    if not_null and not default:
        return Advice(
            "add-not-null-column",
            "Add a NOT NULL column in safe steps",
            "Adding NOT NULL without a default fails when the table "
            "already has rows. Add it as nullable, backfill in batches, "
            "then enforce the constraint without a long scan.",
            f"ALTER TABLE {table} ADD COLUMN {column} <type>;\n"
            f"-- backfill in batches, then:\n"
            f"ALTER TABLE {table} ADD CONSTRAINT {column.strip(chr(34))}"
            f"_not_null CHECK ({column} IS NOT NULL) NOT VALID;\n"
            f"ALTER TABLE {table} VALIDATE CONSTRAINT "
            f"{column.strip(chr(34))}_not_null;\n"
            f"ALTER TABLE {table} ALTER COLUMN {column} SET NOT NULL;",
        )

    if default and "(" in default.group(1):
        return Advice(
            "add-column-volatile-default",
            "Avoid a table rewrite from a function default",
            "A default that calls a function (for example now(), "
            "random() or gen_random_uuid()) may rewrite the whole table. "
            "Add the column without a default, backfill in batches, then "
            "set the default for new rows.",
            f"ALTER TABLE {table} ADD COLUMN {column} <type>;\n"
            f"ALTER TABLE {table} ALTER COLUMN {column} "
            f"SET DEFAULT {default.group(1)};",
        )

    if default:
        return Advice(
            "add-column-constant-default",
            "Constant defaults are cheap on PostgreSQL 11+",
            "From PostgreSQL 11 a constant DEFAULT does not rewrite the "
            "table. If you have not yet, pass --postgres-version (for example "
            "150000) so the analysis can rely on that fact.",
        )

    return None


def _alter_type(text):
    match = _search(
        r"^ALTER\s+TABLE\s+(?:ONLY\s+)?(?:IF\s+EXISTS\s+)?"
        + _NAME + r".*?\bALTER\s+(?:COLUMN\s+)?" + _NAME
        + r"\s+(?:SET\s+DATA\s+)?TYPE\b",
        text,
    )

    if not match:
        return None

    table, column = match.groups()

    return Advice(
        "alter-column-type",
        "Change a column type with expand / contract",
        "ALTER COLUMN TYPE usually rewrites the table under an ACCESS "
        "EXCLUSIVE lock and can fail on existing values. Widening a "
        "varchar length (or varchar to text) is the common exception. "
        "Otherwise add a new column, copy in batches, switch the "
        "application, then drop the old one.",
        f"ALTER TABLE {table} ADD COLUMN {column}_new <new type>;\n"
        f"-- backfill {column}_new in batches, switch readers/writers,\n"
        f"ALTER TABLE {table} DROP COLUMN {column};",
    )


def _add_constraint(text):
    match = _search(
        r"^ALTER\s+TABLE\s+(?:ONLY\s+)?(?:IF\s+EXISTS\s+)?"
        + _NAME + r".*?\bADD\s+CONSTRAINT\s+" + _NAME + r"\s+(.+)$",
        text,
    )

    if not match:
        return None

    table, name, body = match.groups()

    if _search(r"\bNOT\s+VALID\b", body):
        return None

    if _search(r"\b(FOREIGN\s+KEY|CHECK)\b", body):
        return Advice(
            "add-constraint-not-valid",
            "Validate the constraint without a long lock",
            "Adding a FOREIGN KEY or CHECK constraint scans the whole "
            "table while holding a strong lock. Add it NOT VALID, then "
            "VALIDATE CONSTRAINT, which takes a much weaker lock.",
            f"{text.rstrip(';')} NOT VALID;\n"
            f"ALTER TABLE {table} VALIDATE CONSTRAINT {name};",
        )

    if _search(r"\bUNIQUE\b(?!\s+USING)", body) and not _search(
        r"\bUSING\s+INDEX\b", body
    ):
        return Advice(
            "add-unique-using-index",
            "Add the unique constraint from a prebuilt index",
            "Create the unique index CONCURRENTLY first, then attach it "
            "as a constraint; the ALTER is then nearly instant.",
            f"CREATE UNIQUE INDEX CONCURRENTLY {name}_idx "
            f"ON {table} (<columns>);\n"
            f"ALTER TABLE {table} ADD CONSTRAINT {name} "
            f"UNIQUE USING INDEX {name}_idx;",
        )

    return None


def _set_not_null(text):
    match = _search(
        r"^ALTER\s+TABLE\s+(?:ONLY\s+)?(?:IF\s+EXISTS\s+)?"
        + _NAME + r".*?\bALTER\s+(?:COLUMN\s+)?" + _NAME
        + r"\s+SET\s+NOT\s+NULL\b",
        text,
    )

    if not match:
        return None

    table, column = match.groups()

    return Advice(
        "set-not-null",
        "Enforce NOT NULL without a long scan",
        "SET NOT NULL scans the table under an ACCESS EXCLUSIVE lock. "
        "On PostgreSQL 12+, a validated CHECK (col IS NOT NULL) lets "
        "SET NOT NULL skip that scan.",
        f"ALTER TABLE {table} ADD CONSTRAINT {column}_nn "
        f"CHECK ({column} IS NOT NULL) NOT VALID;\n"
        f"ALTER TABLE {table} VALIDATE CONSTRAINT {column}_nn;\n"
        f"ALTER TABLE {table} ALTER COLUMN {column} SET NOT NULL;",
    )


def _drop_destructive(text):
    if _search(r"^DROP\s+TABLE\b", text):
        what = "table"
    elif _search(r"\bDROP\s+(?:COLUMN\s+)?(?!CONSTRAINT\b)\w+", text) and \
            _search(r"^ALTER\s+TABLE\b", text):
        what = "column"
    else:
        return None

    cascade = _search(r"\bCASCADE\b", text)
    extra = (
        " CASCADE also silently drops every dependent view, foreign key "
        "and policy: list what depends on it first."
        if cascade else ""
    )

    return Advice(
        "drop-destructive",
        f"Dropping a {what} cannot be undone",
        "Deploy the application change that stops using it first, keep "
        "a backup or a renamed copy for a while, and drop it in a later "
        "release." + extra,
    )


def _rename(text):
    if not _search(
        r"^ALTER\s+TABLE\b.*?\bRENAME\b|^ALTER\s+(TABLE|VIEW)\s+.*RENAME",
        text,
    ):
        return None

    return Advice(
        "rename",
        "Renames break running clients",
        "Old application versions keep using the old name. Add the new "
        "name, migrate readers and writers, then remove the old one "
        "(a view can bridge a renamed table meanwhile).",
    )


_PATTERNS = (
    _create_index,
    _drop_index,
    _add_column,
    _alter_type,
    _add_constraint,
    _set_not_null,
    _drop_destructive,
    _rename,
)

LOCK_TIMEOUT = Advice(
    "lock-timeout",
    "Fail fast instead of queueing behind long transactions",
    "A blocked ALTER TABLE also blocks every query queued behind it. "
    "Set a short lock_timeout for the migration and retry if needed.",
    "SET lock_timeout = '5s';",
)


def advise(statement_sql):
    """Return the :class:`Advice` items that apply to one statement."""

    text = _squash(statement_sql or "")

    if not text:
        return []

    found = []

    for rule in _PATTERNS:
        advice = rule(text)

        if advice is not None:
            found.append(advice)

    if re.match(r"ALTER\s+TABLE\b", text, _FLAGS) and found:
        found.append(LOCK_TIMEOUT)

    return found
