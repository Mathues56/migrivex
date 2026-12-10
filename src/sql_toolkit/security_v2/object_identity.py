"""Conservative structural object identities."""

import json

from ..parser_backend import ast


def identifier_parts(nodes):
    if not nodes or not all(
        isinstance(node, ast.String) and node.sval
        for node in nodes
    ):
        return None

    return tuple(node.sval for node in nodes)


def qualified_identity(nodes):
    parts = identifier_parts(nodes)

    if parts is None or len(parts) != 2:
        return None

    return parts


def type_identity(node):
    if not isinstance(node, ast.TypeName):
        return None

    if node.pct_type or node.setof:
        return None

    parts = identifier_parts(node.names)

    if parts is None or len(parts) != 2:
        return None

    if parts[0] != "pg_catalog":
        return None

    # Array dimensions are not overload identities.
    # Array signatures remain outside this subset.
    if node.arrayBounds:
        return None

    return json.dumps(
        parts,
        ensure_ascii=True,
        separators=(",", ":"),
    )


def function_signature(parameters):
    signature = []

    for parameter in parameters or ():
        if not isinstance(
            parameter, ast.FunctionParameter
        ):
            return None

        mode = getattr(parameter.mode, "name", None)

        if mode not in {
            "FUNC_PARAM_IN",
            "FUNC_PARAM_DEFAULT",
        }:
            return None

        identity = type_identity(parameter.argType)

        if identity is None:
            return None

        signature.append(identity)

    return tuple(signature)


def referenced_signature(node):
    if not isinstance(node, ast.ObjectWithArgs):
        return None

    if node.args_unspecified:
        return None

    signature = []

    for argument in node.objargs or ():
        identity = type_identity(argument)

        if identity is None:
            return None

        signature.append(identity)

    return tuple(signature)
