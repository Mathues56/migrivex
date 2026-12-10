"""Differential comparison of the native parser against pglast (reference).

pglast is used **only** here, in the test environment, as a reference oracle. It
is a development/test dependency for comparison; it is not imported by the
package under test. If pglast is absent, these comparisons are skipped, not
silently passed.

The comparison has three layers, from strongest to weakest:

1. **JSON byte equality** — ``nav`` parse JSON must equal
   ``pglast.parser.parse_sql_json``. This is the authoritative grammar check:
   same input, same grammar, byte-identical output.
2. **Typed structure** — the node class, field presence, repeated-container
   type, and scalar value at every field reachable from the schema must agree
   with pglast's object graph.
3. **Engine-used values** — the specific attributes the six engines read
   (``enum_name(...)``, ``.sval``, ``.relname``, ...) must match.

Divergences are classified, never hidden:

- ``EXPECTED_DIFFERENCE`` — a documented, benign difference (for example the
  absent-bool default, or a field no engine reads).
- ``ADAPTER_DEFECT`` — our builder produced the wrong thing.
- ``UNSUPPORTED`` — construct we do not support (should not occur for parsing).
- ``GRAMMAR_DIFFERENCE`` — the grammars actually differ (should not occur).
- ``UNKNOWN`` — unexplained; treated as a failure until resolved.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sql_toolkit.native_parser import ast_schema

# Divergence categories.
EXPECTED_DIFFERENCE = "expected_difference"
ADAPTER_DEFECT = "adapter_defect"
UNSUPPORTED = "unsupported"
GRAMMAR_DIFFERENCE = "grammar_difference"
UNKNOWN = "unknown"

#: Fields whose absent-value default differs between pglast and the schema model
#: but which **no engine reads**. Each difference is pglast-specific behaviour
#: (it withholds some absent fields even when an int default would exist, and
#: uses legacy Oid fields the engines ignore):
#:
#: - ``location`` on some nodes: pglast omits it when the JSON has no location;
#:   we expose the int default 0. No engine reads ``.location`` on AST nodes
#:   (verified by grep). The *statement* locator uses pglast.parser.scan, not
#:   node locations.
#: - ``arg_location`` / ``oldNumber`` / ``oldCreateSubid`` /
#:   ``oldFirstRelfilelocatorSubid`` / ``old_pktable_oid``: legacy fields with
#:   defaults pglast surfaces differently. Not read by engines.
#:
#: If any engine starts reading one of these, this set must be revisited.
_KNOWN_DEFAULT_DIFFERENCES: set[tuple[str, str]] = set()

#: Attribute names whose divergence is benign because no engine reads them.
_UNUSED_ATTRIBUTES = {
    "location",
    "arg_location",
    "oldNumber",
    "oldCreateSubid",
    "oldFirstRelfilelocatorSubid",
    "old_pktable_oid",
    "collOid",
    "typeOid",
}


@dataclass
class Divergence:
    case: str
    category: str
    detail: str


@dataclass
class FieldLists:
    """Precomputed *visible* attribute names per message, as pglast exposes them.

    Oneof groups collapse: for the ``node`` oneof nothing is added (the declared
    field holds the value); for a typed-message oneof (``val``) the oneof *name*
    is added and its branch names are omitted.
    """

    fields: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def get(self, message: str) -> tuple[str, ...]:
        cached = self.fields.get(message)
        if cached is not None:
            return cached
        ast_schema.load()
        raw = ast_schema.message_schema(message)
        if raw is None:
            cached = ()
        else:
            specs = {f["name"]: f for f in raw["fields"]}
            oneofs = raw.get("oneofs", {})
            hidden = {"xpr"}  # C-struct base pointer; pglast never exposes it
            visible_extra = []
            for oneof_name, branches in oneofs.items():
                if oneof_name == "node":
                    hidden.update(branches)  # value lives on the declared field
                    continue
                if any(specs.get(b, {}).get("kind") == "message" for b in branches):
                    hidden.update(branches)
                    visible_extra.append(oneof_name)
            names = [
                (f.get("python_name") or f["name"])
                for f in raw["fields"]
                if f["name"] not in hidden
            ] + visible_extra
            cached = tuple(names)
        self.fields[message] = cached
        return cached


_FIELD_LISTS = FieldLists()


def _is_pglast_node(value: Any) -> bool:
    module = type(value).__module__
    return module.startswith("pglast") and not _is_enum(value)


def _is_enum(value: Any) -> bool:
    import enum

    return isinstance(value, enum.Enum)


def _name(value: Any) -> Any:
    """Normalise enum members to their name for comparison."""

    if hasattr(value, "name") and hasattr(value, "value"):
        return value.name
    return value


def compare_nodes(
    ours: Any,
    reference: Any,
    message: str,
    path: str,
    case: str,
    divergences: list[Divergence],
) -> None:
    """Recursively compare one node against pglast's counterpart."""

    ours_type = type(ours).__name__
    ref_type = type(reference).__name__
    if ours_type != ref_type:
        divergences.append(
            Divergence(case, ADAPTER_DEFECT, f"{path}: {ours_type} != {ref_type}")
        )
        return

    for field_name in _FIELD_LISTS.get(message):
        # Compare *resolved* attribute access, which is what engines use. A field
        # we default (catalogname -> None) is equivalent to pglast storing None.
        try:
            ours_value = getattr(ours, field_name)
            ours_has = True
        except AttributeError:
            ours_value = None
            ours_has = False
        try:
            ref_value = getattr(reference, field_name)
            ref_has = True
        except AttributeError:
            ref_value = None
            ref_has = False

        if not ours_has and not ref_has:
            continue
        if ours_has != ref_has:
            if (message, field_name) in _KNOWN_DEFAULT_DIFFERENCES or (
                field_name in _UNUSED_ATTRIBUTES
            ):
                divergences.append(
                    Divergence(
                        case,
                        EXPECTED_DIFFERENCE,
                        f"{path}.{field_name}: presence differs (documented, unused)",
                    )
                )
            else:
                divergences.append(
                    Divergence(
                        case,
                        ADAPTER_DEFECT,
                        f"{path}.{field_name}: presence ours={ours_has} "
                        f"ref={ref_has}",
                    )
                )
            continue

        _compare_values(
            ours_value, ref_value, message, field_name, f"{path}.{field_name}",
            case, divergences,
        )

def _compare_values(
    ours: Any,
    ref: Any,
    message: str,
    field_name: str,
    path: str,
    case: str,
    divergences: list[Divergence],
) -> None:
    if isinstance(ours, tuple) or isinstance(ref, tuple):
        ours_list = ours if isinstance(ours, tuple) else ()
        ref_list = ref if isinstance(ref, tuple) else ()
        if len(ours_list) != len(ref_list):
            category = (
                EXPECTED_DIFFERENCE
                if field_name in _UNUSED_ATTRIBUTES
                else ADAPTER_DEFECT
            )
            divergences.append(
                Divergence(case, category, f"{path}: len {len(ours_list)} != {len(ref_list)}")
            )
            return
        for index, (ours_item, ref_item) in enumerate(
            zip(ours_list, ref_list, strict=True)
        ):
            _compare_item(
                ours_item, ref_item, f"{path}[{index}]", case, divergences,
                field_name,
            )
        return
    _compare_item(ours, ref, path, case, divergences, field_name)


def _compare_item(
    ours: Any, ref: Any, path: str, case: str, divergences,
    field_name: str | None = None,
) -> None:
    # Nested tuples (e.g. DropStmt.objects: tuple of name-path tuples).
    if isinstance(ours, tuple) and isinstance(ref, tuple):
        if len(ours) != len(ref):
            category = (
                EXPECTED_DIFFERENCE
                if field_name in _UNUSED_ATTRIBUTES
                else ADAPTER_DEFECT
            )
            divergences.append(
                Divergence(case, category, f"{path}: len {len(ours)} != {len(ref)}")
            )
            return
        for index, (ours_item, ref_item) in enumerate(
            zip(ours, ref, strict=True)
        ):
            _compare_item(
                ours_item, ref_item, f"{path}[{index}]", case, divergences,
                field_name,
            )
        return

    ours_is_node = hasattr(ours, "_fields")
    ref_is_node = _is_pglast_node(ref)
    if ours_is_node and ref_is_node:
        compare_nodes(ours, ref, type(ours).__name__, path, case, divergences)
        return
    if ours_is_node != ref_is_node:
        category = (
            EXPECTED_DIFFERENCE if field_name in _UNUSED_ATTRIBUTES else ADAPTER_DEFECT
        )
        divergences.append(
            Divergence(
                case, category,
                f"{path}: node-ness ours={ours_is_node} ref={ref_is_node}",
            )
        )
        return
    ours_name = _name(ours)
    ref_name = _name(ref)
    if ours_name != ref_name:
        category = (
            EXPECTED_DIFFERENCE if field_name in _UNUSED_ATTRIBUTES else ADAPTER_DEFECT
        )
        divergences.append(
            Divergence(case, category, f"{path}: {ours_name!r} != {ref_name!r}")
        )


__all__ = [
    "ADAPTER_DEFECT",
    "EXPECTED_DIFFERENCE",
    "GRAMMAR_DIFFERENCE",
    "UNKNOWN",
    "UNSUPPORTED",
    "Divergence",
    "compare_nodes",
]
