# Native Parser — AST Contract

This document states exactly what the typed AST promises, with the evidence
behind each claim. It is the reference the six engines would code against if they
were migrated. `parser_contract.py` encodes these as machine-checkable booleans.

## Field naming

| Rule | Evidence |
| --- | --- |
| Attribute name = the proto field's `json_name` | `docs/native-parser/DIFFERENTIAL_RESULTS.json`; 487/487 valid corpus cases structurally matched |
| A Python **keyword** field is suffixed `_` (`def` → `def_`) | `test_native_parser_ast.test_keyword_attribute`; proto-verified |
| Builtins (`object`, `all`, `type`, `format`) are **not** renamed | `CommentStmt.object`, `SelectStmt.all` verified against pglast |

The raw keyword name (`def`) raises `AttributeError`, matching pglast.

## oneof handling

libpg_query's protobuf has exactly two `oneof` groups:

1. **`Node.node`** — the union of every node type. A field declared as `Node`
   holds a class-tagged object (`{"CreateStmt": {...}}`). We build that concrete
   class and bind it to the field. `SelectStmt`'s `whereClause` is an `A_Expr`,
   not a `Node` wrapper.
2. **`A_Const.val`** — a typed-message union. We expose it as the attribute
   **`val`** holding the selected inner node (`Integer`, `Boolean`, `String`,
   …). The branch names (`ival`, `boolval`, `sval`, …) are **not** exposed;
   reading them raises `AttributeError`, as in pglast.

Evidence: `test_native_parser_ast.test_oneof_collapses`,
`test_native_parser_differential` (0 unresolved).

## Repeated fields and List unwrapping

| Situation | Result |
| --- | --- |
| Repeated field present | `tuple` of items |
| Repeated field absent | `None` |
| A `{"List": {"items": [...]}}` in a `Node` position | unwrapped to `tuple` of items |
| A `List` element that is itself a `List` (e.g. `DropStmt.objects`) | nested `tuple` |
| An empty `{}` in a `Node` position (bare `DISTINCT`, constant `ORDER BY`) | `None` |

Evidence: `DropStmt.objects` → tuple of name-path tuples; `distinctClause:
[{}]` → `(None,)`; `AlterTableCmd.def_` → tuple of `DefElem`.

## Absent-field defaults

pglast sets an attribute when the value is present and applies defaults
otherwise. We reproduce the observable rule:

| Declared type | Absent value |
| --- | --- |
| `bool` | `False` |
| `int32`/`int64` | `0` |
| enum | the zero member (e.g. `ONCOMMIT_NOOP`) |
| `string` (ordinary) | `None` |
| `string` used as PostgreSQL `char` | `'\x00'` |
| message | `None` |
| repeated | `None` |
| `uint32`/`uint64` (Oid) | **`AttributeError`** (not surfaced) |

Char-typed fields are a fixed, generated set (`CHAR_FIELDS` in the generator):
`ColumnDef.storage/identity/generated`,
`Constraint.fk_matchtype/fk_upd_action/fk_del_action/generated_when`. The proto
declares them as `string`, so the distinction is recorded as a reviewed
annotation, not guessed at runtime.

Fields that an engine never reads may differ from pglast in edge defaults (for
example `location` on nodes with no location, or legacy `oldNumber`). These are
listed in `tests/native_parser_differential.py::_UNUSED_ATTRIBUTES` and are
classified `EXPECTED_DIFFERENCE`, never silently ignored. If an engine starts
reading one, that set must change and the differential test will surface it.

## Enums

- Enum fields are `IntEnum` members, so `stmt.removeType.name == "OBJECT_TABLE"`
  and `isinstance(...)` work.
- **Member names match pglast.** The proto `*_UNDEFINED` sentinel is dropped, so
  the first real member is the zero member (matching pglast's `auto()`).
- **Integer values do NOT match pglast for some enums.** pglast numbers members
  densely; the proto numbers differ for 9 enums (e.g. `AlterTableType`), and a
  few pglast enums use C names absent from the proto. Reproducing pglast's exact
  integers would mean copying pglast's tables, which the licensing rules forbid.
  This is acceptable *today* because Phase 02 verified that **no engine reads an
  enum integer** — only `.name`, `isinstance`, and string comparison via
  `enum_name(...)`. `parser_contract.py` records
  `enum_integer_values_match_pglast = False` so this cannot be forgotten.

## Unknown nodes and schema evolution

- A JSON node whose type is not in the schema is built as a dynamic class with no
  declared fields; the raw keys are still converted so no data is lost.
- An enum value absent from the schema surfaces as `_UnknownEnum.UNKNOWN`.
- `tools/generate_schema.py` regenerates the descriptor from a new
  `pg_query.proto`; `ast_schema.json` records the source hash, and
  `native_loader` refuses a library whose grammar version does not match.

## What is NOT part of the contract

- Node locations (`location` attribute) are not guaranteed identical to pglast
  for nodes where pglast withholds the field. Engines use `SourceLocator`, not
  node locations.
- Deparse, comments, and PL/pgSQL parsing are `UNSUPPORTED`.
- The contract does **not** claim memory safety or thread safety.

## Node identity

Nodes implement value equality (`==` compares class and fields) and are
immutable after construction. Repeated fields are tuples, so a node is hashable
when its fields are. This supports structural identity checks without pglast.
