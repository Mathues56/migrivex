"""Generate the native-parser schema descriptor from libpg_query's proto.

This script is a *development tool*: it converts the permissively-licensed
Protobuf interface definition shipped with libpg_query (``pg_query.proto``,
BSD-3-Clause / PostgreSQL License, part of libpg_query) into a compact JSON
descriptor that the runtime package reads.

Design notes
------------
- We do not vendor ``pg_query.proto`` into the installed package (AGENTS.md:
  "do not vendor third-party code into the package"). Instead we ship a
  *derived descriptor* and record the exact source revision and hashes in
  ``docs/native-parser/LICENSE_PROVENANCE.md`` and the ``source`` block written
  into the generated file.
- Names follow pglast's observable contract, verified empirically in Phase 02:
  attribute name is the field's ``json_name``; ``oneof`` groups collapse onto
  their field (no wrapper class); repeated/message/string absent -> ``None``.
- Enum *integer values* are intentionally NOT reproduced. Phase 02 verified the
  engines use ``.name`` only. See ``docs/native-parser/AST_CONTRACT.md``.

Usage::

    python -m sql_toolkit.native_parser.tools.generate_schema \
        --proto path/to/pg_query.proto --out ast_schema.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import keyword
import re
import sys
from pathlib import Path

#: Scalar protobuf types -> (python category, default when absent).
#: ``uint`` is separate from ``int`` because pglast withholds absent Oid (uint)
#: fields entirely, while it exposes absent int32 fields as 0.
SCALAR_DEFAULTS = {
    "int32": ("int", 0),
    "int64": ("int", 0),
    "sint32": ("int", 0),
    "sint64": ("int", 0),
    "fixed32": ("int", 0),
    "fixed64": ("int", 0),
    "uint32": ("uint", 0),
    "uint64": ("uint", 0),
    "bool": ("bool", False),
    "float": ("float", 0.0),
    "double": ("float", 0.0),
    "string": ("str", None),
    "bytes": ("bytes", None),
}

_HEADER = re.compile(
    r"^(?P<kind>message|enum|oneof)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*\{?\s*$"
)
_FIELD = re.compile(
    r"^(?P<repeated>repeated\s+)?"
    r"(?P<type>[A-Za-z_][A-Za-z0-9_.]*)"
    r"\s+(?P<name>[a-z_][A-Za-z0-9_]*)"
    r"\s*=\s*(?P<number>\d+)"
    r"(?:\s*\[json_name=\"(?P<json>[^\"]+)\"\])?"
    r"\s*;"
)
_ENUM_VALUE = re.compile(r"^(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?P<number>-?\d+)\s*;")


def _strip_comment(line: str) -> str:
    """Remove ``//`` and single-line ``/* */`` comments from a proto line."""
    line = re.sub(r"/\*.*?\*/", "", line)
    return line.split("//", 1)[0]


def parse_proto(text: str) -> dict:
    """Parse the proto3 subset libpg_query uses into a descriptor."""

    messages: dict[str, dict] = {}
    enums: dict[str, list[str]] = {}
    enum_values: dict[str, dict[str, int]] = {}

    # Stack of ("message", name) / ("enum", name) / ("oneof", name).
    stack: list[tuple[str, str]] = []

    for raw_line in text.splitlines():
        line = _strip_comment(raw_line).strip()
        if not line:
            continue

        header = _HEADER.match(line)
        if header:
            kind, name = header.group("kind"), header.group("name")
            stack.append((kind, name))
            if kind == "message":
                messages[name] = {"fields": [], "oneofs": {}}
            elif kind == "enum":
                enums[name] = []
                enum_values[name] = {}
            elif kind == "oneof":
                owner = _nearest_message(stack) if stack else None
                if owner:
                    messages[owner]["oneofs"][name] = []
            continue

        if line == "}":
            if stack:
                stack.pop()
            continue

        if not stack:
            continue

        top_kind, top_name = stack[-1]

        if top_kind == "enum":
            match = _ENUM_VALUE.match(line)
            if match:
                enums[top_name].append(match.group("name"))
                enum_values[top_name][match.group("name")] = int(match.group("number"))
            continue

        field_match = _FIELD.match(line)
        if field_match:
            message_name = _nearest_message(stack)
            if message_name is None:
                continue
            entry = {
                "name": field_match.group("json") or field_match.group("name"),
                "proto_name": field_match.group("name"),
                "number": int(field_match.group("number")),
                "repeated": bool(field_match.group("repeated")),
            }
            # pglast renames a field whose json_name is a Python *keyword*
            # (``def`` -> ``def_``) so it can be an attribute. Builtins such as
            # ``object``/``all``/``type``/``format`` are NOT renamed.
            if keyword.iskeyword(entry["name"]):
                entry["python_name"] = entry["name"] + "_"
            field_type = field_match.group("type")
            if field_type in SCALAR_DEFAULTS:
                category, default = SCALAR_DEFAULTS[field_type]
                entry.update(kind="scalar", category=category, default=default)
            else:
                # Message or enum; resolved in the post-pass.
                entry.update(kind="message", message=field_type, default=None)
            messages[message_name]["fields"].append(entry)

            if top_kind == "oneof":
                messages[message_name]["oneofs"][top_name].append(entry["name"])

    # Post-pass: enum references may be declared after the field that uses them.
    for message in messages.values():
        for field in message["fields"]:
            if field["kind"] == "message" and field["message"] in enums:
                field["kind"] = "enum"
                field["enum"] = field["message"]
                del field["message"]
                field["default"] = 0

    return {"messages": messages, "enums": enums, "enum_values": enum_values}


def _nearest_message(stack: list[tuple[str, str]]) -> str | None:
    for kind, name in reversed(stack):
        if kind == "message":
            return name
    return None


#: Fields that are PostgreSQL ``char`` (single byte) values, not ordinary
#: strings. pglast represents an absent one as ``'\x00'`` rather than ``None``.
#: The proto declares these as ``string``, so the distinction cannot be derived
#: from the schema alone; it was determined empirically in Phase 02 by comparing
#: against pglast over the differential corpus (see PHASE_02_REPORT.md).
#: Only ``str``-category fields can appear here.
CHAR_FIELDS = {
    ("ColumnDef", "storage"),
    ("ColumnDef", "identity"),
    ("ColumnDef", "generated"),
    ("Constraint", "fk_matchtype"),
    ("Constraint", "fk_upd_action"),
    ("Constraint", "fk_del_action"),
    ("Constraint", "generated_when"),
}


def _annotate_char_fields(messages: dict) -> None:
    for (message, field_name) in CHAR_FIELDS:
        message_fields = messages.get(message, {}).get("fields", [])
        for entry in message_fields:
            if entry["name"] == field_name and entry["kind"] == "scalar" \
                    and entry.get("category") == "str":
                entry["char"] = True


def build_descriptor(proto_path: Path, version: str) -> dict:
    raw = proto_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    parsed = parse_proto(raw.decode("utf-8"))
    _annotate_char_fields(parsed["messages"])
    return {
        "schema_version": 1,
        "source": {
            "file": proto_path.name,
            "sha256": digest,
            "libpg_query_version": version,
        },
        "messages": parsed["messages"],
        "enums": parsed["enums"],
        "enum_values": parsed["enum_values"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proto", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--version", default="17-6.2.5")
    args = parser.parse_args(argv)

    descriptor = build_descriptor(args.proto, args.version)
    args.out.write_text(
        json.dumps(descriptor, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"wrote {args.out} : {len(descriptor['messages'])} messages, "
        f"{len(descriptor['enums'])} enums, sha256={descriptor['source']['sha256'][:16]}..."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
