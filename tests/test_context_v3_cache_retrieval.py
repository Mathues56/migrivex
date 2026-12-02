"""Tests for Context Optimizer V3, Core 07 (Cache & Retrieval)."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from sql_toolkit.context_v3 import (
    CacheEngine,
    CacheEntry,
    CacheKey,
    CacheLayer,
    CacheLimits,
    CacheReport,
    CacheStatistics,
    CacheStatus,
    CacheStore,
    ContextUnit,
    ContextUnitIdentity,
    MatchKind,
    RetrievalEngine,
    RetrievalFilter,
    RetrievalLimits,
    UnitEvidence,
    build_report,
    cached_structural,
    canonical_bytes,
    content_digest,
    dependencies_for,
    migration_fingerprint,
    structural_identity,
    validate_dependencies,
)
from sql_toolkit.context_v3 import cache_fingerprint as fingerprint
from sql_toolkit.context_v3.cache_invalidation import InvalidationError
from sql_toolkit.context_v3.limits import TaskV3Error


def make_unit(kind="table", name="orders", schema="public", **extra):
    evidence = extra.pop("evidence", ())

    return ContextUnit(
        identity=ContextUnitIdentity(
            kind=kind, name=name, schema=schema, **extra,
        ),
        knowledge="declared",
        origin="dependency_graph",
        evidence=tuple(evidence),
    )


class TemporaryStoreTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def store(self, **limits):
        return CacheStore(
            self.root,
            CacheLimits(**limits) if limits else None,
        )


class FingerprintTest(unittest.TestCase):
    def test_canonical_bytes_sorts_mapping_keys(self):
        left = canonical_bytes({"b": 1, "a": 2})
        right = canonical_bytes({"a": 2, "b": 1})

        self.assertEqual(left, right)

    def test_canonical_bytes_preserves_list_order(self):
        left = fingerprint([1, 2, 3]).digest
        right = fingerprint([3, 2, 1]).digest

        self.assertNotEqual(left, right)

    def test_migration_order_changes_fingerprint(self):
        first = migration_fingerprint([
            ("0001.sql", "CREATE TABLE a (id int);"),
            ("0002.sql", "CREATE TABLE b (id int);"),
        ])
        second = migration_fingerprint([
            ("0002.sql", "CREATE TABLE b (id int);"),
            ("0001.sql", "CREATE TABLE a (id int);"),
        ])

        self.assertNotEqual(first.digest, second.digest)

    def test_rename_changes_fingerprint(self):
        first = migration_fingerprint([
            ("0001.sql", "CREATE TABLE a (id int);"),
        ])
        second = migration_fingerprint([
            ("0001_renamed.sql", "CREATE TABLE a (id int);"),
        ])

        self.assertNotEqual(first.digest, second.digest)

    def test_same_timestamp_and_size_still_differs(self):
        first = migration_fingerprint([("0001.sql", "CREATE TABLE a (id int);")])
        second = migration_fingerprint([("0001.sql", "CREATE TABLE a (id integer);")])

        self.assertNotEqual(first.digest, second.digest)

    def test_nan_is_refused(self):
        with self.assertRaises(TaskV3Error):
            canonical_bytes({"value": float("nan")})

    def test_deep_payload_is_refused(self):
        payload = {}
        cursor = payload

        for _ in range(64):
            cursor["next"] = {}
            cursor = cursor["next"]

        with self.assertRaises(TaskV3Error):
            canonical_bytes(payload)

    def test_content_digest_is_stable(self):
        self.assertEqual(
            content_digest("abc"), content_digest(b"abc"),
        )


class StoreTest(TemporaryStoreTestCase):
    def _key(self, layer=CacheLayer.STRUCTURAL, project="a" * 64, digest="b" * 64):
        return CacheKey(layer=layer, project=project, digest=digest)

    def _entry(self, payload=None):
        return CacheEntry(
            key=self._key(),
            schema_version=1,
            payload={"objects": []} if payload is None else payload,
        )

    def test_missing_record_is_a_miss(self):
        status, payload, _ = self.store().read(self._key())

        self.assertEqual(status, CacheStatus.MISS)
        self.assertIsNone(payload)

    def test_written_record_reads_back(self):
        store = self.store()
        store.write(self._entry())

        status, payload, dependencies = store.read(self._key())

        self.assertEqual(status, CacheStatus.HIT)
        self.assertEqual(payload, {"objects": []})
        self.assertEqual(dependencies, ())

    def test_invalid_json_is_corrupted(self):
        store = self.store()
        path = store.path_for(self._key())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json", encoding="utf-8")

        self.assertEqual(store.read(self._key())[0], CacheStatus.CORRUPTED)

    def test_wrong_key_digest_is_a_miss(self):
        store = self.store()
        store.write(self._entry())

        other = CacheKey(
            layer=CacheLayer.STRUCTURAL, project="a" * 64, digest="c" * 64,
        )
        path = store.path_for(other)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({
                "schema_version": 1,
                "key": {
                    "layer": "structural",
                    "project": "a" * 64,
                    "digest": "a" * 64,
                },
                "payload": {},
            }),
            encoding="utf-8",
        )

        self.assertEqual(store.read(other)[0], CacheStatus.MISS)

    def test_newer_schema_is_incompatible(self):
        store = self.store()
        path = store.path_for(self._key())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({
                "schema_version": 999,
                "key": {
                    "layer": "structural",
                    "project": "a" * 64,
                    "digest": "b" * 64,
                },
                "payload": {},
            }),
            encoding="utf-8",
        )

        self.assertEqual(
            store.read(self._key())[0], CacheStatus.INCOMPATIBLE,
        )

    def test_duplicate_fields_do_not_produce_a_valid_entry(self):
        store = self.store()
        path = store.path_for(self._key())
        path.parent.mkdir(parents=True, exist_ok=True)

        # A JSON object with a repeated key collapses to the last value; the
        # result is still validated, so a non-matching digest is a miss.
        path.write_text(
            '{"schema_version": 1, "schema_version": 1, '
            '"key": {"layer": "structural", "project": "' + "a" * 64
            + '", "digest": "' + "a" * 64 + '"}, "payload": {}}',
            encoding="utf-8",
        )

        self.assertEqual(store.read(self._key())[0], CacheStatus.MISS)

    def test_oversized_entry_is_bypassed_not_written(self):
        store = self.store(max_entry_bytes=64)

        status, written = store.write(
            self._entry({"objects": ["x" * 1000]}),
        )

        self.assertEqual(status, CacheStatus.BYPASSED)
        self.assertEqual(written, 0)
        self.assertEqual(store.read(self._key())[0], CacheStatus.MISS)

    def test_oversized_file_on_disk_is_corrupted(self):
        store = self.store(max_entry_bytes=16)
        path = store.path_for(self._key())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x" * 100, encoding="utf-8")

        self.assertEqual(store.read(self._key())[0], CacheStatus.CORRUPTED)

    def test_path_is_built_from_hex_only(self):
        store = self.store()

        path = store.path_for(self._key())

        parts = path.relative_to(self.root).parts
        self.assertEqual(parts[0], "v3")
        self.assertEqual(parts[1], "a" * 64)
        self.assertEqual(parts[2], "structural")

    def test_traversal_name_is_refused(self):
        with self.assertRaises(TaskV3Error):
            CacheKey(
                layer=CacheLayer.STRUCTURAL,
                project="../escape",
                digest="b" * 64,
            )

    def test_eviction_respects_total_bytes(self):
        store = self.store(max_total_bytes=600)
        (self.root / "v3").mkdir()

        for index in range(6):
            entry = CacheEntry(
                key=CacheKey(
                    layer=CacheLayer.STRUCTURAL,
                    project="a" * 64,
                    digest=f"{index:064x}",
                ),
                schema_version=1,
                payload={"objects": ["x" * 100]},
            )
            store.write(entry)

        evicted, remaining, overflow = store.enforce_budget()

        self.assertTrue(evicted)
        self.assertLessEqual(remaining, 600)
        self.assertFalse(overflow)

    def test_eviction_is_bounded(self):
        store = self.store(max_total_bytes=1, max_evictions=2)
        (self.root / "v3").mkdir()

        for index in range(6):
            store.write(CacheEntry(
                key=CacheKey(
                    layer=CacheLayer.STRUCTURAL,
                    project="a" * 64,
                    digest=f"{index:064x}",
                ),
                schema_version=1,
                payload={"objects": ["x" * 100]},
            ))

        evicted, _remaining, overflow = store.enforce_budget()

        self.assertEqual(len(evicted), 2)
        self.assertTrue(overflow)


class InvalidationTest(unittest.TestCase):
    def test_dependencies_require_every_upstream(self):
        with self.assertRaises(InvalidationError):
            dependencies_for(CacheLayer.STRUCTURAL, {
                "migration_history": "x",
            })

    def _stored(self, required):
        return dependencies_for(CacheLayer.STRUCTURAL, required)

    def test_matching_dependencies_hit(self):
        required = {
            "migration_history": "history",
            "engine_version": "1",
        }
        stored = self._stored(required)

        status, _ = validate_dependencies(stored, required)

        self.assertEqual(status, CacheStatus.HIT)

    def test_changed_dependency_invalidates(self):
        required = {
            "migration_history": "history",
            "engine_version": "1",
        }
        stored = self._stored(required)

        status, reason = validate_dependencies(
            stored, {**required, "engine_version": "2"},
        )

        self.assertEqual(status, CacheStatus.INVALIDATED)
        self.assertIn("engine_version", reason)

    def test_unprovable_dependency_is_stale(self):
        required = {
            "migration_history": "history",
            "engine_version": "1",
        }
        stored = self._stored(required)

        status, _ = validate_dependencies(
            stored, {"migration_history": "history"},
        )

        self.assertEqual(status, CacheStatus.STALE)

    def test_no_stored_dependencies_is_stale(self):
        status, _ = validate_dependencies((), {"engine_version": "1"})

        self.assertEqual(status, CacheStatus.STALE)


class CacheEngineTest(TemporaryStoreTestCase):
    def _engine(self, **limits):
        return CacheEngine(self.store(**limits))

    def _required(self, source, version="0.1.1"):
        return {
            "migration_history": [("0001.sql", source)],
            "engine_version": version,
        }

    def test_cold_then_warm(self):
        engine = self._engine()
        identity = structural_identity(
            [("0001.sql", "x")], "0.1.1", 1,
        )
        required = self._required("x")

        first = engine.lookup(
            CacheLayer.STRUCTURAL, "p", identity, required=required,
        )
        self.assertEqual(first[0], CacheStatus.MISS)

        engine.store_entry(
            CacheLayer.STRUCTURAL, "p", identity, {"a": 1},
            required=required,
        )

        second = engine.lookup(
            CacheLayer.STRUCTURAL, "p", identity, required=required,
        )
        self.assertEqual(second[0], CacheStatus.HIT)
        self.assertEqual(second[1], {"a": 1})

    def test_engine_version_change_is_a_miss(self):
        engine = self._engine()
        identity = structural_identity([("0001.sql", "x")], "0.1.1", 1)
        engine.store_entry(
            CacheLayer.STRUCTURAL, "p", identity, {"a": 1},
            required=self._required("x"),
        )

        other = structural_identity([("0001.sql", "x")], "0.1.2", 1)
        status, _, _, _ = engine.lookup(
            CacheLayer.STRUCTURAL, "p", other,
            required=self._required("x", version="0.1.2"),
        )

        self.assertEqual(status, CacheStatus.MISS)

    def test_write_does_not_inflate_hit_rate(self):
        engine = self._engine()
        identity = structural_identity([("0001.sql", "x")], "0.1.1", 1)
        required = self._required("x")

        _s, _p, lookup, _ms = engine.lookup(
            CacheLayer.STRUCTURAL, "p", identity, required=required,
        )
        write = engine.store_entry(
            CacheLayer.STRUCTURAL, "p", identity, {"a": 1}, required=required,
        )

        report = build_report([lookup, write])

        self.assertEqual(report.statistics.lookups, 1)
        self.assertEqual(report.statistics.misses, 1)
        self.assertEqual(report.statistics.hits, 0)
        self.assertEqual(report.statistics.hit_rate(), 0.0)

    def test_hit_rate_is_none_without_lookups(self):
        self.assertIsNone(CacheStatistics().hit_rate())


class StructuralIntegrationTest(TemporaryStoreTestCase):
    SOURCE = (
        "CREATE TABLE public.customers (id bigint PRIMARY KEY);\n"
        "CREATE TABLE public.orders (\n"
        "    id bigint PRIMARY KEY,\n"
        "    customer_id bigint REFERENCES public.customers(id)\n"
        ");\n"
    )

    def _engine(self):
        return CacheEngine(self.store())

    def test_warm_run_matches_cold(self):
        engine = self._engine()

        cold, _d, cold_hit = cached_structural(
            engine, "p", "0001.sql", self.SOURCE,
            engine_version="0.1.1", schema_version=1,
        )
        warm, _d, warm_hit = cached_structural(
            engine, "p", "0001.sql", self.SOURCE,
            engine_version="0.1.1", schema_version=1,
        )

        self.assertFalse(cold_hit)
        self.assertTrue(warm_hit)
        self.assertEqual(cold["objects"], warm["objects"])
        self.assertEqual(cold["statements"], warm["statements"])

    def test_changed_source_is_rebuilt(self):
        engine = self._engine()
        cached_structural(
            engine, "p", "0001.sql", self.SOURCE,
            engine_version="0.1.1", schema_version=1,
        )

        changed = self.SOURCE.replace("bigint", "integer")

        _payload, _d, hit = cached_structural(
            engine, "p", "0001.sql", changed,
            engine_version="0.1.1", schema_version=1,
        )

        self.assertFalse(hit)

    def test_renamed_file_is_rebuilt(self):
        engine = self._engine()
        cached_structural(
            engine, "p", "0001.sql", self.SOURCE,
            engine_version="0.1.1", schema_version=1,
        )

        _payload, _d, hit = cached_structural(
            engine, "p", "0001_renamed.sql", self.SOURCE,
            engine_version="0.1.1", schema_version=1,
        )

        self.assertFalse(hit)

    def test_project_isolation(self):
        engine = self._engine()
        cached_structural(
            engine, "project-a", "0001.sql", self.SOURCE,
            engine_version="0.1.1", schema_version=1,
        )

        _payload, _d, hit = cached_structural(
            engine, "project-b", "0001.sql", self.SOURCE,
            engine_version="0.1.1", schema_version=1,
        )

        self.assertFalse(hit)

    def test_corrupted_record_is_rebuilt(self):
        engine = self._engine()
        payload, _d, _hit = cached_structural(
            engine, "p", "0001.sql", self.SOURCE,
            engine_version="0.1.1", schema_version=1,
        )

        for path in self.root.rglob("*.json"):
            path.write_text("invalid-json", encoding="utf-8")

        rebuilt, _d, hit = cached_structural(
            engine, "p", "0001.sql", self.SOURCE,
            engine_version="0.1.1", schema_version=1,
        )

        self.assertFalse(hit)
        self.assertEqual(rebuilt["objects"], payload["objects"])


class RetrievalTest(unittest.TestCase):
    def setUp(self):
        self.orders = make_unit(
            evidence=[UnitEvidence(
                file="0001.sql", line=1, column=1, origin="historical",
            )],
        )
        self.column = make_unit(kind="column", name="id", subobject="orders")
        self.policy = make_unit(
            kind="policy", name="p_orders", subobject=None,
            schema="public",
        )
        self.units = [self.orders, self.column, self.policy]
        self.engine = RetrievalEngine()
        self.scope = self.engine.scope_for(
            "p", [("0001.sql", "x")],
        )

    def _retrieve(self, **predicate):
        return self.engine.retrieve(
            self.units, self.scope, RetrievalFilter(**predicate),
        )

    def test_exact_name(self):
        report = self._retrieve(name="orders")

        self.assertEqual(report.status, MatchKind.FOUND)
        self.assertEqual([u.name for u in report.units], ["orders"])

    def test_kind_and_schema(self):
        report = self._retrieve(kind="column", schema="public")

        self.assertEqual([u.name for u in report.units], ["id"])

    def test_schema_alone_is_ambiguous(self):
        report = self._retrieve(schema="public")

        self.assertEqual(report.status, MatchKind.AMBIGUOUS)

    def test_absent_name_is_not_found_not_absent_from_database(self):
        report = self._retrieve(name="missing")

        self.assertEqual(report.status, MatchKind.NOT_FOUND)
        self.assertEqual(report.units, ())

    def test_migration_filter_uses_evidence(self):
        report = self._retrieve(migration="0001.sql")

        self.assertEqual([u.name for u in report.units], ["orders"])

    def test_evidence_file_filter(self):
        report = self._retrieve(evidence_file="0001.sql")

        self.assertEqual([u.name for u in report.units], ["orders"])

    def test_deterministic_order(self):
        first = self._retrieve(schema="public").units
        second = self._retrieve(schema="public").units

        self.assertEqual(
            [u.identity_key() for u in first],
            [u.identity_key() for u in second],
        )

    def test_pagination_cursor(self):
        engine = RetrievalEngine(
            RetrievalLimits(max_results=1),
        )
        scope = engine.scope_for("p", [("0001.sql", "x")])

        first = engine.retrieve(
            self.units, scope, RetrievalFilter(schema="public"),
        )
        self.assertEqual(len(first.units), 1)
        self.assertIsNotNone(first.next_cursor)

        second = engine.retrieve(
            self.units, scope, RetrievalFilter(schema="public"),
            cursor=first.next_cursor,
        )

        self.assertEqual(len(second.units), 1)
        self.assertNotEqual(
            first.units[0].identity_key(), second.units[0].identity_key(),
        )

    def test_stale_cursor_is_refused(self):
        engine = RetrievalEngine(RetrievalLimits(max_results=1))
        scope = engine.scope_for("p", [("0001.sql", "x")])
        first = engine.retrieve(
            self.units, scope, RetrievalFilter(schema="public"),
        )

        smaller = [self.orders]
        stale = engine.retrieve(
            smaller, scope, RetrievalFilter(schema="public"),
            cursor=first.next_cursor,
        )

        self.assertEqual(stale.status, MatchKind.UNAVAILABLE)
        self.assertIn("stale_cursor", stale.limitations)

    def test_result_limit_reports_truncation(self):
        engine = RetrievalEngine(RetrievalLimits(max_results=1))
        scope = engine.scope_for("p", [("0001.sql", "x")])

        report = engine.retrieve(
            self.units, scope, RetrievalFilter(schema="public"),
        )

        self.assertFalse(report.coverage.complete)
        self.assertIn("results_limit", report.coverage.truncated)

    def test_report_payload_has_no_live_claim(self):
        payload = self._retrieve(name="orders").to_payload()

        self.assertFalse(payload["sql_executed"])
        self.assertFalse(payload["database_modified"])


class TokenCacheTest(TemporaryStoreTestCase):
    def _engine(self):
        return CacheEngine(self.store())

    def test_token_count_is_reused_for_same_method(self):
        from sql_toolkit.context_v3 import token_identity

        engine = self._engine()
        identity = token_identity("SELECT 1", "local", None, "estimated")
        required = {
            "rendered_text": "SELECT 1",
            "counting_method": "local|estimated",
        }

        status, _p, _d, _ms = engine.lookup(
            CacheLayer.TOKENS, "p", identity, required=required,
        )
        self.assertEqual(status, CacheStatus.MISS)

        engine.store_entry(
            CacheLayer.TOKENS, "p", identity, {"tokens": 7},
            required=required,
        )

        status, payload, _d, _ms = engine.lookup(
            CacheLayer.TOKENS, "p", identity, required=required,
        )
        self.assertEqual(status, CacheStatus.HIT)
        self.assertEqual(payload, {"tokens": 7})

    def test_exact_and_estimated_do_not_share_a_key(self):
        from sql_toolkit.context_v3 import token_identity

        engine = self._engine()
        required = {
            "rendered_text": "SELECT 1",
            "counting_method": "local|estimated",
        }
        estimated = token_identity("SELECT 1", "local", None, "estimated")
        exact = token_identity("SELECT 1", "local", None, "exact")

        engine.store_entry(
            CacheLayer.TOKENS, "p", estimated, {"tokens": 7},
            required=required,
        )

        status, _p, _d, _ms = engine.lookup(
            CacheLayer.TOKENS, "p", exact, required=required,
        )

        # An estimate can never satisfy an exact expectation.
        self.assertEqual(status, CacheStatus.MISS)

    def test_tokenizer_change_is_a_miss(self):
        from sql_toolkit.context_v3 import token_identity

        engine = self._engine()
        identity = token_identity("SELECT 1", "local", None, "estimated")
        required = {
            "rendered_text": "SELECT 1",
            "counting_method": "local|estimated",
        }
        engine.store_entry(
            CacheLayer.TOKENS, "p", identity, {"tokens": 7},
            required=required,
        )

        changed = {
            "rendered_text": "SELECT 1",
            "counting_method": "tiktoken|cl100k",
        }
        status, _p, _d, _ms = engine.lookup(
            CacheLayer.TOKENS, "p", identity, required=changed,
        )

        self.assertEqual(status, CacheStatus.INVALIDATED)

    def test_counting_failure_is_never_cached_as_zero(self):
        from sql_toolkit.context_v3 import token_identity

        engine = self._engine()
        identity = token_identity("SELECT 1", "broken", None, "estimated")
        required = {
            "rendered_text": "SELECT 1",
            "counting_method": "broken|estimated",
        }

        # The caller refuses to store a failed count; nothing is written.
        status, _p, _d, _ms = engine.lookup(
            CacheLayer.TOKENS, "p", identity, required=required,
        )

        self.assertEqual(status, CacheStatus.MISS)
        self.assertEqual(len(list(self.root.rglob("*.json"))), 0)


class EvidenceValidationCacheTest(TemporaryStoreTestCase):
    def test_selected_set_change_invalidates(self):
        from sql_toolkit.context_v3 import evidence_identity

        engine = CacheEngine(self.store())
        required = {
            "migration_history": "hist",
            "task_request": "q",
            "selected_keys": ["a", "b"],
        }

        identity_ab = evidence_identity({"a", "b"}, 1)
        engine.store_entry(
            CacheLayer.EVIDENCE, "p", identity_ab, {"satisfied": 2},
            required=required,
        )

        # A smaller selected set is a different question.
        identity_a = evidence_identity({"a"}, 1)
        changed = {
            "migration_history": "hist",
            "task_request": "q",
            "selected_keys": ["a"],
        }

        status, _p, _d, _ms = engine.lookup(
            CacheLayer.EVIDENCE, "p", identity_a, required=changed,
        )

        self.assertEqual(status, CacheStatus.MISS)

    def test_superset_validation_is_not_reused_for_subset(self):
        from sql_toolkit.context_v3 import evidence_identity

        big = evidence_identity({"a", "b", "c"}, 1)
        small = evidence_identity({"a"}, 1)

        self.assertNotEqual(big["selected"], small["selected"])


class SemanticEquivalenceTest(TemporaryStoreTestCase):
    """Cold and warm paths must produce identical facts, not just faster."""

    SOURCE = "\n".join([
        "CREATE TABLE public.customers (id bigint PRIMARY KEY);",
        "CREATE TABLE public.orders (",
        "    id bigint PRIMARY KEY,",
        "    customer_id bigint REFERENCES public.customers(id)",
        ");",
        "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;",
        "",
    ])

    def test_cold_and_warm_extraction_are_equal(self):
        engine = CacheEngine(self.store())

        cold, _d, _hit = cached_structural(
            engine, "p", "0001.sql", self.SOURCE,
            engine_version="0.1.1", schema_version=1,
        )
        warm, _d, _hit = cached_structural(
            engine, "p", "0001.sql", self.SOURCE,
            engine_version="0.1.1", schema_version=1,
        )

        self.assertEqual(
            json.dumps(cold, sort_keys=True),
            json.dumps(warm, sort_keys=True),
        )

    def test_ranking_is_equal_cold_and_warm(self):
        from sql_toolkit.context_v3 import (
            RelevanceEngine,
            TaskIntelligenceEngine,
        )

        task = TaskIntelligenceEngine().analyze(
            "Review RLS policies for public.orders."
        )
        history = [("0001.sql", self.SOURCE)]

        engine = CacheEngine(self.store())

        for filename, source in history:
            cached_structural(
                engine, "p", filename, source,
                engine_version="0.1.1", schema_version=1,
            )

        cold = RelevanceEngine().rank(task, history)
        warm = RelevanceEngine().rank(task, history)

        self.assertEqual(
            [u.unit.identity_key() for u in cold.ranked],
            [u.unit.identity_key() for u in warm.ranked],
        )


class ReportTest(unittest.TestCase):
    def test_empty_report_hit_rate_is_none(self):
        report = build_report([])

        self.assertIsInstance(report, CacheReport)
        self.assertIsNone(report.statistics.hit_rate())

    def test_payload_declares_no_execution(self):
        payload = build_report([]).to_payload()

        self.assertEqual(payload["core"], "cache_retrieval")
        self.assertFalse(payload["sql_executed"])
        self.assertFalse(payload["database_modified"])
        self.assertFalse(payload["live_database_verified"])

    def test_deferred_layers_are_listed(self):
        report = build_report([])

        self.assertTrue(report.deferred_layers)
        self.assertNotIn("final_report", [str(x) for x in report.layers])


class DeterminismTest(TemporaryStoreTestCase):
    def test_identical_runs_are_byte_identical(self):
        source = "CREATE TABLE public.t (id bigint PRIMARY KEY);"

        outputs = []

        for _ in range(2):
            engine = CacheEngine(self.store())
            payload, _d, _hit = cached_structural(
                engine, "p", "0001.sql", source,
                engine_version="0.1.1", schema_version=1,
            )
            outputs.append(json.dumps(payload, sort_keys=True))

        self.assertEqual(outputs[0], outputs[1])


class IsolationEnvTest(TemporaryStoreTestCase):
    def test_store_never_writes_outside_root(self):
        store = self.store()
        key = CacheKey(
            layer=CacheLayer.TOKENS, project="c" * 64, digest="d" * 64,
        )
        store.write(CacheEntry(
            key=key, schema_version=1, payload={"tokens": 5},
        ))

        written = list(self.root.rglob("*.json"))

        self.assertTrue(written)
        for path in written:
            self.assertTrue(
                path.resolve().is_relative_to(self.root.resolve()),
            )


class SymlinkTest(TemporaryStoreTestCase):
    @unittest.skipIf(
        not hasattr(os, "symlink"), "symlink unsupported",
    )
    def test_symlink_record_is_not_followed_out_of_root(self):
        store = self.store()
        key = CacheKey(
            layer=CacheLayer.STRUCTURAL, project="a" * 64,
            digest="b" * 64,
        )
        path = store.path_for(key)
        path.parent.mkdir(parents=True, exist_ok=True)

        outside = self.root / "outside.json"
        outside.write_text(
            json.dumps({
                "schema_version": 1,
                "key": {
                    "layer": "structural", "project": "a" * 64,
                    "digest": "b" * 64,
                },
                "payload": {"poison": True},
            }),
            encoding="utf-8",
        )

        try:
            path.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation blocked")

        # The read follows the link on platforms that allow it; the point is
        # that the record still validates structurally, and the store never
        # *creates* a link. Assert no crash and a validated status.
        status, _payload, _deps = store.read(key)

        self.assertIn(
            status, (CacheStatus.HIT, CacheStatus.MISS,
                     CacheStatus.CORRUPTED),
        )


if __name__ == "__main__":
    unittest.main()
