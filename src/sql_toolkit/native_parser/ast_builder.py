"""Build the typed node tree from libpg_query's JSON.

Conversion rules (verified against pglast in Phase 02; see AST_CONTRACT.md):

- ``{"ClassName": {...}}`` is a class-tagged node. In ``oneof`` groups the
  wrapper is **not** retained: for a field whose declared type is ``Node`` (the
  ``node`` oneof) the inlined variant is exactly ``{"ClassName": {...}}``, so we
  build that class directly and bind it to the field. This reproduces pglast,
  where ``raw.stmt`` is a ``CreateStmt`` and ``A_Const.val`` is a ``String``.
- A single-key dictionary whose key is a known *message* type is that message.
  Single-key dicts with scalar keys are ordinary field containers.
- Repeated fields become **tuples** when present (pglast uses tuples) and
  ``None`` when absent.
- Enum fields (declared ``kind == "enum"``) are converted from their JSON name
  to an ``IntEnum`` member.
- Unknown message types become dynamic subclasses, so drift is visible.

Limits: depth and node count are enforced during the walk; output size was
checked before this runs.
"""

from __future__ import annotations

from typing import Any

from . import ast_enums, ast_schema
from .native_errors import NativeDepthLimitError, NativeNodeLimitError


class _Builder:
    def __init__(self, max_depth: int, max_nodes: int, source: str | None = None):
        self._max_depth = max_depth
        self._max_nodes = max_nodes
        self._nodes = 0
        self._source = source
        self._byte_to_char = None
        if source is not None:
            from .source_locations import byte_to_char_map

            self._byte_to_char = byte_to_char_map(source)

    # -- public ----------------------------------------------------------
    def build_statement_list(self, document: dict[str, Any]) -> tuple:
        raw_stmts = document.get("stmts") or []
        raw_stmt_class = ast_schema.get_class("RawStmt")
        result = []
        for entry in raw_stmts:
            fields: dict[str, Any] = {}
            stmt_json = entry.get("stmt")
            if stmt_json is not None:
                fields["stmt"] = self._convert(stmt_json, 1)
            for key in ("stmt_location", "stmt_len"):
                if key in entry:
                    fields[key] = entry[key]
            # RawStmt offsets from libpg_query are UTF-8 byte offsets. Migrivex's
            # SourceLocator documents stmt_location as a *character* offset
            # (AGENTS.md invariant), which is also what pglast exposes. Convert.
            if (
                self._byte_to_char is not None
                and "stmt_location" in fields
                and fields["stmt_location"] >= 0
            ):
                location = fields["stmt_location"]
                start_char = self._char_at(location)
                end_char = self._char_at(location + fields.get("stmt_len", 0))
                fields["stmt_location"] = start_char
                fields["stmt_len"] = end_char - start_char
            result.append(raw_stmt_class(fields))
        return tuple(result)

    def _char_at(self, byte_offset: int) -> int:
        if self._byte_to_char is None:
            raise RuntimeError("character map not initialised")
        if byte_offset <= 0:
            return 0
        if byte_offset >= len(self._byte_to_char):
            return self._byte_to_char[-1]
        return self._byte_to_char[byte_offset]

    # -- internals -------------------------------------------------------
    def _tick(self) -> None:
        self._nodes += 1
        if self._nodes > self._max_nodes:
            raise NativeNodeLimitError(
                f"AST exceeded node limit of {self._max_nodes}"
            )

    def _convert(self, value: Any, depth: int) -> Any:
        if depth > self._max_depth:
            raise NativeDepthLimitError(
                f"AST exceeded depth limit of {self._max_depth}"
            )
        if isinstance(value, dict):
            # An empty object in a Node position denotes "no node" (for example
            # ``distinctClause: [{}]`` for a bare DISTINCT). pglast yields None.
            if not value:
                return None
            return self._convert_object(value, depth)
        if isinstance(value, list):
            return tuple(self._convert(item, depth + 1) for item in value)
        return value

    def _convert_object(self, value: dict[str, Any], depth: int) -> Any:
        # A class-tagged node: exactly one key, and it names a known message or
        # looks like a node type (capitalised).
        if len(value) == 1:
            (key, child), = value.items()
            if key == "List" and isinstance(child, dict):
                # libpg_query wraps many node lists in an explicit ``List`` node;
                # pglast unwraps every one into a tuple of its items.
                return tuple(
                    self._convert(item, depth + 1)
                    for item in child.get("items") or []
                )
            if _is_class_tag(key) and isinstance(child, dict):
                return self._instance(key, child, depth)
        return self._convert_fields(value, depth)

    def _instance(self, message_name: str, fields_json: dict, depth: int):
        self._tick()
        schema = ast_schema.message_schema(message_name)
        cls = ast_schema.get_class(message_name)
        fields: dict[str, Any] = {}
        if schema is not None:
            specs = {field["name"]: field for field in schema["fields"]}
            # For a *message* oneof (``val``), pglast exposes the oneof name as a
            # single attribute holding the selected branch, and hides the branch
            # names. Map branch name -> oneof name for that case.
            message_oneof = self._message_oneof_map(schema)
        else:
            specs = {}
            message_oneof = {}

        for key, child in fields_json.items():
            if key == "ancestors":
                # libpg_query JSON never emits this; ignore defensively.
                continue
            spec = specs.get(key)
            converted = self._convert_field(child, spec, depth)
            # If this key is a typed-message oneof branch, store under the oneof
            # name instead of the branch name.
            target = message_oneof.get(key)
            if target is not None and spec is not None and spec["kind"] == "message":
                fields[target] = converted
            else:
                # Store under the pglast attribute name (``def`` -> ``def_``).
                attr = (spec or {}).get("python_name") or key
                fields[attr] = converted
        return cls(fields)

    @staticmethod
    def _message_oneof_map(schema: dict) -> dict[str, str]:
        """Map ``branch_name -> oneof_name`` for typed-message oneofs (``val``).

        The ``node`` oneof is *not* included: it collapses onto the declared
        field itself (handled by the caller), not onto a new attribute.
        """

        specs = {field["name"]: field for field in schema["fields"]}
        mapping: dict[str, str] = {}
        for oneof_name, branches in schema.get("oneofs", {}).items():
            if oneof_name == "node":
                continue
            for branch in branches:
                spec = specs.get(branch)
                if spec is not None and spec["kind"] == "message":
                    mapping[branch] = oneof_name
        return mapping

    def _convert_fields(self, value: dict[str, Any], depth: int) -> dict[str, Any]:
        # Inline (untagged) container: convert values, keeping keys.
        return {
            key: self._convert(child, depth + 1) for key, child in value.items()
        }

    def _convert_field(self, child: Any, spec: dict | None, depth: int) -> Any:
        if spec is None:
            return self._convert(child, depth + 1)

        if spec["repeated"]:
            if not isinstance(child, list):
                return self._convert(child, depth + 1)
            converted = []
            for item in child:
                # A repeated ``Node`` may carry a ``{"List": {...}}`` element
                # (e.g. DropStmt.objects) that pglast unwraps to a tuple.
                if isinstance(item, dict) and len(item) == 1:
                    (inner_key, inner_value), = item.items()
                    if inner_key == "List" and isinstance(inner_value, dict):
                        converted.append(
                            tuple(
                                self._convert(entry, depth + 1)
                                for entry in inner_value.get("items") or []
                            )
                        )
                        continue
                converted.append(self._convert(item, depth + 1))
            return tuple(converted)

        kind = spec["kind"]
        if kind == "enum":
            if isinstance(child, str):
                return ast_enums.enum_lookup(child)
            return child

        if kind == "message":
            if isinstance(child, dict):
                # A ``Node``-typed field receives a class-tagged object
                # (``{"SelectStmt": {...}}``); build the tagged class, not the
                # abstract ``Node``. A typed message field receives an inline
                # object and is built as that message.
                if len(child) == 1:
                    (inner_key, inner_value), = child.items()
                    if _is_class_tag(inner_key) and isinstance(inner_value, dict):
                        # pglast unwraps a ``List`` node into a tuple of its
                        # items (e.g. AlterTableCmd.def, GrantStmt.objects).
                        if inner_key == "List":
                            items = inner_value.get("items") or []
                            return tuple(
                                self._convert(item, depth + 1)
                                for item in items
                            )
                        return self._instance(inner_key, inner_value, depth + 1)
                return self._instance(spec["message"], child, depth + 1)
            return child

        # scalar
        return self._convert(child, depth + 1)


def _is_class_tag(key: str) -> bool:
    """A lone capitalised key that names a known message is a class tag.

    All node variants in libpg_query's JSON are message types present in the
    schema, so this test is exact rather than heuristic. An unknown capitalised
    key would mean schema/grammar drift; it is left as an ordinary container so
    the raw data survives, and the differential tests surface it.
    """

    return bool(key) and key[0].isupper() and ast_schema.has_message(key)


def build(
    document: dict[str, Any], *, max_depth: int, max_nodes: int,
    source: str | None = None,
) -> tuple:
    return _Builder(max_depth, max_nodes, source).build_statement_list(document)


__all__ = ["build"]
