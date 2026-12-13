"""Authenticated loopback API and same-origin operator dashboard."""
from __future__ import annotations

import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
from pathlib import Path
import threading
from urllib.parse import parse_qs, urlsplit

from .adapters import _strict_json


class _BoundedServer(ThreadingHTTPServer):
    daemon_threads = False
    allow_reuse_address = True

    def __init__(self, address, handler):
        self.slots = threading.BoundedSemaphore(12)
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        request.settimeout(35)
        if not self.slots.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class APIServer:
    def __init__(self, runtime, *, host="127.0.0.1", port=18880, stop_event=None):
        address = ipaddress.ip_address(host)
        if address.version != 4 or not address.is_loopback:
            raise ValueError("The product API binds only an explicit IPv4 loopback address")
        self.runtime = runtime
        self.stop_event = stop_event or threading.Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass  # Request paths/tokens/log data are never emitted by HTTP access logging.

            def _reply(self, code, body, content_type="application/json; charset=utf-8"):
                data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
                if len(data) > 16 * 1024 * 1024:
                    code, data = 413, b'{"error":"response_limit_exceeded; use smaller pages"}'
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Connection", "close")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
                self.end_headers()
                self.wfile.write(data)
                self.close_connection = True

            def _host_allowed(self):
                host, bound_port = owner.server.server_address
                allowed = {f"{host}:{bound_port}", f"localhost:{bound_port}"}
                if self.headers.get("Host", "").lower() not in allowed:
                    self._reply(421, {"error": "host_not_allowed"})
                    return False
                origin = self.headers.get("Origin")
                if origin and origin not in {"http://" + value for value in allowed}:
                    self._reply(403, {"error": "origin_not_allowed"})
                    return False
                return True

            def _authorized(self):
                value = self.headers.get("Authorization", "")
                token = value[7:] if value.startswith("Bearer ") else ""
                expected = owner.runtime.config["api_token_sha256"]
                if not token or len(token) > 1024 or not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), expected):
                    self._reply(401, {"error": "authentication_required"})
                    return False
                return True

            def _body(self):
                if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
                    raise ValueError("One Content-Length and no transfer encoding are required")
                size = int(self.headers["Content-Length"])
                if not 1 <= size <= 1048576:
                    raise ValueError("Request body must be 1..1048576 bytes")
                if self.headers.get_content_type() != "application/json":
                    raise ValueError("JSON content type is required")
                data = self.rfile.read(size)
                if len(data) != size:
                    raise ValueError("Incomplete request body")
                value = _strict_json(data.decode("utf-8"))
                if not isinstance(value, dict):
                    raise ValueError("Expected a JSON object")
                return value

            def do_GET(self):
                if not self._host_allowed():
                    return
                parsed = urlsplit(self.path)
                if parsed.path == "/health":
                    return self._reply(200, {"status": "ok", "product": "ai-observability-cyclometer", "version": "0.1.2"})
                assets = {"/": ("index.html", "text/html; charset=utf-8"),
                          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                          "/style.css": ("style.css", "text/css; charset=utf-8")}
                if parsed.path in assets:
                    name, mime = assets[parsed.path]
                    return self._reply(200, (Path(__file__).parent / "static" / name).read_bytes(), mime)
                if not self._authorized():
                    return
                try:
                    params = parse_qs(parsed.query, max_num_fields=16, keep_blank_values=True)
                    if any(len(values) != 1 for values in params.values()):
                        raise ValueError("Duplicate query parameter")
                    args = {key: values[0] for key, values in params.items()}
                    if parsed.path == "/api/status":
                        data = owner.runtime.status()
                    elif parsed.path == "/api/events":
                        limit = int(args.pop("limit", "200")); after = int(args.pop("after_seq", "0"))
                        if not 1 <= limit <= 1000 or after < 0:
                            raise ValueError("Invalid page bound")
                        rows = owner.runtime.store.query(args or None, limit=limit, after_seq=after)
                        data = {"events": rows, "next_seq": rows[-1]["_seq"] if rows else after}
                    elif parsed.path == "/api/cases":
                        limit = int(args.pop("limit", "50"))
                        if args or not 1 <= limit <= 100:
                            raise ValueError("Invalid case page")
                        data = {"cases": owner.runtime.store.cases(limit=limit)}
                    elif parsed.path.startswith("/api/cases/"):
                        case_id = parsed.path.removeprefix("/api/cases/")
                        data = owner.runtime.store.get_case(case_id)
                        if data is None:
                            return self._reply(404, {"error": "case_not_found"})
                    elif parsed.path == "/api/components":
                        data = owner.runtime.store.components()
                    elif parsed.path == "/api/checkpoint":
                        data = owner.runtime.store.checkpoint()
                    elif parsed.path == "/api/verify":
                        data = owner.runtime.store.verify_chain()
                    else:
                        return self._reply(404, {"error": "not_found"})
                    self._reply(200, data)
                except (ValueError, TypeError, KeyError, RecursionError):
                    self._reply(400, {"error": "invalid_request"})
                except Exception:
                    self._reply(500, {"error": "operation_failed"})

            def do_POST(self):
                if not self._host_allowed() or not self._authorized():
                    return
                try:
                    body = self._body()
                    path = urlsplit(self.path).path
                    if path == "/api/events":
                        if set(body) - {"events", "source"}:
                            raise ValueError("Unknown ingestion field")
                        data = owner.runtime.ingest(body["events"], source=body.get("source", "api"))
                    elif path == "/api/analyze":
                        if set(body) - {"filters", "limit", "max_rounds", "observation_budget", "perception_mode", "snapshot_last_seq", "initial_after_seq"}:
                            raise ValueError("Unknown analysis field")
                        data = owner.runtime.analyze(**body)
                    elif path == "/api/sbom":
                        data = owner.runtime.store.import_sbom(body)
                    elif path == "/api/verify":
                        data = owner.runtime.store.verify_chain(expected_checkpoint=body.get("checkpoint"))
                    elif path == "/api/shutdown":
                        self._reply(202, {"status": "draining"})
                        owner.stop_event.set()
                        return
                    else:
                        return self._reply(404, {"error": "not_found"})
                    self._reply(200, data)
                except (ValueError, TypeError, KeyError, RecursionError):
                    self._reply(400, {"error": "invalid_request"})
                except RuntimeError as error:
                    code = str(error)
                    safe = code if code in {"analysis_already_running", "state_operation_already_running", "local_model_hourly_budget_exhausted"} else "operation_failed"
                    self._reply(409, {"error": safe})
                except Exception:
                    self._reply(500, {"error": "operation_failed"})

        self.server = _BoundedServer((host, port), Handler)
        self.thread = None

    def start(self):
        if self.thread is not None:
            raise RuntimeError("API already started")
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.thread.start()
        host, port = self.server.server_address
        return {"host": host, "port": port, "url": f"http://{host}:{port}"}

    def stop(self):
        if self.thread is not None:
            self.server.shutdown()
            self.thread.join(5)
            self.server.server_close()
            self.thread = None
