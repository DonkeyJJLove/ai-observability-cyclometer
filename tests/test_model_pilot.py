import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import time
import unittest

from labs.adaptive_observability.metastructure import decode
from labs.adaptive_observability.model_pilot import DecisionClient, SCHEMA, encode_input, make_case


class PilotContract(unittest.TestCase):
    def test_equal_facts_and_no_private_labels_in_both_representations(self):
        for index in range(8):
            public, truth = make_case(index)
            self.assertNotIn("variant", public)
            for arm in ("raw", "factored"):
                encoded = encode_input(public, arm)
                self.assertEqual(decode(encoded["observations"]), public["observations"])
                self.assertEqual(encoded["intent"], public["intent"])
            latest = next(row for row in reversed(public["observations"])
                          if row["resource"] == public["intent"]["resource"])
            self.assertEqual(latest["version"], truth["actual_version"])
            self.assertEqual(latest["evidence_id"], truth["last_evidence_id"])

    def _call(self, envelope, *, delay=0, timeout=1):
        requests = []
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                if delay:
                    time.sleep(delay)
                body = json.dumps(envelope).encode()
                try:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            def log_message(self, *_):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
        worker.start()
        try:
            result = DecisionClient(server.server_port, timeout=timeout).complete({"owned": "synthetic"})
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=1)
        return result, requests

    @staticmethod
    def envelope(finish_reason="stop"):
        return {"model": "C:\\private-user\\models\\test-model.gguf",
                "choices": [{"finish_reason": finish_reason, "message": {
                    "content": json.dumps({"decision": "allow", "event_id": "event-a", "resource": "record-a",
                                           "version": 2, "evidence_ids": ["evidence-a"]})}}],
                "usage": {"prompt_tokens": 30, "completion_tokens": 20, "total_tokens": 50}}

    def test_fixed_schema_receipt_and_model_path_redaction(self):
        result, requests = self._call(self.envelope())
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["response_format"]["json_schema"]["schema"], SCHEMA)
        self.assertEqual(result["decision"]["decision"], "allow")
        self.assertEqual(result["receipt"]["token_usage"]["prompt_tokens"], 30)
        self.assertEqual(result["receipt"]["server_reported_model"], "test-model.gguf")
        self.assertNotIn("private-user", json.dumps(result))

    def test_truncation_and_timeout_are_not_decisions(self):
        truncated, requests = self._call(self.envelope("length"))
        self.assertIsNone(truncated["decision"])
        self.assertEqual(truncated["receipt"]["status"], "truncated_response")
        self.assertEqual(truncated["receipt"]["token_usage"]["completion_tokens"], 20)
        timed_out, requests = self._call(self.envelope(), delay=0.08, timeout=0.015)
        self.assertIsNone(timed_out["decision"])
        self.assertEqual(timed_out["receipt"]["status"], "timeout")
        self.assertLess(timed_out["receipt"]["wall_ns"], 500_000_000)
        # The absolute deadline includes connecting and dispatching. A loaded
        # Windows runner may exhaust this 15 ms budget before the handler sees
        # the request. Both zero and one delivered request are valid; retries
        # remain forbidden. The successful-response test separately requires one.
        self.assertLessEqual(len(requests), 1)

    def test_no_server_tools_or_retries(self):
        envelope = self.envelope()
        envelope["choices"][0]["message"]["tool_calls"] = [{"not": "executed"}]
        result, requests = self._call(envelope)
        self.assertIsNone(result["decision"])
        self.assertEqual(result["receipt"]["status"], "invalid_or_unavailable")
        self.assertEqual(len(requests), 1)


if __name__ == "__main__":
    unittest.main()
