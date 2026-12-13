"""Real loopback HTTP acceptance for routing and its trust boundary."""

from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
import threading
import time
import unittest
from unittest.mock import patch

from ai_observatory.markers import MarkerCodec
from ai_observatory.provenance import canonical_bytes, verify_event
from ai_observatory.proxy import MARKER_HEADER, TRACE_HEADER, MarkerProxy, _Handler, _Response


KEY = b"test-only-observer-key-32-bytes!!!"
TRUST = {"load-balancer": {"key_hex": KEY.hex(), "actor_kind": "observer", "component_id": "load-balancer"}}


class _BackendServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


@contextmanager
def owned_backend(name="one"):
    records = []
    entered = threading.Event()
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def respond(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            records.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
            if self.path.startswith("/disconnect"):
                self.connection.shutdown(socket.SHUT_RDWR)
                self.connection.close()
                return
            if self.path.startswith("/blocked"):
                entered.set()
                release.wait(3)
            payload = json.dumps({"backend": name, "method": self.command}).encode()
            if self.path.startswith("/oversize"):
                payload = b"x" * 1025
            if self.path.startswith("/redirect"):
                self.send_response(307)
                self.send_header("Location", "/not-followed")
            else:
                self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Connection", "close, X-Upstream-Hop")
            self.send_header("X-Upstream-Hop", "must-not-cross")
            self.send_header(MARKER_HEADER, "forged-backend-marker")
            self.send_header(TRACE_HEADER, "forged-backend-trace")
            if self.path.startswith("/chunked"):
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                self.wfile.write(f"{len(payload):x}\r\n".encode() + payload + b"\r\n0\r\n\r\n")
                return
            if self.path.startswith("/badlength"):
                self.send_header("Content-Length", str(len(payload) + 10))
            else:
                self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if self.path.startswith("/bodyblocked"):
                entered.set()
                release.wait(3)
            if self.path.startswith("/bodydelayed"):
                release.wait(0.2)
            if self.path.startswith("/bodydrip"):
                for byte in payload:
                    if release.wait(0.03):
                        return
                    try:
                        self.wfile.write(bytes((byte,)))
                    except OSError:
                        return
                return
            if self.command != "HEAD":
                try:
                    self.wfile.write(payload)
                except OSError:
                    pass

        do_GET = respond
        do_HEAD = respond
        do_POST = respond

    server = _BackendServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    value = {
        "url": f"http://127.0.0.1:{server.server_port}", "records": records,
        "entered": entered, "release": release,
    }
    try:
        yield value
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=1)


def request(proxy, method="GET", target="/ok", body=None, headers=None):
    client = http.client.HTTPConnection(*proxy.address, timeout=3)
    try:
        client.request(method, target, body=body, headers=headers or {})
        response = client.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        client.close()


def raw_request(proxy, data):
    with socket.create_connection(proxy.address, timeout=3) as client:
        client.sendall(data)
        result = b""
        while True:
            try:
                part = client.recv(65536)
            except ConnectionResetError:
                break
            if not part:
                break
            result += part
        return result


@contextmanager
def observe_upstream_body_read():
    """Signal after response headers have been parsed and the owner released.

    Backend arrival alone does not establish that HTTPConnection has detached
    its Connection: close socket, which was the native shutdown failure phase.
    """
    reading = threading.Event()
    original = _Response.read

    def read(response, *args, **kwargs):
        reading.set()
        return original(response, *args, **kwargs)

    with patch.object(_Response, "read", read):
        yield reading


class MarkerTests(unittest.TestCase):
    def test_roundtrip_tamper_expiry_and_exact_identity(self):
        codec = MarkerCodec(KEY, ttl_seconds=10)
        with patch("ai_observatory.markers.time.time", return_value=1000):
            token = codec.issue("trace-1", "unattributed-client", "backend-1", "baseline")
            verified = codec.verify(token, trace_id="trace-1")
            self.assertTrue(verified["verified"])
            self.assertEqual(verified["backend_id"], "backend-1")
            self.assertEqual(verified["expires_at"], 1010)
            self.assertEqual(codec.verify(token, trace_id="trace-2")["reason"], "trace_mismatch")
            self.assertFalse(MarkerCodec(b"wrong-observer-key-32-bytes!!!!!!").verify(token)["verified"])
            self.assertEqual(MarkerCodec(KEY, issuer="other").verify(token)["reason"], "issuer_mismatch")
            parts = token.split(".")
            raw = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
            raw["bid"] = "backend-2"
            parts[1] = base64.urlsafe_b64encode(canonical_bytes(raw)).rstrip(b"=").decode()
            tampered = codec.verify(".".join(parts))
            self.assertFalse(tampered["verified"])
            self.assertNotIn("backend_id", tampered)
        with patch("ai_observatory.markers.time.time", return_value=1010):
            self.assertEqual(codec.verify(token)["reason"], "expired")
        with patch("ai_observatory.markers.time.time", return_value=999):
            self.assertEqual(codec.verify(token)["reason"], "not_yet_valid")

    def test_untrusted_marker_inputs_are_bounded_and_do_not_raise(self):
        codec = MarkerCodec(KEY)
        for token in (None, {}, [], "", "v2.a.b", "v1.!.$", "a" * 4097, "v1.☃.x", "v1.a.b.c"):
            with self.subTest(token=str(token)[:30]):
                self.assertFalse(codec.verify(token)["verified"])
        for label in ("", "hello world", "bad\r\nlabel", "x" * 129):
            with self.assertRaises(ValueError):
                codec.issue(label, "actor", "backend")
        with self.assertRaises(ValueError):
            MarkerCodec(b"short")

    def test_valid_mac_does_not_make_invalid_schema_or_time_valid(self):
        codec = MarkerCodec(KEY)

        def signed(claims):
            encoded = base64.urlsafe_b64encode(canonical_bytes(claims)).rstrip(b"=").decode()
            message = "v1." + encoded
            digest = hmac.new(KEY, b"ai-observatory/routing-marker/v1\x00" + message.encode(), hashlib.sha256).digest()
            return message + "." + base64.urlsafe_b64encode(digest).rstrip(b"=").decode()

        claims = {"v": 1, "iss": "load-balancer", "tid": "trace", "aid": "actor", "bid": "backend", "coh": "baseline", "iat": 100, "exp": 200}
        with patch("ai_observatory.markers.time.time", return_value=150):
            for changes in ({"admin": True}, {"v": True}, {"iat": True}, {"exp": 100}, {"exp": 999999}, {"bid": "bad label"}):
                self.assertFalse(codec.verify(signed({**claims, **changes}))["verified"])


class ProxyTests(unittest.TestCase):
    def test_real_post_overwrites_trust_headers_and_signs_metadata_only(self):
        events = []
        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, events.append) as proxy:
            status, headers, body = request(proxy, "POST", "/chat?api_key=URL_PRIVATE", b"PRIVATE_BODY", {
                "Host": "untrusted.example", "Authorization": "Bearer AUTH_PRIVATE",
                "Cookie": "session=COOKIE_PRIVATE", MARKER_HEADER: "forged-client-marker",
                TRACE_HEADER: "forged-client-trace", "X-AIOC-Actor": "claimed-ai",
                "traceparent": "forged-traceparent", "Connection": "close, X-Remove-Me",
                "X-Remove-Me": "hidden-hop", "Proxy-Authorization": "Basic PROXY_PRIVATE",
            })
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["backend"], "one")
            self.assertEqual(len(backend["records"]), 1)
            observed = backend["records"][0]
            self.assertEqual(observed["body"], b"PRIVATE_BODY")
            self.assertEqual(observed["headers"]["Authorization"], "Bearer AUTH_PRIVATE")
            self.assertEqual(observed["headers"]["Host"], backend["url"].removeprefix("http://"))
            for key in ("X-AIOC-Actor", "traceparent", "X-Remove-Me", "Proxy-Authorization"):
                self.assertNotIn(key, observed["headers"])
            self.assertNotIn("X-Upstream-Hop", headers)
            self.assertNotEqual(headers[TRACE_HEADER], "forged-client-trace")
            self.assertNotEqual(headers[TRACE_HEADER], "forged-backend-trace")
            self.assertEqual(observed["headers"][TRACE_HEADER], headers[TRACE_HEADER])
            self.assertEqual(observed["headers"][MARKER_HEADER], headers[MARKER_HEADER])
            claims = proxy.codec.verify(headers[MARKER_HEADER], trace_id=headers[TRACE_HEADER])
            self.assertTrue(claims["verified"])
            self.assertEqual(claims["actor_id"], "unattributed-client")
            self.assertEqual([event["event_type"] for event in events], ["http.route", "http.response"])
            self.assertEqual(events[1]["parent_id"], events[0]["event_id"])
            for event in events:
                self.assertTrue(verify_event(event, TRUST)["verified"])
                self.assertEqual(verify_event(event, TRUST)["actor_kind"], "observer")
                self.assertEqual(event["trace_id"], headers[TRACE_HEADER])
                self.assertEqual(event["attributes"]["marker"], claims)
                self.assertEqual(event["actor_id"], "unattributed-client")
            serialized = json.dumps(events)
            for secret in ("PRIVATE_BODY", "AUTH_PRIVATE", "COOKIE_PRIVATE", "URL_PRIVATE", "PROXY_PRIVATE", "claimed-ai", headers[MARKER_HEADER]):
                self.assertNotIn(secret, serialized)
            self.assertTrue(events[0]["attributes"]["ingress_marker_overwritten"])
            self.assertEqual(proxy.stats()["event_sink_errors"], 0)

    def test_round_robin_records_actual_backend_and_distinct_traces(self):
        events = []
        with owned_backend("one") as one, owned_backend("two") as two, MarkerProxy([one["url"], two["url"]], KEY, events.append, cohort="canary") as proxy:
            replies = [request(proxy) for _ in range(4)]
            self.assertEqual([json.loads(item[2])["backend"] for item in replies], ["one", "two", "one", "two"])
            self.assertEqual(len({item[1][TRACE_HEADER] for item in replies}), 4)
            claims = [proxy.codec.verify(item[1][MARKER_HEADER]) for item in replies]
            self.assertEqual(claims[0]["backend_id"], claims[2]["backend_id"])
            self.assertNotEqual(claims[0]["backend_id"], claims[1]["backend_id"])
            self.assertTrue(all(item["cohort"] == "canary" for item in claims))
            self.assertEqual(sorted(proxy.stats()["routing"].values()), [2, 2])

    def test_trace_hash_marker_identifies_the_actual_backend(self):
        with owned_backend("one") as one, owned_backend("two") as two, MarkerProxy([one["url"], two["url"]], KEY, lambda e: None, policy="trace_hash", cohort="sample-a") as proxy:
            info = proxy.start()
            identities = {"one": info["backends"][0]["backend_id"], "two": info["backends"][1]["backend_id"]}
            for _ in range(4):
                status, headers, body = request(proxy)
                self.assertEqual(status, 200)
                claims = proxy.codec.verify(headers[MARKER_HEADER], trace_id=headers[TRACE_HEADER])
                self.assertTrue(claims["verified"])
                self.assertEqual(claims["backend_id"], identities[json.loads(body)["backend"]])
                self.assertEqual(claims["cohort"], "sample-a")

    def test_redirect_is_returned_without_following(self):
        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, lambda e: None) as proxy:
            status, headers, _ = request(proxy, target="/redirect")
            self.assertEqual(status, 307)
            self.assertEqual(headers["Location"], "/not-followed")
            self.assertEqual(len(backend["records"]), 1)

    def test_backend_path_prefix_and_ambient_proxy_variables(self):
        with owned_backend() as backend:
            with patch.dict("os.environ", {"HTTP_PROXY": "http://127.0.0.1:1", "http_proxy": "http://127.0.0.1:1", "ALL_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""}):
                with MarkerProxy([backend["url"] + "/base/"], KEY, lambda e: None) as proxy:
                    self.assertEqual(request(proxy, target="/chat?q=1")[0], 200)
                    self.assertEqual(backend["records"][0]["path"], "/base/chat?q=1")

    def test_chunked_response_is_bounded_decoded_and_reframed(self):
        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, lambda e: None) as proxy:
            status, headers, body = request(proxy, target="/chunked")
            self.assertEqual(status, 200)
            self.assertNotIn("Transfer-Encoding", headers)
            self.assertEqual(int(headers["Content-Length"]), len(body))

    def test_head_preserves_resource_length_without_sending_a_body(self):
        events = []
        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, events.append) as proxy:
            status, headers, body = request(proxy, "HEAD")
            self.assertEqual(status, 200)
            self.assertGreater(int(headers["Content-Length"]), 0)
            self.assertEqual(body, b"")
            self.assertEqual(events[-1]["attributes"]["response_body_bytes"], 0)

    def test_disconnected_post_is_not_retried(self):
        events = []
        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, events.append) as proxy:
            status, headers, body = request(proxy, "POST", "/disconnect", b"one effect")
            self.assertEqual(status, 502)
            self.assertEqual(json.loads(body)["error"], "upstream_unavailable")
            self.assertEqual(len(backend["records"]), 1)
            self.assertEqual(events[-1]["event_type"], "http.error")
            self.assertTrue(verify_event(events[-1], TRUST)["verified"])
            self.assertTrue(proxy.codec.verify(headers[MARKER_HEADER])["verified"])

    def test_absolute_upstream_deadline_and_no_retry(self):
        events = []
        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, events.append, timeout=0.15) as proxy:
            started = time.monotonic()
            status, _, body = request(proxy, "POST", "/blocked", b"one effect")
            self.assertEqual(status, 504)
            self.assertLess(time.monotonic() - started, 1)
            self.assertEqual(json.loads(body)["error"], "upstream_timeout")
            self.assertEqual(len(backend["records"]), 1)
            self.assertEqual(events[-1]["outcome"], "upstream_timeout")
            backend["release"].set()

    def test_delayed_body_survives_multiple_cancellation_poll_slices(self):
        events = []
        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, events.append, timeout=1) as proxy:
            started = time.monotonic()
            status, _, body = request(proxy, target="/bodydelayed")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {"backend": "one", "method": "GET"})
            self.assertGreaterEqual(time.monotonic() - started, 0.15)
            self.assertEqual(len(backend["records"]), 1)
            self.assertEqual(events[-1]["event_type"], "http.response")

    def test_drip_body_cannot_extend_absolute_deadline_or_retry(self):
        events = []
        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, events.append, timeout=0.18) as proxy:
            started = time.monotonic()
            status, _, body = request(proxy, target="/bodydrip")
            self.assertEqual(status, 504)
            self.assertLess(time.monotonic() - started, 1)
            self.assertEqual(json.loads(body)["error"], "upstream_timeout")
            self.assertEqual(len(backend["records"]), 1)
            self.assertEqual(events[-1]["outcome"], "upstream_timeout")
            backend["release"].set()

    def test_request_and_response_size_limits_and_incomplete_body(self):
        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, lambda e: None, max_body_bytes=64) as proxy:
            self.assertEqual(request(proxy, "POST", body=b"x" * 65)[0], 413)
            self.assertEqual(len(backend["records"]), 0)
            status, _, body = request(proxy, target="/oversize")
            self.assertEqual(status, 502)
            self.assertEqual(json.loads(body)["error"], "upstream_body_too_large")
            status, _, body = request(proxy, target="/badlength")
            self.assertEqual(status, 502)
            self.assertEqual(json.loads(body)["error"], "upstream_incomplete_body")

    def test_ambiguous_request_framing_and_absolute_targets_are_rejected(self):
        cases = (
            b"POST / HTTP/1.1\r\nHost: local\r\nContent-Length: 1\r\nContent-Length: 1\r\n\r\nx",
            b"POST / HTTP/1.1\r\nHost: local\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
            b"GET http://127.0.0.1:1/ HTTP/1.1\r\nHost: local\r\n\r\n",
            b"GET //127.0.0.1:1/ HTTP/1.1\r\nHost: local\r\n\r\n",
            b"POST / HTTP/1.1\r\nHost: local\r\nContent-Length: +1\r\n\r\nx",
        )
        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, lambda e: None) as proxy:
            for data in cases:
                with self.subTest(data=data[:60]):
                    result = raw_request(proxy, data)
                    self.assertTrue(result.startswith(b"HTTP/1.1 400"), result[:100])
            self.assertEqual(len(backend["records"]), 0)

    def test_expect_header_oversize_header_and_tunnel_are_rejected(self):
        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, lambda e: None) as proxy:
            result = raw_request(proxy, b"POST / HTTP/1.1\r\nHost: local\r\nExpect: 100-continue\r\nContent-Length: 10000000\r\n\r\n")
            self.assertTrue(result.startswith(b"HTTP/1.1 417"))
            result = raw_request(proxy, b"GET / HTTP/1.1\r\nHost: local\r\nX-Large: " + b"x" * 9000 + b"\r\n\r\n")
            self.assertTrue(result.startswith(b"HTTP/1.1 431"))
            self.assertEqual(request(proxy, "CONNECT", "127.0.0.1:1")[0], 405)
            self.assertEqual(request(proxy, "TRACE")[0], 405)
            self.assertEqual(len(backend["records"]), 0)

    def test_incomplete_header_and_body_deadlines_prevent_dispatch(self):
        events = []
        timeout_recorded = threading.Event()

        def sink(event):
            events.append(event)
            if event["outcome"] == "client_header_timeout":
                timeout_recorded.set()

        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, sink, timeout=0.1) as proxy:
            with socket.create_connection(proxy.address, timeout=2) as client:
                client.sendall(b"GET / HTTP/1.1\r\nX-Slow: partial")
                self.assertEqual(client.recv(1024), b"")
            self.assertTrue(timeout_recorded.wait(1))
            result = raw_request(proxy, b"POST / HTTP/1.1\r\nHost: local\r\nContent-Length: 20\r\n\r\nx")
            self.assertTrue(result.startswith(b"HTTP/1.1 408"))
            self.assertTrue(any(event["outcome"] == "client_body_timeout" for event in events))
            self.assertEqual(len(backend["records"]), 0)

    def test_failed_initial_event_write_prevents_dispatch(self):
        def failing_sink(event):
            raise RuntimeError("private sink details")

        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, failing_sink) as proxy:
            status, _, body = request(proxy, "POST", body=b"effect")
            self.assertEqual(status, 503)
            self.assertEqual(json.loads(body)["error"], "observation_sink_unavailable")
            self.assertNotIn(b"private sink", body)
            self.assertEqual(len(backend["records"]), 0)
            self.assertGreater(proxy.stats()["event_sink_errors"], 0)

    def test_concurrent_admission_is_bounded(self):
        results = []
        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, lambda e: None, max_inflight=1, timeout=2) as proxy:
            first = threading.Thread(target=lambda: results.append(request(proxy, target="/blocked")))
            first.start()
            try:
                self.assertTrue(backend["entered"].wait(1))
                self.assertEqual(request(proxy)[0], 503)
                self.assertEqual(proxy.stats()["active"], 1)
                self.assertEqual(proxy.stats()["overloaded"], 1)
            finally:
                backend["release"].set()
                first.join(timeout=2)
            self.assertFalse(first.is_alive())
            self.assertEqual(results[0][0], 200)
            self.assertEqual(len(backend["records"]), 1)

    def test_overload_response_survives_request_arriving_after_half_close(self):
        results, events = [], []
        drain_started = threading.Event()

        class DrainProbe:
            def __init__(self, raw):
                self.raw = raw

            def __getattr__(self, name):
                return getattr(self.raw, name)

            def recv(self, size):
                drain_started.set()
                return self.raw.recv(size)

        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, events.append, max_inflight=1, timeout=2) as proxy:
            original_overload = proxy._overload
            first = threading.Thread(target=lambda: results.append(request(proxy, target="/blocked")))
            first.start()
            try:
                self.assertTrue(backend["entered"].wait(1))
                with patch.object(proxy, "_overload", lambda connection: original_overload(DrainProbe(connection))):
                    with socket.create_connection(proxy.address, timeout=2) as client:
                        self.assertTrue(drain_started.wait(1))
                        client.sendall(b"GET /must-not-dispatch HTTP/1.1\r\n")
                        client.sendall(b"Host: local\r\nConnection: close\r\n\r\n")
                        client.shutdown(socket.SHUT_WR)
                        response = http.client.HTTPResponse(client)
                        try:
                            response.begin()
                            self.assertEqual(response.status, 503)
                            self.assertEqual(json.loads(response.read()), {"error": "concurrency_limit"})
                        finally:
                            response.close()
                self.assertEqual(proxy.stats()["active"], 1)
                self.assertEqual(proxy.stats()["overloaded"], 1)
                self.assertEqual(len(backend["records"]), 1)
                refusals = [event for event in events if event["outcome"] == "concurrency_limit"]
                self.assertEqual(len(refusals), 1)
                self.assertTrue(verify_event(refusals[0], TRUST)["verified"])
            finally:
                backend["release"].set()
                first.join(timeout=2)
            self.assertFalse(first.is_alive())
            self.assertEqual(results[0][0], 200)

    def test_overload_drain_has_shared_deadline_byte_limit_and_stop_check(self):
        for boundary in ("deadline", "bytes", "stop"):
            with self.subTest(boundary=boundary):
                clock = [0.0]
                proxy = MarkerProxy(["http://127.0.0.1:1"], KEY, lambda e: None)

                class Incoming:
                    def __init__(self):
                        self.received = 0
                        self.reads = 0
                        self.shutdown_modes = []

                    def settimeout(self, value):
                        self.timeout = value

                    def sendall(self, packet):
                        if boundary == "deadline":
                            clock[0] += 0.20

                    def shutdown(self, how):
                        self.shutdown_modes.append(how)
                        if boundary == "stop":
                            proxy._stopping.set()

                    def recv(self, size):
                        self.reads += 1
                        if self.reads > 100:
                            raise AssertionError("overload drain did not terminate")
                        if boundary == "deadline":
                            clock[0] += self.timeout
                        self.received += size
                        return b"x" * size

                incoming = Incoming()
                with patch("ai_observatory.proxy.time.monotonic", side_effect=lambda: clock[0]):
                    proxy._overload(incoming)
                self.assertEqual(incoming.shutdown_modes, [socket.SHUT_WR])
                if boundary == "deadline":
                    self.assertLessEqual(clock[0], 0.25)
                    self.assertEqual(incoming.reads, 1)
                elif boundary == "bytes":
                    self.assertEqual(incoming.received, 65536)
                else:
                    self.assertEqual(incoming.reads, 0)

    def test_stop_interrupts_upstream_body_wait_and_is_idempotent(self):
        outcomes = []

        def pending(proxy):
            try:
                outcomes.append(request(proxy, target="/bodyblocked"))
            except (OSError, http.client.HTTPException):
                outcomes.append("closed")

        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, lambda e: None, timeout=2) as proxy, observe_upstream_body_read() as reading:
            first = threading.Thread(target=pending, args=(proxy,))
            first.start()
            try:
                self.assertTrue(backend["entered"].wait(1))
                self.assertTrue(reading.wait(1))
                started = time.monotonic()
                proxy.stop()
                self.assertLess(time.monotonic() - started, 1)
                first.join(timeout=1)
                self.assertFalse(first.is_alive())
                self.assertFalse(proxy.stats()["running"])
                self.assertEqual(proxy.stats()["active"], 0)
                proxy.stop()
            finally:
                backend["release"].set()
                first.join(timeout=3)

    def test_stop_cancellation_does_not_depend_on_socket_shutdown_wakeup(self):
        outcomes = []
        events = []

        def pending(proxy):
            try:
                outcomes.append(request(proxy, target="/bodyblocked"))
            except (OSError, http.client.HTTPException):
                outcomes.append("closed")

        with owned_backend() as backend, MarkerProxy([backend["url"]], KEY, events.append, timeout=2) as proxy, observe_upstream_body_read() as reading:
            first = threading.Thread(target=pending, args=(proxy,))
            first.start()
            try:
                self.assertTrue(backend["entered"].wait(1))
                self.assertTrue(reading.wait(1))
                # Model an OS that does not wake a blocked timed socket read
                # on cross-thread shutdown. Cancellation must still join the
                # handler before the two-second request timeout expires.
                with patch("ai_observatory.proxy._close_socket", return_value=None):
                    started = time.monotonic()
                    proxy.stop()
                    self.assertLess(time.monotonic() - started, 1)
                first.join(timeout=1)
                self.assertFalse(first.is_alive())
                self.assertEqual(proxy.stats()["active"], 0)
                self.assertFalse(proxy.stats()["running"])
                self.assertEqual(events[-1]["outcome"], "proxy_stopping")
                self.assertEqual(len(backend["records"]), 1)
                proxy.stop()
            finally:
                backend["release"].set()
                first.join(timeout=3)

    def test_stop_interrupts_incomplete_ingress_without_dispatch(self):
        stages = (
            ("parse_request", b"GET / HTTP/1.1\r\nX-Slow: partial"),
            ("_read_body", b"POST / HTTP/1.1\r\nHost: local\r\nContent-Length: 20\r\n\r\nx"),
        )
        for method, payload in stages:
            with self.subTest(stage=method), owned_backend() as backend, MarkerProxy([backend["url"]], KEY, lambda e: None, timeout=2) as proxy:
                entered = threading.Event()
                original = getattr(_Handler, method)

                def blocked(handler, *args, **kwargs):
                    entered.set()
                    return original(handler, *args, **kwargs)

                with patch.object(_Handler, method, blocked), socket.create_connection(proxy.address, timeout=3) as client:
                    client.sendall(payload)
                    self.assertTrue(entered.wait(1))
                    with patch("ai_observatory.proxy._close_socket", return_value=None):
                        started = time.monotonic()
                        proxy.stop()
                        self.assertLess(time.monotonic() - started, 1)
                    self.assertEqual(proxy.stats()["active"], 0)
                    self.assertFalse(proxy.stats()["running"])
                    self.assertEqual(len(backend["records"]), 0)
                    proxy.stop()

    def test_configuration_rejects_nonloopback_and_invalid_bounds(self):
        bad_urls = (
            "http://example.org:8080", "http://192.0.2.1:8080", "http://0.0.0.0:8080",
            "https://127.0.0.1:8080", "http://user:password@127.0.0.1:8080",
            "http://127.0.0.1:8080/?token=private", "http://127.0.0.1:8080/#fragment",
            "http://127.0.0.1:8080\r\n", "http://127.0.0.1:0", "file:///tmp/data",
        )
        for value in bad_urls:
            with self.subTest(url=value), self.assertRaises(ValueError):
                MarkerProxy([value], KEY, lambda e: None)
        for options in ({"host": "0.0.0.0"}, {"timeout": float("nan")}, {"timeout": 0}, {"max_inflight": 0}, {"max_body_bytes": 0}, {"cohort": "bad label"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                MarkerProxy(["http://127.0.0.1:8080"], KEY, lambda e: None, **options)


if __name__ == "__main__":
    unittest.main()
