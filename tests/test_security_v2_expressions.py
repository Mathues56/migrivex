"""Conservative AST expression classification tests."""

import unittest

from pglast import parse_sql

from sql_toolkit.security_v2.expressions import (
    classify_expression,
)
from sql_toolkit.security_v2.rls import ExpressionKind


def expression(source):
    statement = parse_sql(
        "SELECT " + source + ";"
    )[0].stmt

    return statement.targetList[0].val


class ExpressionTests(unittest.TestCase):

    def test_absent_expression(self):
        result = classify_expression(None)

        self.assertEqual(
            result.kind,
            ExpressionKind.ABSENT,
        )

        self.assertTrue(result.classified)
        self.assertIsNone(result.node_type)

    def test_true_literal(self):
        result = classify_expression(
            expression("TRUE")
        )

        self.assertEqual(
            result.kind,
            ExpressionKind.CONSTANT_TRUE,
        )

        self.assertTrue(result.classified)

    def test_false_literal(self):
        result = classify_expression(
            expression("FALSE")
        )

        self.assertEqual(
            result.kind,
            ExpressionKind.CONSTANT_FALSE,
        )

    def test_null_literal(self):
        result = classify_expression(
            expression("NULL")
        )

        self.assertEqual(
            result.kind,
            ExpressionKind.CONSTANT_NULL,
        )

    def test_string_is_not_boolean(self):
        result = classify_expression(
            expression("'true'")
        )

        self.assertEqual(
            result.kind,
            ExpressionKind.UNCLASSIFIED,
        )

    def test_integer_is_not_boolean(self):
        result = classify_expression(
            expression("1")
        )

        self.assertEqual(
            result.kind,
            ExpressionKind.UNCLASSIFIED,
        )

    def test_column_reference_is_unknown(self):
        result = classify_expression(
            expression("organization_id")
        )

        self.assertFalse(result.classified)

    def test_comparison_is_not_evaluated(self):
        result = classify_expression(
            expression("id = 1")
        )

        self.assertEqual(
            result.kind,
            ExpressionKind.UNCLASSIFIED,
        )

    def test_function_is_not_evaluated(self):
        result = classify_expression(
            expression("auth.uid()")
        )

        self.assertFalse(result.classified)
        self.assertFalse(result.evaluated)

    def test_cast_is_not_evaluated(self):
        result = classify_expression(
            expression("'true'::boolean")
        )

        self.assertFalse(result.classified)

    def test_subquery_is_not_evaluated(self):
        result = classify_expression(
            expression("(SELECT TRUE)")
        )

        self.assertFalse(result.classified)
        self.assertFalse(result.evaluated)

    def test_logical_expression_is_conservative(self):
        result = classify_expression(
            expression("TRUE AND FALSE")
        )

        self.assertEqual(
            result.kind,
            ExpressionKind.UNCLASSIFIED,
        )

    def test_node_type_is_preserved(self):
        result = classify_expression(
            expression("TRUE")
        )

        self.assertEqual(
            result.node_type,
            "A_Const",
        )

    def test_no_expression_execution_claim(self):
        for source in (
            "TRUE",
            "FALSE",
            "NULL",
            "id",
            "auth.uid()",
        ):
            with self.subTest(source=source):
                result = classify_expression(
                    expression(source)
                )

                self.assertFalse(result.evaluated)

    def test_deterministic_classification(self):
        node = expression("FALSE")

        self.assertEqual(
            classify_expression(node),
            classify_expression(node),
        )

    def test_absent_and_null_are_distinct(self):
        absent = classify_expression(None)

        null = classify_expression(
            expression("NULL")
        )

        self.assertNotEqual(
            absent.kind,
            null.kind,
        )

    def test_unknown_expression_not_classified(self):
        result = classify_expression(
            expression("id IS NULL")
        )

        self.assertFalse(result.classified)

    def test_summary_does_not_retain_literal_value(self):
        result = classify_expression(
            expression("'synthetic-secret-value'")
        )

        self.assertNotIn(
            "synthetic-secret-value",
            repr(result),
        )


if __name__ == "__main__":
    unittest.main()
