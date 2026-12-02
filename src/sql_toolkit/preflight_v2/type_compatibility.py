"""Conservative comparison of declared PostgreSQL column types.

Two rules guide every decision here:

- Equal, fully-resolved types are compatible *within the model* only.
- Anything not provably understood is reported as ``UNKNOWN`` or
  ``UNSUPPORTED`` — never assumed equivalent.

The model records what PostgreSQL's documented conversion behaviour says for
the cases it can name, and never claims that a conversion preserves data,
nor that existing rows fit, nor that external consumers still work.
"""

from dataclasses import dataclass

from .compatibility_model import (
    CompatibilityKnowledge,
    CompatibilityStatus,
    TypeCompatibility,
)

#: Alias -> canonical type family and canonical name.
#: Only well-documented PostgreSQL aliases are listed; an unknown name is
#: never folded into another type.
_ALIASES = {
    "smallint": ("integer", "int2"),
    "int2": ("integer", "int2"),
    "integer": ("integer", "int4"),
    "int": ("integer", "int4"),
    "int4": ("integer", "int4"),
    "bigint": ("integer", "int8"),
    "int8": ("integer", "int8"),
    "numeric": ("numeric", "numeric"),
    "decimal": ("numeric", "numeric"),
    "real": ("float", "float4"),
    "float4": ("float", "float4"),
    "double precision": ("float", "float8"),
    "float8": ("float", "float8"),
    "text": ("text", "text"),
    "varchar": ("varchar", "varchar"),
    "character varying": ("varchar", "varchar"),
    "character": ("char", "bpchar"),
    "char": ("char", "bpchar"),
    "uuid": ("uuid", "uuid"),
    "date": ("temporal", "date"),
    "timestamp": ("timestamp", "timestamp"),
    "timestamp with time zone": ("timestamp_tz", "timestamptz"),
    "timestamptz": ("timestamp_tz", "timestamptz"),
    "timestamp without time zone": ("timestamp", "timestamp"),
    "time": ("time", "time"),
    "time without time zone": ("time", "time"),
    "time with time zone": ("time_tz", "timetz"),
    "boolean": ("boolean", "bool"),
    "bool": ("boolean", "bool"),
    "json": ("json", "json"),
    "jsonb": ("jsonb", "jsonb"),
    "bytea": ("bytea", "bytea"),
}

#: Canonical pg_catalog names that may appear in a qualified type name.
_PG_CATALOG_ALIASES = {
    "int2": "int2", "int4": "int4", "int8": "int8",
    "numeric": "numeric", "float4": "float4", "float8": "float8",
    "varchar": "varchar", "bpchar": "bpchar", "text": "text",
    "uuid": "uuid", "date": "date", "timestamp": "timestamp",
    "timestamptz": "timestamptz", "time": "time", "timetz": "timetz",
    "bool": "bool", "json": "json", "jsonb": "jsonb", "bytea": "bytea",
}

#: Integer widening order (capacity strictly grows).
_INTEGER_ORDER = {"int2": 1, "int4": 2, "int8": 3}

#: Documented implicit/assignment-safe widening conversions between
#: canonical types. These describe *type* conversion only.
_IMPLICIT_SAFE = {
    ("int2", "int4"), ("int2", "int8"), ("int4", "int8"),
    ("int2", "numeric"), ("int4", "numeric"), ("int8", "numeric"),
    ("int2", "float4"), ("int4", "float4"), ("int2", "float8"),
    ("int4", "float8"), ("int8", "float8"),
    ("float4", "float8"),
    ("varchar", "text"),
    ("json", "jsonb"),
}

#: Documented conversions that may lose data or fail on existing values and
#: therefore require review, not a silent rewrite.
_RISKY_NARROWING = {
    ("int8", "int4"), ("int8", "int2"), ("int4", "int2"),
    ("numeric", "int8"), ("numeric", "int4"), ("numeric", "int2"),
    ("float8", "float4"), ("float4", "int4"), ("float8", "int8"),
    ("text", "varchar"),
    ("jsonb", "json"),
}

#: Pairs PostgreSQL cannot convert without a cast it does not provide
#: implicitly; an explicit conversion (or a USING clause) is required.
_REQUIRES_EXPLICIT = {
    ("int8", "uuid"), ("int4", "uuid"), ("int2", "uuid"),
    ("uuid", "int4"), ("uuid", "text"),
    ("timestamp", "timestamptz"), ("timestamptz", "timestamp"),
    ("boolean", "int4"),
    ("json", "text"), ("jsonb", "text"),
}


@dataclass(frozen=True, slots=True)
class ParsedType:
    """A parsed declared type: canonical name, family, modifiers, array."""

    raw: str
    canonical: str | None
    family: str | None
    modifiers: tuple[str, ...] = ()
    is_array: bool = False
    resolved: bool = True
    unsupported_reason: str | None = None


def parse_type(label):
    """Parse a ``TypeReference.label()`` string conservatively.

    Returns ``ParsedType`` with ``canonical=None`` and ``resolved=False``
    when the type is not understood. Local (non ``pg_catalog``) types are
    resolved only by an exact alias match *without* schema qualification; a
    schema-qualified non-catalog type is treated as user-defined.
    """

    if not label:
        return ParsedType(
            raw="", canonical=None, family=None, resolved=False,
            unsupported_reason="type_not_stated",
        )

    text = label.strip()

    # Array suffix (possibly repeated): ``int[]``, ``text[][]``.
    is_array = text.endswith("[]")

    while text.endswith("[]"):
        text = text[:-2].strip()

    modifiers = ()

    if "(" in text and text.endswith(")"):
        base, _, mods = text.partition("(")
        text = base.strip()
        modifiers = tuple(
            part.strip() for part in mods[:-1].split(",")
        )

    parts = text.split(".")

    schema = None

    if len(parts) >= 2:
        schema = ".".join(parts[:-1])
        name = parts[-1]
    else:
        name = parts[0]

    key = name.lower()

    if schema is not None and schema.lower() != "pg_catalog":
        # A user-defined, schema-qualified type: enum, domain or composite.
        return ParsedType(
            raw=label, canonical=None, family=None,
            modifiers=modifiers, is_array=is_array, resolved=False,
            unsupported_reason="user_defined_type",
        )

    if schema == "pg_catalog" and key in _PG_CATALOG_ALIASES:
        canonical = _PG_CATALOG_ALIASES[key]
        family = _family_of(canonical)

        return ParsedType(
            raw=label, canonical=canonical, family=family,
            modifiers=modifiers, is_array=is_array,
        )

    entry = _ALIASES.get(key)

    if entry is None:
        return ParsedType(
            raw=label, canonical=None, family=None,
            modifiers=modifiers, is_array=is_array, resolved=False,
            unsupported_reason="unknown_type",
        )

    family, canonical = entry

    return ParsedType(
        raw=label, canonical=canonical, family=family,
        modifiers=modifiers, is_array=is_array,
    )


def _family_of(canonical):
    for family, name in _ALIASES.values():
        if name == canonical:
            return family

    return None


def compare_types(previous_label, proposed_label, *,
                  postgres_version=None, using=False):
    """Compare a previous and a proposed declared type conservatively.

    Returns a :class:`TypeCompatibility`. ``previous_label`` may be ``None``
    (unknown prior type). Neither argument is invented; an unresolved type
    yields ``UNKNOWN``/``UNSUPPORTED``.
    """

    previous = parse_type(previous_label) if previous_label else None
    proposed = parse_type(proposed_label) if proposed_label else None

    changes = []

    if previous is None:
        return TypeCompatibility(
            previous=None, proposed=proposed_label,
            family="unknown", status=CompatibilityStatus.UNKNOWN,
            knowledge=CompatibilityKnowledge.INCONCLUSIVE,
            conditions=("previous_type_unknown",),
            unknowns=("previous_type_unknown",),
        )

    if proposed is None:
        return TypeCompatibility(
            previous=previous_label, proposed=None,
            family=previous.family or "unknown",
            status=CompatibilityStatus.UNKNOWN,
            knowledge=CompatibilityKnowledge.INCONCLUSIVE,
            conditions=("proposed_type_unknown",),
            unknowns=("proposed_type_unknown",),
        )

    if not previous.resolved or not proposed.resolved:
        reason = previous.unsupported_reason or proposed.unsupported_reason
        return TypeCompatibility(
            previous=previous_label, proposed=proposed_label,
            family=proposed.family or "unknown",
            status=CompatibilityStatus.UNSUPPORTED,
            knowledge=CompatibilityKnowledge.UNKNOWN,
            conditions=(reason or "type_unresolved",),
            unknowns=(reason or "type_unresolved",),
        )

    if previous.is_array != proposed.is_array:
        changes.append("array_dimensionality_changed")

    if previous.canonical == proposed.canonical:
        return _same_canonical(
            previous, proposed, previous_label, proposed_label,
            changes, postgres_version,
        )

    pair = (previous.canonical, proposed.canonical)

    # Widening or documented implicit-safe conversion.
    if pair in _IMPLICIT_SAFE or (
        previous.family == "integer" and proposed.family == "integer"
        and _INTEGER_ORDER.get(proposed.canonical, 0)
        > _INTEGER_ORDER.get(previous.canonical, 0)
    ):
        changes.append(
            "type_widened"
            if previous.family == proposed.family
            else "implicitly_convertible"
        )

        return TypeCompatibility(
            previous=previous_label, proposed=proposed_label,
            family=proposed.family or "unknown",
            status=CompatibilityStatus.COMPATIBLE_WITHIN_MODEL,
            knowledge=CompatibilityKnowledge.INFERRED,
            changes=tuple(changes),
            conditions=(
                "assignment_conversion_permitted",
                "existing_data_not_verified",
            ),
            capacity_preserved=True,
            unknowns=("existing_data_not_verified",),
        )

    if pair in _RISKY_NARROWING or (
        previous.family == "integer" and proposed.family == "integer"
        and _INTEGER_ORDER.get(proposed.canonical, 0)
        < _INTEGER_ORDER.get(previous.canonical, 0)
    ):
        changes.append("capacity_may_reduce")

        return TypeCompatibility(
            previous=previous_label, proposed=proposed_label,
            family=proposed.family or "unknown",
            status=CompatibilityStatus.POTENTIALLY_INCOMPATIBLE,
            knowledge=CompatibilityKnowledge.INFERRED,
            changes=tuple(changes),
            conditions=(
                "narrowing_conversion",
                "may_fail_on_existing_values",
                "dependent_data_not_verified",
            ),
            unknowns=("existing_data_not_verified",),
        )

    if pair in _REQUIRES_EXPLICIT:
        changes.append("semantic-or-explicit-conversion")

        status = (
            CompatibilityStatus.EXPLICIT_CONVERSION_REQUIRED
            if not using
            else CompatibilityStatus.DECLARED_CONTRACT_CHANGED
        )

        conditions = ["conversion_may_require_explicit_cast"]

        if using:
            conditions.append("using_clause_declared")

        return TypeCompatibility(
            previous=previous_label, proposed=proposed_label,
            family=proposed.family or "unknown",
            status=status,
            knowledge=CompatibilityKnowledge.INFERRED,
            changes=tuple(changes),
            conditions=tuple(conditions),
            explicit_conversion_required=not using,
            unknowns=(
                "conversion_outcome_not_verified",
                "existing_data_not_verified",
            ),
        )

    # Different families with no documented safe path: never guess.
    changes.append("cross_family_conversion")

    return TypeCompatibility(
        previous=previous_label, proposed=proposed_label,
        family=proposed.family or "unknown",
        status=CompatibilityStatus.UNKNOWN,
        knowledge=CompatibilityKnowledge.INCONCLUSIVE,
        changes=tuple(changes),
        conditions=("no_documented_safe_conversion",),
        explicit_conversion_required=not using,
        unknowns=("conversion_not_modelled",),
    )


def _same_canonical(previous, proposed, previous_label, proposed_label,
                    changes, postgres_version):
    """Compare modifiers when the canonical type is unchanged."""

    before = previous.modifiers
    after = proposed.modifiers

    if before == after:
        if previous.is_array:
            changes.append("array_type")

        return TypeCompatibility(
            previous=previous_label, proposed=proposed_label,
            family=proposed.family or "unknown",
            status=CompatibilityStatus.NOT_APPLICABLE,
            knowledge=CompatibilityKnowledge.KNOWN,
            changes=tuple(changes),
            conditions=("type_unchanged",),
        )

    # A missing modifier is "unknown", not "unlimited" or "equal".
    if not before or not after:
        return TypeCompatibility(
            previous=previous_label, proposed=proposed_label,
            family=proposed.family or "unknown",
            status=CompatibilityStatus.UNKNOWN,
            knowledge=CompatibilityKnowledge.INCONCLUSIVE,
            changes=(*changes, "modifier_partially_unknown"),
            conditions=("modifier_not_both_stated",),
            unknowns=("modifier_not_both_stated",),
        )

    verdict = _modifier_verdict(previous.family, before, after)

    return verdict(
        previous_label, proposed_label, proposed, changes
    )


def _modifier_verdict(family, before, after):
    def build(previous_label, proposed_label, proposed, changes):
        widened, _lossy, unknown = _compare_modifiers(family, before, after)

        if unknown:
            return TypeCompatibility(
                previous=previous_label, proposed=proposed_label,
                family=proposed.family or "unknown",
                status=CompatibilityStatus.UNKNOWN,
                knowledge=CompatibilityKnowledge.INCONCLUSIVE,
                changes=tuple(changes),
                conditions=("modifier_not_comparable",),
                unknowns=("modifier_not_comparable",),
            )

        if widened:
            return TypeCompatibility(
                previous=previous_label, proposed=proposed_label,
                family=proposed.family or "unknown",
                status=CompatibilityStatus.COMPATIBLE_WITHIN_MODEL,
                knowledge=CompatibilityKnowledge.INFERRED,
                changes=(*changes, "modifier_widened"),
                conditions=(
                    "declared_capacity_increased",
                    "existing_data_not_verified",
                ),
                capacity_preserved=True,
                unknowns=("existing_data_not_verified",),
            )

        return TypeCompatibility(
            previous=previous_label, proposed=proposed_label,
            family=proposed.family or "unknown",
            status=CompatibilityStatus.POTENTIALLY_INCOMPATIBLE,
            knowledge=CompatibilityKnowledge.INFERRED,
            changes=(*changes, "modifier_narrowed"),
            conditions=(
                "declared_capacity_reduced",
                "may_fail_on_existing_values",
            ),
            unknowns=("existing_data_not_verified",),
        )

    return build


def _compare_modifiers(family, before, after):
    """Return ``(widened, lossy, unknown)`` for two stated modifiers."""

    try:
        before_ints = tuple(int(item) for item in before)
        after_ints = tuple(int(item) for item in after)
    except ValueError:
        return False, False, True

    if family in ("varchar", "char"):
        # Single length modifier.
        old_len = before_ints[0] if before_ints else None
        new_len = after_ints[0] if after_ints else None

        if old_len is None or new_len is None:
            return False, False, True

        if new_len >= old_len:
            return True, False, False

        return False, True, False

    if family == "numeric":
        old_precision = before_ints[0] if before_ints else None
        old_scale = before_ints[1] if len(before_ints) > 1 else 0
        new_precision = after_ints[0] if after_ints else None
        new_scale = after_ints[1] if len(after_ints) > 1 else 0

        if old_precision is None or new_precision is None:
            return False, False, True

        # Room for integer digits = precision - scale.
        old_integer = old_precision - old_scale
        new_integer = new_precision - new_scale

        if new_integer >= old_integer and new_scale >= old_scale:
            return True, False, False

        return False, True, False

    return False, False, True


__all__ = [
    "ParsedType",
    "compare_types",
    "parse_type",
]
