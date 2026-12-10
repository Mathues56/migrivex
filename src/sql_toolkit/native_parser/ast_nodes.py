"""Typed AST node base classes.

This is an independent implementation of the *contract* the six engines use; it
is not a copy of pglast. The behaviour matches pglast as verified empirically in
Phase 02 (see ``docs/native-parser/AST_CONTRACT.md``):

- Nodes expose their fields as attributes named by the proto ``json_name``.
- A field that is absent from the JSON and has a scalar default (``bool`` ->
  ``False``, ``int`` -> ``0``, enum -> its zero member) returns that default.
- A field that is absent and has no meaningful default (message, repeated,
  string) raises ``AttributeError`` — matching pglast, which only sets an
  attribute when the value is present.
- ``oneof`` groups collapse onto their single field name (``stmt``, ``val``):
  there is no wrapper class such as ``Node``.

Nodes also expose ``ancestors`` (empty tuple), which pglast provides; the
engines do not rely on it but comparative tests reference the attribute set.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, ClassVar

#: Marker for "field not present in this node".
_MISSING = object()


def _alias(schema: dict, field_name: str) -> str | None:
    spec = schema.get("fields", {}).get(field_name)
    if spec is None:
        return None
    return spec.python_name or spec.name


class Node:
    """Base class for every typed AST node."""

    __slots__ = ("_fields",)

    #: Class-level schema entry, set by ``ast_schema`` when the class is built.
    #: ``{"fields": {name: FieldSpec}, "class_name": str,
    #:    "oneofs": {oneof_name: [field, ...]}}``.
    _schema: ClassVar[dict[str, Any]] = {}

    def __init__(self, fields: dict[str, Any]):
        object.__setattr__(self, "_fields", fields)

    # -- attribute protocol ---------------------------------------------
    def __getattr__(self, name: str) -> Any:
        # Called only when normal lookup fails.
        fields = self._fields
        if name in fields:
            return fields[name]

        schema = self._schema
        spec = schema.get("fields", {}).get(name)
        if spec is not None and spec.python_name and spec.python_name != name:
            # pglast exposes a keyword field only under its ``name_`` alias
            # (``def_``). The raw json_name (``def``) is not an attribute.
            raise AttributeError(name)
        if spec is None:
            # pglast exposes a Python-keyword field under ``name_`` (``def_``).
            spec = schema.get("fields_by_attr", {}).get(name)
        if spec is None:
            # A typed-message oneof exposes the *oneof name* as an attribute
            # (``A_Const.val``), not its branch names. If ``name`` is a typed
            # oneof whose branches are known, return None when none is set.
            if name in schema.get("typed_oneofs", {}):
                return None
            # Not a declared field of this message: pglast raises here too.
            raise AttributeError(name)

        # A member of a oneof group that is *not* the selected branch is not
        # exposed at all (pglast collapses the union onto the selected field and
        # hides the others). If any sibling of this field is present, this field
        # is an unselected branch.
        for oneof_fields in schema.get("oneofs", {}).values():
            if name in oneof_fields and any(
                sibling in fields or _alias(schema, sibling) in fields
                for sibling in oneof_fields
            ):
                raise AttributeError(name)

        # A typed-message oneof branch is never exposed by its branch name; the
        # selected value lives on the oneof name (``A_Const.val``, not
        # ``A_Const.boolval``).
        for branches in schema.get("typed_oneofs", {}).values():
            if name in branches:
                raise AttributeError(name)

        # Declared but absent. pglast's rule (verified in Phase 02):
        #   bool  -> False
        #   enum  -> zero member
        #   int   -> 0
        #   uint (Oid) -> AttributeError  (not surfaced)
        #   str/message/repeated -> None  (char fields -> '\x00')
        if spec.kind == "scalar" and spec.category == "uint":
            raise AttributeError(name)
        if spec.kind == "scalar" and spec.category == "str" and spec.char:
            return "\x00"
        return spec.default

    def __setattr__(self, name: str, value: Any) -> None:
        if name == "_fields":
            object.__setattr__(self, name, value)
            return
        # Immutable-after-build: nodes are values.
        raise AttributeError(f"{type(self).__name__} is immutable")

    # -- convenience ----------------------------------------------------
    @property
    def ancestors(self) -> tuple:
        # pglast always exposes an (empty) ancestors tuple on nodes.
        return ()

    def __iter__(self) -> Iterator[Any]:
        # Engines iterate some repeated fields; but a node itself is not a
        # sequence. Iterating a node is a programming error.
        raise TypeError(f"{type(self).__name__} is not iterable")

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Node)
            and type(self) is type(other)
            and self._fields == other._fields
        )

    def __hash__(self) -> int:
        return hash((type(self).__name__, tuple(sorted(self._fields))))

    def __repr__(self) -> str:
        class_name = type(self).__name__
        pieces = []
        for key, value in self._fields.items():
            pieces.append(f"{key}={value!r}")
        inner = " ".join(pieces)
        return f"<{class_name} {inner}>" if inner else f"<{class_name}>"

    # -- introspection --------------------------------------------------
    def field_items(self):
        return self._fields.items()


class RawStmt(Node):
    """A single parsed statement, mirroring pglast's ``RawStmt``.

    pglast returns a tuple of ``RawStmt`` objects from ``parse_sql``. Our
    builder produces the same shape.
    """

    __slots__ = ()


__all__ = ["Node", "RawStmt"]
