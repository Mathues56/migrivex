"""Conservative classification of PostgreSQL expressions."""

from dataclasses import dataclass


from .rls import ExpressionKind
from ..parser_backend import ast


@dataclass(frozen=True, slots=True)
class ExpressionSummary:
    kind: ExpressionKind
    node_type: str | None
    classified: bool
    evaluated: bool = False


def classify_expression(node):
    """Classify literal AST nodes without executing expressions."""

    if node is None:
        return ExpressionSummary(
            kind=ExpressionKind.ABSENT,
            node_type=None,
            classified=True,
        )

    node_type = type(node).__name__

    if isinstance(node, ast.A_Const):
        if node.isnull:
            return ExpressionSummary(
                kind=ExpressionKind.CONSTANT_NULL,
                node_type=node_type,
                classified=True,
            )

        if isinstance(node.val, ast.Boolean):
            kind = (
                ExpressionKind.CONSTANT_TRUE
                if node.val.boolval
                else ExpressionKind.CONSTANT_FALSE
            )

            return ExpressionSummary(
                kind=kind,
                node_type=node_type,
                classified=True,
            )

    return ExpressionSummary(
        kind=ExpressionKind.UNCLASSIFIED,
        node_type=node_type,
        classified=False,
    )
