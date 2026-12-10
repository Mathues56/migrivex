"""A typed Node-tree adapter over the native parser's JSON.

The six engines do not consume raw JSON: they do ``isinstance(node, ast.String)``
and read attributes like ``node.sval``. This module shows that the JSON emitted
by the native parser can be wrapped in *independent* typed objects that reproduce
pglast's access model, without importing pglast.

This is a feasibility demonstration, not production code: it covers the node
types the engines actually use and the ``isinstance``/attribute protocol. It is
deliberately small. Its purpose is to record that "native emits JSON" does not
force rewriting engines; a shim of this shape can preserve the object protocol.
"""

from __future__ import annotations

import json
from enum import IntEnum
from pathlib import Path

# Node classes the engines touch (from the Phase 01 audit). Keep names equal to
# pglast.ast so engine code that only uses attribute access stays unchanged.
NODE_TYPES = [
    "CreateStmt", "CreateTableAsStmt", "ViewStmt", "CreatePolicyStmt",
    "AlterPolicyStmt", "DropStmt", "AlterTableStmt", "IndexStmt", "GrantStmt",
    "Boolean", "RenameStmt", "CreateFunctionStmt", "RangeVar",
    "CreateSchemaStmt", "VariableSetStmt", "ObjectWithArgs", "Node",
    "CreateTrigStmt", "AccessPriv", "UpdateStmt", "TypeName", "TruncateStmt",
    "TransactionStmt", "DeleteStmt", "CreateSeqStmt", "CreateExtensionStmt",
    "CreateEnumStmt", "WithClause", "VacuumStmt", "TypeCast", "SelectStmt",
    "RoleSpec", "ReindexStmt", "RefreshMatViewStmt", "LockStmt", "InsertStmt",
    "GrantRoleStmt", "ColumnDef", "Constraint", "String",
]

# Typed (non-oneof) message fields are inlined in libpg_query's JSON: a
# ``RangeVar relation = 1`` field appears as ``"relation": {...}`` with no
# ``"RangeVar"`` wrapper. To tag those objects we need a field-name -> class
# map. Rather than hard-code it, we read the authoritative schema that ships
# with libpg_query: protobuf/pg_query.proto. This is a permissively-licensed
# interface file, and parsing it is exactly the "work from the schema" the
# task requires.
_PROTO_PATH = (
    Path(__file__).resolve().parent.parent
    / "native" / "libpg_query" / "protobuf" / "pg_query.proto"
)


class Node:
    """Base node, mirroring ``pglast.ast.Node`` access semantics for our subset."""

    __slots__ = ("_fields",)

    def __init__(self, **fields):
        self._fields = fields

    def __getattr__(self, name):
        try:
            return self._fields[name]
        except KeyError:
            raise AttributeError(name) from None

    def __repr__(self):
        return f"<{type(self).__name__}>"


def _load_field_map(proto_path):
    """Return ``(field_map, enum_map)`` from pg_query.proto.

    ``field_map`` maps ``json_field_name -> message_type`` for inlined typed
    fields. ``enum_map`` maps ``EnumName -> {VALUE_NAME: number}`` so the adapter
    can rebuild the Python enums pglast exposes (e.g. ``ObjectType``).
    """
    import re

    field_line = re.compile(
        r'^\s*(?P<type>[A-Z][A-Za-z]+)\s+(?P<field>[a-z_][a-z0-9_]*)\s*=\s*\d+'
        r'(?:\s*\[json_name="(?P<json>[A-Za-z]+)"\])?;'
    )
    enum_start = re.compile(r"^enum\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(\{)?\s*$")
    enum_value = re.compile(r"^\s*(?P<name>[A-Z][A-Z0-9_]*)\s*=\s*(?P<num>\d+);")
    field_map = {}
    enum_map = {}
    try:
        text = proto_path.read_text(encoding="utf-8")
    except OSError:
        return field_map, enum_map

    current_enum = None
    for raw in text.splitlines():
        if current_enum is not None:
            if raw.strip() == "}":
                current_enum = None
                continue
            match = enum_value.match(raw)
            if match:
                enum_map[current_enum][match.group("name")] = int(match.group("num"))
            continue
        start = enum_start.match(raw)
        if start:
            current_enum = start.group("name")
            enum_map[current_enum] = {}
            continue
        field = field_line.match(raw)
        if field:
            json_name = field.group("json") or field.group("field")
            field_map[json_name] = field.group("type")
    return field_map, enum_map


def _make_class(name):
    return type(name, (Node,), {"__slots__": ()})


# Build one class per node type, exported by name (ast.String, ast.CreateStmt…).
_CLASSES = {name: _make_class(name) for name in NODE_TYPES}


class ASTModule:
    """Namespace object exposing the node classes like ``pglast.ast``."""

    def __init__(self):
        for name, cls in _CLASSES.items():
            setattr(self, name, cls)


AST = ASTModule()

#: ``{json_field_name: message_type}`` read from the shipped proto schema.
_FIELD_MAP, _ENUM_MAP = _load_field_map(_PROTO_PATH)

#: ``{EnumName: IntEnum}`` rebuilt from the proto, mirroring pglast.enums.
_ENUMS = {}
for _enum_name, _members in _ENUM_MAP.items():
    try:
        _ENUMS[_enum_name] = IntEnum(_enum_name, _members)
    except (ValueError, TypeError):
        continue

#: Scalar enum value -> (EnumName, IntEnum). Used to coerce JSON strings.
_ENUM_BY_VALUE = {}
for _enum_name, _enum in _ENUMS.items():
    for _member_name, _member in _enum.__members__.items():
        _ENUM_BY_VALUE.setdefault(_member_name, _member)


def _ensure_class(name):
    """Return the class for ``name``, creating it on demand from the schema."""
    cls = _CLASSES.get(name)
    if cls is None:
        cls = _make_class(name)
        _CLASSES[name] = cls
        setattr(AST, name, cls)
    return cls


def _convert(value):
    if isinstance(value, dict):
        # {"ClassName": {...}} oneof variant
        if len(value) == 1:
            (key, child), = value.items()
            if key[:1].isupper():
                return _ensure_class(key)(**_convert_fields(child))
        # Inline object: tag it, then convert its fields.
        return _convert_fields(value)
    if isinstance(value, list):
        return [_convert(v) for v in value]
    if isinstance(value, str):
        # Enum-typed fields arrive as their member name (e.g. "OBJECT_TABLE").
        member = _ENUM_BY_VALUE.get(value)
        if member is not None:
            return member
    return value


def _convert_fields(fields):
    out = {}
    for key, value in fields.items():
        cls_name = _FIELD_MAP.get(key)
        if cls_name is not None and isinstance(value, dict):
            out[key] = _ensure_class(cls_name)(**_convert_fields(value))
        else:
            out[key] = _convert(value)
    return out


def parse_json_to_ast(json_text: str):
    """Parse libpg_query JSON text into a list of top-level Node objects."""
    document = json.loads(json_text)
    return [
        AST.Node(
            stmt=_convert(stmt["stmt"]),
            stmt_location=stmt.get("stmt_location", -1),
            stmt_len=stmt.get("stmt_len", -1),
        )
        for stmt in document["stmts"]
    ]
