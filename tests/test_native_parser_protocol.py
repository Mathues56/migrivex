"""Worker protocol tests (Phase 03).

Covers framing, version, allow-list, type validation, ID matching, and the
guarantee that SQL is treated as data (no instructions, no logging of SQL
content).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sql_toolkit.native_parser import worker_protocol as proto


class FramingTests(unittest.TestCase):
    def test_roundtrip(self):
        line = proto.encode_request("req1", "parse_json", "SELECT 1;")
        self.assertTrue(line.endswith(b"\n"))
        req = proto.decode_request(line.rstrip(b"\n"))
        self.assertEqual(req.request_id, "req1")
        self.assertEqual(req.operation, "parse_json")
        self.assertEqual(req.sql, "SELECT 1;")

    def test_oversized_request_rejected(self):
        huge = "x" * (proto.MAX_MESSAGE_BYTES + 10)
        with self.assertRaises(proto.ProtocolError):
            proto.encode_request("r", "parse_json", huge)

    def test_invalid_utf8_rejected(self):
        with self.assertRaises(proto.ProtocolError) as ctx:
            proto.decode_request(b"\xff\xfe{}")
        self.assertIn("UTF-8", str(ctx.exception))

    def test_non_json_rejected(self):
        with self.assertRaises(proto.ProtocolError):
            proto.decode_request(b"not json")

    def test_non_object_rejected(self):
        with self.assertRaises(proto.ProtocolError):
            proto.decode_request(b"[1,2,3]")


class VersionTests(unittest.TestCase):
    def test_wrong_version_rejected(self):
        import json

        line = json.dumps(
            {"v": 999, "id": "x", "op": "ping", "sql": ""}
        ).encode()
        with self.assertRaises(proto.ProtocolError) as ctx:
            proto.decode_request(line)
        self.assertIn("version", str(ctx.exception))


class AllowListTests(unittest.TestCase):
    def test_unknown_operation_rejected_encode(self):
        with self.assertRaises(proto.ProtocolError):
            proto.encode_request("r", "drop_everything", "x")

    def test_unknown_operation_rejected_decode(self):
        import json

        line = json.dumps(
            {"v": proto.PROTOCOL_VERSION, "id": "x", "op": "exec", "sql": "rm -rf"}
        ).encode()
        with self.assertRaises(proto.ProtocolError):
            proto.decode_request(line)

    def test_shutdown_not_read_only(self):
        self.assertNotIn("shutdown", proto.READ_ONLY)
        self.assertIn("ping", proto.READ_ONLY)


class IdentityTests(unittest.TestCase):
    def test_missing_id_rejected(self):
        import json

        line = json.dumps(
            {"v": proto.PROTOCOL_VERSION, "op": "ping", "sql": ""}
        ).encode()
        with self.assertRaises(proto.ProtocolError):
            proto.decode_request(line)

    def test_reply_id_mismatch_rejected(self):
        reply = proto.encode_ok("other", {"x": 1})
        with self.assertRaises(proto.ProtocolError) as ctx:
            proto.decode_reply(reply, "expected")
        self.assertIn("id", str(ctx.exception))

    def test_reply_ok_missing_result(self):
        import json

        reply = json.dumps(
            {"v": proto.PROTOCOL_VERSION, "id": "r", "ok": True}
        ).encode()
        with self.assertRaises(proto.ProtocolError):
            proto.decode_reply(reply, "r")


class DataNotInstructionTests(unittest.TestCase):
    def test_sql_with_shell_metachars_is_just_a_string(self):
        # SQL is carried as JSON data; nothing here executes it.
        payload = "'; rm -rf / #$(whoami)`id`"
        line = proto.encode_request("r", "parse_json", payload)
        req = proto.decode_request(line.rstrip(b"\n"))
        self.assertEqual(req.sql, payload)

    def test_error_reply_has_no_sql_field(self):
        line = proto.encode_error("r", "parse", "syntax error", cursorpos=5)
        import json

        payload = json.loads(line)
        self.assertEqual(set(payload), {"v", "id", "ok", "error"})
        self.assertNotIn("sql", payload)


class TypeValidationTests(unittest.TestCase):
    def test_non_string_sql_rejected(self):
        import json

        line = json.dumps(
            {"v": proto.PROTOCOL_VERSION, "id": "r", "op": "ping", "sql": 123}
        ).encode()
        with self.assertRaises(proto.ProtocolError):
            proto.decode_request(line)


if __name__ == "__main__":
    unittest.main()
