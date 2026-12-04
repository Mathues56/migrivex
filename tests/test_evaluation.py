"""Tests for the evaluation framework (Phase 05).

Covers metric formulas and empty denominators, ground-truth status handling,
manifest/ground-truth/scenario loading, hash verification, the runners against
synthetic projects, report determinism, and reproducibility. No network: the
real-dataset tests are skipped when no local checkout is supplied.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
for path in (str(SRC), str(ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from evaluation.datasets import content_hash, read_sql_files
from evaluation.evaluate import evaluate_dataset
from evaluation.model import (
    GroundTruthLabel,
    Tier,
    TruthStatus,
)
from evaluation.registry import (
    load_dataset_manifests,
    load_ground_truth,
    load_scenarios,
)

from evaluation import metrics


class MetricTests(unittest.TestCase):
    def test_precision_basic(self):
        metric = metrics.precision(3, 1)
        self.assertAlmostEqual(metric.value, 0.75)
        self.assertEqual(metric.samples, 4)

    def test_recall_basic(self):
        metric = metrics.recall(3, 1)
        self.assertAlmostEqual(metric.value, 0.75)

    def test_f1_basic(self):
        metric = metrics.f1(3, 1, 1)
        self.assertIsNotNone(metric.value)

    def test_empty_denominator_is_not_applicable(self):
        metric = metrics.precision(0, 0)
        self.assertIsNone(metric.value)
        self.assertFalse(metric.applicable)

    def test_empty_recall_is_not_applicable(self):
        metric = metrics.recall(0, 0)
        self.assertIsNone(metric.value)

    def test_f1_with_empty_denominator_is_none(self):
        metric = metrics.f1(0, 0, 0)
        self.assertIsNone(metric.value)

    def test_zero_value_is_distinct_from_not_applicable(self):
        zero = metrics.recall(0, 5)
        not_applicable = metrics.recall(0, 0)
        self.assertEqual(zero.value, 0.0)
        self.assertIsNone(not_applicable.value)

    def test_coverage(self):
        metric = metrics.coverage(8, 10)
        self.assertAlmostEqual(metric.value, 0.8)

    def test_determinism(self):
        metric = metrics.determinism(3, 3)
        self.assertEqual(metric.value, 1.0)

    def test_set_prf_perfect(self):
        prf = metrics.set_prf({"a", "b"}, {"a", "b"})
        for metric in prf:
            self.assertEqual(metric.value, 1.0)


class HashTests(unittest.TestCase):
    def test_content_hash_is_order_independent(self):
        first = content_hash([("b.sql", "B"), ("a.sql", "A")])
        second = content_hash([("a.sql", "A"), ("b.sql", "B")])
        self.assertEqual(first, second)

    def test_content_hash_changes_with_content(self):
        first = content_hash([("a.sql", "A")])
        second = content_hash([("a.sql", "B")])
        self.assertNotEqual(first, second)

    def test_read_sql_files_skips_non_sql(self):
        import tempfile

        directory = Path(tempfile.mkdtemp())
        (directory / "a.sql").write_text("SELECT 1;", encoding="utf-8")
        (directory / "b.txt").write_text("nope", encoding="utf-8")
        pairs = read_sql_files(directory)

        self.assertEqual([name for name, _ in pairs], ["a.sql"])


class RegistryTests(unittest.TestCase):
    def test_manifests_load_and_are_pinned(self):
        manifests = load_dataset_manifests()
        self.assertGreater(len(manifests), 0)

        for manifest in manifests.values():
            self.assertEqual(len(manifest.commit), 40, manifest.name)
            self.assertEqual(len(manifest.sha256), 64, manifest.name)
            self.assertIn(manifest.tier, tuple(Tier))

    def test_ground_truth_has_status(self):
        cases = load_ground_truth()
        self.assertGreater(len(cases), 0)

        for labels in cases.values():
            for label in labels:
                self.assertIsInstance(label.status, TruthStatus)

    def test_scenarios_load(self):
        scenarios = load_scenarios()
        self.assertGreater(len(scenarios), 0)

        for scenario in scenarios.values():
            self.assertGreater(len(scenario.migrations), 0)


class GroundTruthEvaluationTests(unittest.TestCase):
    def _observation(self, tables=(), edges=()):
        ast = {
            "engine": "ast", "dataset": "x", "ok": True,
            "facts": {
                "objects": [
                    {"kind": "table", "name": name} for name in tables
                ],
            },
        }
        graph = {
            "engine": "graph", "dataset": "x", "ok": True,
            "facts": {
                "edges": [
                    {"source": s, "target": t} for s, t in edges
                ],
            },
        }
        return {
            "engines": {
                "ast": {"observation": ast},
                "graph": {"observation": graph},
            },
        }

    def test_confirmed_recall(self):
        labels = [
            GroundTruthLabel(
                case="c", kind="table", expected="public.a",
                status=TruthStatus.CONFIRMED,
            ),
        ]
        result = evaluate_dataset(
            self._observation(tables=["a"]), labels,
        )
        key = "confirmed_table_recall"
        self.assertEqual(result["metrics"][key][0]["value"], 1.0)

    def test_partial_truth_never_merged(self):
        labels = [
            GroundTruthLabel(
                case="c", kind="table", expected="public.guess",
                status=TruthStatus.PARTIAL,
            ),
        ]
        result = evaluate_dataset(self._observation(tables=[]), labels)

        # Partial truth is reported under details, not in the metrics.
        self.assertNotIn("confirmed_table_recall", result["metrics"])
        self.assertIn("partial_table", result["details"])

    def test_not_evaluable_never_scored(self):
        labels = [
            GroundTruthLabel(
                case="c", kind="security_declaration", expected="rls:public.x",
                status=TruthStatus.NOT_EVALUABLE,
            ),
        ]
        result = evaluate_dataset(self._observation(), labels)
        self.assertEqual(
            result["details"]["not_evaluable"], ["c"],
        )

    def test_precision_only_with_complete_marker(self):
        labels = [
            GroundTruthLabel(
                case="c", kind="table", expected="public.a",
                status=TruthStatus.CONFIRMED,
            ),
            GroundTruthLabel(
                case="c", kind="complete", expected="table",
                status=TruthStatus.CONFIRMED,
            ),
        ]
        result = evaluate_dataset(self._observation(tables=["a"]), labels)
        self.assertIn("confirmed_table", result["metrics"])
        self.assertTrue(result["details"]["confirmed_table"]["precision_scored"])


class ReportTests(unittest.TestCase):
    def _document(self):
        return {
            "tool": "migrivex-evaluation",
            "evaluation_version": "1.0",
            "environment": {
                "migrivex_version": "0.2.0",
                "parser": "pglast v7.24",
                "python": "3.13",
                "platform": "test",
            },
            "real_datasets": [{
                "dataset": "x",
                "tier": "A",
                "verified": True,
                "files": 1,
                "bytes": 10,
                "engines": {
                    "ast": {
                        "observation": {
                            "ok": True,
                            "facts": {"object_count": 1},
                        },
                        "performance": {"median_ms": 1.0, "p95_ms": 1.0},
                    },
                },
            }],
            "synthetic_scenarios": [],
        }

    def test_json_is_deterministic(self):
        from evaluation.report import to_json

        first = to_json(self._document())
        second = to_json(self._document())
        self.assertEqual(first, second)
        json.loads(first)

    def test_markdown_renders(self):
        from evaluation.report import to_markdown

        text = to_markdown(self._document())
        self.assertIn("Migrivex evaluation report", text)
        self.assertIn("Real datasets", text)

    def test_csv_renders(self):
        from evaluation.report import to_csv

        text = to_csv(self._document())
        self.assertIn("dataset", text.splitlines()[0])


class RunnerTests(unittest.TestCase):
    def _project(self):
        import tempfile

        root = Path(tempfile.mkdtemp())
        migrations = root / "db" / "migrations"
        migrations.mkdir(parents=True)
        (migrations / "0001.sql").write_text(
            "CREATE TABLE public.a (id int primary key);\n"
            "CREATE TABLE public.b (id int primary key, "
            "a_id int references public.a(id));\n",
            encoding="utf-8",
        )
        return root

    def test_ast_runner(self):
        from evaluation.runners import engines

        observation = engines.run_ast(str(self._project()), "test")
        self.assertTrue(observation.ok)
        self.assertGreaterEqual(observation.facts["object_count"], 2)

    def test_graph_runner_has_fk_edge(self):
        from evaluation.runners import engines

        observation = engines.run_graph(str(self._project()), "test")
        self.assertTrue(observation.ok)
        self.assertGreater(observation.facts["edge_count"], 0)

    def test_malformed_input_is_recorded(self):
        from evaluation.runners import engines

        observation = engines.run_ast_malformed(
            None, "test", "THIS IS NOT SQL;",
        )
        self.assertTrue(observation.ok)
        self.assertTrue(observation.facts["raised"])

    def test_context_runner_reports_bytes(self):
        from evaluation.runners import engines

        observation = engines.run_context(
            str(self._project()), "test", "a", token_budget=1000,
        )
        self.assertTrue(observation.ok)
        self.assertGreater(observation.facts["bytes"], 0)

    def test_error_runner_classifies_sqlstate(self):
        from evaluation.runners import engines

        observation = engines.run_error(
            "x", "test", 'relation "public.orders" does not exist',
            sqlstate="42P01",
        )
        self.assertTrue(observation.ok)
        self.assertIsNotNone(observation.facts["classification"])


class CiEvaluationTests(unittest.TestCase):
    def test_ci_cases_are_local_and_clean(self):
        from evaluation.ci_eval import run_ci_evaluation

        report = run_ci_evaluation()
        self.assertEqual(report["remote_status"], "not-executed")
        self.assertGreater(len(report["cases"]), 0)

        for case in report["cases"]:
            self.assertTrue(case["json_clean"], case["case"])
            self.assertEqual(case["remote"], "not-executed")


class DeterminismTests(unittest.TestCase):
    def test_facts_are_deterministic_after_stripping_timings(self):
        """Facts must be identical across runs; only timings vary."""

        import tempfile
        from pathlib import Path

        from evaluation.runners import engines

        root = Path(tempfile.mkdtemp())
        migrations = root / "db" / "migrations"
        migrations.mkdir(parents=True)
        (migrations / "0001.sql").write_text(
            "CREATE TABLE public.a (id int primary key);\n"
            "CREATE TABLE public.b (id int primary key, "
            "a_id int references public.a(id));\n",
            encoding="utf-8",
        )

        first = engines.run_ast(str(root), "det")
        second = engines.run_ast(str(root), "det")

        self.assertTrue(first.ok and second.ok)
        self.assertEqual(
            json.dumps(first.facts, sort_keys=True),
            json.dumps(second.facts, sort_keys=True),
        )


if __name__ == "__main__":
    unittest.main()
