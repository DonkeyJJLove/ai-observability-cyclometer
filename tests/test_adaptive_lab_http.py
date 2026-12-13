"""Owned loopback transport fixtures, not a held-out experiment or AI benchmark."""

from __future__ import annotations

from contextlib import redirect_stderr
from dataclasses import asdict, replace
import http.client
import io
import json
from threading import Event, Thread
import unittest
from unittest import mock

from labs.adaptive_observability import http_service
from labs.adaptive_observability.benchmark import Executor
from labs.adaptive_observability.engine import generate, replay


# Already declared development-only; never a new independent experimental trial.
DEVELOPMENT_SEED = 0


class AdaptiveLabHTTPTests(unittest.TestCase):
    def setUp(self):
        self.server = http_service.LabServer(("127.0.0.1", 0), http_service.Handler)
        self.server.timeout = 0.05
        self.stop = Event()

        def serve():
            while not self.stop.is_set():
                self.server.handle_request()

        self.worker = Thread(target=serve, name="adaptive-lab-http-test", daemon=True)
        self.worker.start()
        self.addCleanup(self.close_server)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close_server(self):
        # All request helpers close their connections in finally. There is no
        # subprocess, background model or unbounded shutdown() wait.
        self.stop.set()
        self.worker.join(timeout=http_service.SOCKET_TIMEOUT_SECONDS + 1)
        self.server.server_close()
        self.assertFalse(self.worker.is_alive(), "loopback fixture did not stop within its bound")

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            data = response.read(2_000_001)
            self.assertLessEqual(len(data), 2_000_000, "response exceeded the harness transport budget")
            return response.status, dict(response.getheaders()), json.loads(data)
        finally:
            connection.close()

    def post(self, payload):
        return self.request("POST", "/replay", json.dumps(payload).encode(),
                            {"Content-Type": "application/json"})

    def test_health_and_valid_envelope_preserve_runtime_trace(self):
        status, headers, health = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["scope"], "synthetic-development-only")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(self.server.socket.getsockname()[0], "127.0.0.1")

        actions = generate(DEVELOPMENT_SEED, steps=6)
        status, headers, result = self.post({"actions": [asdict(action) for action in actions],
                                             "seed": DEVELOPMENT_SEED, "mode": "enforce", "budget": 6})
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(headers["Connection"], "close")
        self.assertEqual(result, replay(actions, mode="enforce", seed=DEVELOPMENT_SEED, budget=6))
        self.assertEqual(len(result["snapshots"]), 7)
        self.assertEqual(result["usage"]["attempts"], 6)
        self.assertEqual([event["sequence"] for event in result["events"]],
                         list(range(1, len(result["events"]) + 1)))
        for action_result in result["results"]:
            phases = [event["phase"] for event in action_result["events"]]
            self.assertEqual(phases[0], "guard")
            self.assertEqual(phases[-1], "observation")
            self.assertTrue(action_result["operation_executed"])
        target = "object:tenant-a/" + actions[-1].resource
        self.assertEqual(result["final_state"][target]["version"], 1)

    def test_denial_trace_crosses_http_without_a_domain_effect(self):
        actions = generate(DEVELOPMENT_SEED, steps=6)
        actions[-1] = replace(actions[-1], actor="reader-a")
        status, _, result = self.post({"actions": [asdict(action) for action in actions],
                                       "seed": DEVELOPMENT_SEED, "mode": "enforce"})
        self.assertEqual(status, 200)
        denied = result["results"][-1]
        self.assertEqual(denied["status"], "blocked")
        self.assertFalse(denied["operation_executed"])
        self.assertEqual(denied["effects"], [])
        self.assertEqual([event["phase"] for event in denied["events"]], ["guard", "observation"])
        self.assertEqual(result["snapshots"][-2], result["snapshots"][-1])
        self.assertEqual(denied["state_before_sha256"], denied["state_after_sha256"])

    def test_invalid_envelopes_fail_without_returning_private_runtime(self):
        invalid = [[], {}, {"actions": "not-a-list"}, {"actions": [], "extra": True},
                   {"actions": [], "seed": True}, {"actions": [], "mode": "invalid"},
                   {"actions": [{"action_id": "invalid", "kind": "unsupported"}]}]
        for payload in invalid:
            with self.subTest(payload=payload):
                status, _, result = self.post(payload)
                self.assertEqual(status, 400)
                self.assertEqual(result, {"error": "invalid_bounded_replay"})
        status, _, result = self.request("POST", "/replay", b'{"actions":[],"actions":[]}',
                                         {"Content-Type": "application/json"})
        self.assertEqual((status, result), (400, {"error": "invalid_bounded_replay"}))
        status, _, result = self.request("POST", "/replay", b"",
                                         {"Content-Type": "text/plain"})
        self.assertEqual((status, result), (415, {"error": "application_json_required"}))

    def test_body_and_action_limits_are_explicit(self):
        # The inclusive byte boundary is exercised with a complete ordinary JSON
        # request. Above it, the declaration alone must be rejected before reads.
        small = b'{"actions":[]}'
        padded = small + b" " * (http_service.MAX_BODY_BYTES - len(small))
        status, _, result = self.request("POST", "/replay", padded,
                                         {"Content-Type": "application/json"})
        self.assertEqual(status, 200)
        self.assertEqual(result["usage"]["attempts"], 0)
        status, _, result = self.request("POST", "/replay", b"",
                                         {"Content-Type": "application/json",
                                          "Content-Length": str(http_service.MAX_BODY_BYTES + 1)})
        self.assertEqual((status, result), (413, {"error": "bounded_body_required"}))
        status, _, result = self.post({"actions": [
            {"action_id": f"bounded-{index}", "kind": "noop"} for index in range(257)]})
        self.assertEqual((status, result), (400, {"error": "invalid_bounded_replay"}))

    def test_cli_and_executor_require_literal_loopback(self):
        with mock.patch.object(http_service, "LabServer") as constructor:
            http_service.main(["--port", "18991"])
            constructor.assert_called_once_with(("127.0.0.1", 18991), http_service.Handler)
        with mock.patch.object(http_service, "LabServer") as constructor, redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                http_service.main(["--host", "0.0.0.0"])
            constructor.assert_not_called()
        for endpoint in ("http://localhost:18991", "http://192.0.2.1:18991",
                         "https://127.0.0.1:18991", "http://user@127.0.0.1:18991",
                         "http://127.0.0.1:18991/extra", "http://127.0.0.1:18991?extra=1"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                Executor(endpoint)
        self.assertEqual(Executor(self.url).endpoint, ("127.0.0.1", self.server.server_port))

    def test_real_executor_accepts_the_96_step_probe_without_truncation(self):
        # One development fixture checks the actual harness response-size limit;
        # this is not the 600-seed sweep or an additional statistical trial.
        executor = Executor(self.url)
        result = executor.run(generate(DEVELOPMENT_SEED, steps=96), seed=DEVELOPMENT_SEED, budget=128)
        self.assertEqual(executor.calls, 1)
        self.assertEqual(len(executor.elapsed), 1)
        self.assertEqual(result["usage"]["attempts"], 96)
        self.assertEqual(len(result["actions"]), 96)
        self.assertEqual(len(result["snapshots"]), 97)
        self.assertTrue(all(item["operation_executed"] for item in result["results"]))


if __name__ == "__main__":
    unittest.main()
