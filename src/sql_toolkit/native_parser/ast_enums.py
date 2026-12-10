"""AST enums, generated from the licensed libpg_query schema.

Contract (verified against pglast in Phase 02):

- An enum field is exposed on a node as an ``IntEnum`` member, so
  ``stmt.removeType.name == "OBJECT_TABLE"`` works, as the engines expect.
- The **member names** are exactly the proto enum value names (the union of every
  enum's values, as pglast's flat ``ast`` namespace does).
- The **integer values** are *not* guaranteed to match pglast. Phase 02 verified
  that no engine reads an enum integer; only ``.name``, ``isinstance`` and
  string comparison against ``enum_name(...)`` are used (see
  ``docs/native-parser/AST_CONTRACT.md``). Here we assign dense values in
  declaration order, which is stable for a given schema.

Unknown enum values that appear in a parse but are absent from the schema are
surfaced as ``_UnknownEnum`` members so a schema/grammar drift is visible rather
than silently lost.
"""

from __future__ import annotations

from enum import IntEnum

# Filled by ``ast_schema`` at first use.
_ENUM_TYPES: dict[str, type[IntEnum]] = {}
_ENUM_BY_VALUE_NAME: dict[str, IntEnum] = {}


class _UnknownEnum(IntEnum):
    """Placeholder for an enum value not present in the loaded schema."""

    UNKNOWN = -1


def build_enums(enums: dict[str, list[str]]) -> None:
    """Populate the enum registry from a schema ``enums`` mapping."""

    by_name: dict[str, IntEnum] = {}

    for enum_name, member_names in enums.items():
        # Drop the proto's ``*_UNDEFINED`` sentinel: pglast omits it, so the
        # first real member must be the zero member, not the sentinel. (Verified
        # in Phase 02: OnCommitAction has no ``*_UNDEFINED`` in pglast.)
        kept = [name for name in member_names if not name.endswith("_UNDEFINED")]
        if not kept:
            kept = member_names
        members: dict[str, int] = {}
        for index, member_name in enumerate(kept):
            members[member_name] = index
        if not members:
            continue
        enum_type = IntEnum(enum_name, members, module=__name__)
        _ENUM_TYPES[enum_name] = enum_type
        for member_name, member in enum_type.__members__.items():
            # First definition wins; identical names across enums share a value
            # per the flat pglast namespace.
            by_name.setdefault(member_name, member)

    _ENUM_BY_VALUE_NAME.clear()
    _ENUM_BY_VALUE_NAME.update(by_name)


def enum_lookup(value_name: str) -> IntEnum:
    """Return the enum member for a ``name`` as emitted in libpg_query JSON."""

    member = _ENUM_BY_VALUE_NAME.get(value_name)
    if member is not None:
        return member
    return _UnknownEnum.UNKNOWN


def get_enum_type(enum_name: str):
    return _ENUM_TYPES.get(enum_name)


__all__ = [
    "build_enums",
    "enum_lookup",
    "get_enum_type",
]
