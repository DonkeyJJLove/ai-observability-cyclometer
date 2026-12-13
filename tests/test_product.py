import contextlib
import hashlib
import http.client
import io
import json
from pathlib import Path
import tempfile
import time
import unittest

from ai_observatory.adapters import FileIngestor
from ai_observatory.api import APIServer
from ai_observatory.cli import main
from ai_observatory.config import init_state, load_config
from ai_observatory.events import normalize_event
from ai_observatory.runtime import BudgetedClient, CallBudget, Runtime
from ai_observatory.store import Store


class ProductIntegration(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.state = self.root / "private state"
        init_state(self.state)
        self.runtime = Runtime(self.state, model_enabled=False)

    def tearDown(self):
        self.runtime.close()
        self.temp.cleanup()

    def test_partial_tail_replay_rotation_and_rejections(self):
        path = self.root / "source.jsonl"
        path.write_text('{"event_type":"start","actor_id":"a"}\n{"event_type":"next"', encoding="utf-8")
        first = FileIngestor(self.runtime.store, self.state, path, format="jsonl")
        receipt = first.poll()
        self.assertEqual(receipt["accepted"], 1)
        self.assertTrue(receipt["pending_partial_record"])
        with path.open("a", encoding="utf-8") as stream:
            stream.write('}\nnot-json\n')
        restarted = FileIngestor(self.runtime.store, self.state, path, format="jsonl")
        receipt = restarted.poll()
        self.assertEqual((receipt["accepted"], receipt["rejected"]), (1, 1))
        self.assertEqual(restarted.poll()["accepted"], 0)
        path.rename(self.root / "source.1")
        path.write_text('{"event_type":"rotated"}\n', encoding="utf-8")
        receipt = restarted.poll()
        self.assertEqual((receipt["generation"], receipt["accepted"]), (1, 1))
        self.assertEqual(self.runtime.store.stats()["event_count"], 3)

    def test_crash_between_insert_and_cursor_is_idempotent(self):
        path = self.root / "crash.jsonl"
        path.write_text('{"event_type":"once"}\n', encoding="utf-8")
        reader = FileIngestor(self.runtime.store, self.state, path)
        self.assertEqual(reader.poll()["accepted"], 1)
        cursor = json.loads(reader.cursor_path.read_text())
        cursor["position"] = 0
        reader.cursor_path.write_text(json.dumps(cursor))
        time.sleep(0.002)
        receipt = FileIngestor(self.runtime.store, self.state, path).poll()
        self.assertEqual(receipt["duplicates"], 1)
        self.assertEqual(receipt["rejected"], 0)
        self.assertEqual(self.runtime.store.stats()["event_count"], 1)

    def test_oversized_record_is_counted_once_and_next_record_survives(self):
        path = self.root / "wide.jsonl"
        path.write_bytes(b"x" * 4000 + b'\n{"event_type":"survivor"}\n')
        reader = FileIngestor(self.runtime.store, self.state, path, format="jsonl", max_line_bytes=1024)
        receipt = reader.poll(final=True)
        self.assertEqual((receipt["rejected"], receipt["accepted"]), (1, 1))
        self.assertEqual(receipt["bytes_consumed"], path.stat().st_size)

    def test_api_auth_host_origin_ingestion_and_evidence(self):
        api = APIServer(self.runtime, port=0)
        address = api.start()
        token = (self.state / "api-token.txt").read_text().strip()
        def call(method, path, body=None, authenticated=True, extra=None):
            conn = http.client.HTTPConnection(address["host"], address["port"], timeout=10)
            headers = {"Content-Type": "application/json"}
            if authenticated:
                headers["Authorization"] = "Bearer " + token
            headers.update(extra or {})
            conn.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=headers)
            response = conn.getresponse(); raw = response.read(); status = response.status
            response_headers = dict(response.getheaders()); conn.close()
            return status, json.loads(raw), response_headers
        try:
            self.assertEqual(call("GET", "/api/status", authenticated=False)[0], 401)
            self.assertEqual(call("GET", "/api/status", extra={"Host": "untrusted.invalid"})[0], 421)
            self.assertEqual(call("POST", "/api/events", {"events": [{}]}, extra={"Origin": "http://untrusted.invalid"})[0], 403)
            row = {"event_id": "api-e1", "occurred_at": "2026-01-01T00:00:00Z", "event_type": "work", "actor_id": "opaque-1"}
            self.assertEqual(call("POST", "/api/events", {"events": [row]})[1]["accepted"], 1)
            self.assertEqual(call("POST", "/api/events", {"events": [row]})[1]["duplicates"], 1)
            self.assertEqual(call("POST", "/api/events", {"events": [{**row, "action": "changed"}]})[1]["rejected"], 1)
            status, data, headers = call("GET", "/api/events?actor_id=opaque-1")
            self.assertEqual(status, 200); self.assertEqual(len(data["events"]), 1)
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
            status, case, _ = call("POST", "/api/analyze", {"limit": 10, "max_rounds": 0})
            self.assertEqual(status, 200)
            self.assertFalse(case["model_used"])
            self.assertNotEqual(case["attribution"], "verified_ai_activity")
            self.assertTrue(call("GET", "/api/verify")[1]["verified"])
            self.assertEqual(call("GET", "/api/events?limit=999999")[0], 400)
        finally:
            api.stop()

    def test_persistent_call_budget_and_unknown_costs(self):
        path = self.state / "test-budget.json"
        budget = CallBudget(path, 1)
        budget.reserve(); budget.record({"wall_ms": 4.5})
        fresh = CallBudget(path, 1)
        self.assertEqual(fresh.snapshot()["responses_without_known_usage"], 1)
        with self.assertRaisesRegex(RuntimeError, "budget_exhausted"):
            fresh.reserve()
        self.assertEqual(fresh.snapshot()["known_total_tokens"], 0)

    def test_cli_export_and_consistent_backup(self):
        self.runtime.store.append(normalize_event({"event_id": "e1", "event_type": "message"}))
        output = self.root / "events export.jsonl"
        backup = self.root / "database backup.sqlite3"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--state", str(self.state), "export", "--output", str(output)]), 0)
            self.assertEqual(main(["--state", str(self.state), "backup", "--output", str(backup)]), 0)
        self.assertEqual(len(output.read_text().splitlines()), 1)
        copied = Store(backup, self.runtime.key)
        try:
            self.assertTrue(copied.verify_chain(self.runtime.store.checkpoint())["verified"])
        finally:
            copied.close()

    def test_automatic_pages_cover_new_events_across_restart_without_self_receipts(self):
        self.runtime.config["max_analysis_rows"] = 2
        for index in range(5):
            self.runtime.store.append(normalize_event({"event_id": f"fresh-{index}", "event_type": "work"}))
        first = self.runtime.analyze_next_batch()
        self.assertEqual(first["last_seq"], 2)
        # A concurrent source append must not be acknowledged by the first case's tail receipt.
        self.runtime.store.append(normalize_event({"event_id": "arrived-later", "event_type": "work"}))
        self.runtime.close()
        self.runtime = Runtime(self.state, model_enabled=False)
        self.runtime.config["max_analysis_rows"] = 2
        for _ in range(12):
            receipt = self.runtime.analyze_next_batch()
            if receipt["status"] == "idle":
                break
        else:
            self.fail("automatic analysis generated a receipt feedback loop")
        seen = []
        for case in self.runtime.store.cases(limit=100):
            seen.extend(case["evidence_ids"])
        self.assertEqual(sorted(seen), sorted([f"fresh-{i}" for i in range(5)] + ["arrived-later"]))
        count = self.runtime.store.stats()["case_count"]
        self.assertEqual(self.runtime.analyze_next_batch()["status"], "idle")
        self.assertEqual(self.runtime.store.stats()["case_count"], count)


if __name__ == "__main__":
    unittest.main()
