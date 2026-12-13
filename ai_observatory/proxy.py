"""Bounded HTTP routing for explicitly configured loopback services.

This module makes real requests, records signed observations, and never retries
an upstream request.  It is a local HTTP/1.x instrument, not an Internet edge
proxy or a means to establish AI authorship from network behavior.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import errno
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
import math
import re
import select
import socket
import socketserver
import threading
import time
from urllib.parse import urlsplit
import uuid

from .events import normalize_event
from .markers import MarkerCodec, _key, _label
from .provenance import sign_event


MARKER_HEADER = "X-AIOC-Marker"
TRACE_HEADER = "X-AIOC-Trace"
COMPONENT_ID = "load-balancer"
ACTOR_ID = "unattributed-client"
_MAX_HEADERS = 32768
_MAX_HEADER_LINE = 8192
_MAX_TARGET = 8192
_IO_POLL_INTERVAL = 0.05
_OVERLOAD_IO_TIMEOUT = 0.25
_MAX_OVERLOAD_DRAIN_BYTES = 65536
_TOKEN = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+\Z", re.ASCII)
_METHOD = re.compile(r"[A-Z]{1,16}\Z", re.ASCII)
_DIGITS = re.compile(r"[0-9]{1,20}\Z", re.ASCII)
_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "proxy-connection", "te", "trailer", "transfer-encoding", "upgrade",
}
_INTERNAL = {
    "host", "content-length", "forwarded", "via", "traceparent", "tracestate",
    "baggage", "x-request-id", "x-correlation-id", "x-real-ip",
}


def _loopback(host: str) -> str:
    if host == "localhost":
        return "127.0.0.1"
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ValueError("only literal loopback addresses or localhost are permitted") from exc
    if not address.is_loopback or "%" in host:
        raise ValueError("only loopback addresses are permitted")
    return str(address)


@dataclass(frozen=True)
class _Backend:
    backend_id: str
    host: str
    port: int
    prefix: str
    authority: str
    url: str


def _backend(value: str) -> _Backend:
    if not isinstance(value, str) or not value or len(value) > 2048:
        raise ValueError("backend must be an HTTP loopback URL of at most 2048 characters")
    if any(ord(char) <= 32 or ord(char) >= 127 for char in value) or "\\" in value:
        raise ValueError("backend URL contains unsupported characters")
    try:
        parsed = urlsplit(value)
        if parsed.scheme != "http" or not parsed.hostname:
            raise ValueError("backend must use http://")
        if parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
            raise ValueError("backend credentials, query strings and fragments are not permitted")
        host = _loopback(parsed.hostname)
        port = parsed.port if parsed.port is not None else 80
        if not 1 <= port <= 65535:
            raise ValueError("backend port must be from 1 to 65535")
        prefix = parsed.path.rstrip("/")
        if prefix and (not prefix.startswith("/") or prefix.startswith("//")):
            raise ValueError("backend path must be an origin path")
    except (ValueError, TypeError) as exc:
        raise ValueError(f"invalid backend URL: {exc}") from exc
    authority = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    canonical = f"http://{authority}{prefix}"
    identity = "backend-" + hashlib.sha256(canonical.encode("ascii")).hexdigest()[:16]
    return _Backend(identity, host, port, prefix, authority, canonical)


def _close_socket(connection: socket.socket | None) -> None:
    if connection is None:
        return
    try:
        connection.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        connection.close()
    except OSError:
        pass


class _InterruptibleReader(io.RawIOBase):
    """Keep cancellation below BufferedReader and retain the socket's I/O lease.

    A SocketIO timeout poisons later reads. The underlying socket therefore stays
    nonblocking; short readiness waits happen here, and would-block never escapes
    into HTTPResponse's buffered parser.
    """

    def __init__(self, transport):
        super().__init__()
        self._transport = transport
        self._lease = transport.raw.makefile("rb", buffering=0)

    def readable(self):
        return True

    def fileno(self):
        return self._lease.fileno()

    def readinto(self, buffer):
        self._checkClosed()
        if not len(buffer):
            return 0
        deadline = self._transport.operation_deadline()
        while True:
            self._transport.wait_ready(reading=True, deadline=deadline)
            try:
                count = self._lease.readinto(buffer)
            except (BlockingIOError, InterruptedError):
                continue
            if count is not None:
                return count

    def close(self):
        try:
            self._lease.close()
        finally:
            super().close()


class _InterruptibleSocket:
    """Nonblocking socket operations with a portable cancellation polling bound."""

    def __init__(self, raw, *, stopping, timeout=None, deadline=None):
        self.raw = raw
        self._stopping = stopping
        self._cancelled = threading.Event()
        self._timeout = timeout
        self._deadline = deadline
        raw.setblocking(False)

    def settimeout(self, value):
        # This is a logical operation timeout; the OS socket remains nonblocking.
        self._timeout = value

    def gettimeout(self):
        return self._timeout

    def set_deadline(self, value):
        self._deadline = value

    def operation_deadline(self):
        local = time.monotonic() + self._timeout if self._timeout is not None else None
        if self._deadline is None:
            return local
        return self._deadline if local is None else min(local, self._deadline)

    def wait_ready(self, *, reading, deadline):
        while True:
            if self._stopping.is_set() or self._cancelled.is_set():
                raise ConnectionAbortedError("socket operation cancelled")
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                raise TimeoutError("socket operation deadline")
            wait = _IO_POLL_INTERVAL if remaining is None else min(_IO_POLL_INTERVAL, remaining)
            try:
                readable, writable, exceptional = select.select(
                    [self.raw] if reading else [], [] if reading else [self.raw], [self.raw], wait)
            except InterruptedError:
                continue
            if self._stopping.is_set() or self._cancelled.is_set():
                raise ConnectionAbortedError("socket operation cancelled")
            if exceptional:
                error = self.raw.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                raise OSError(error or errno.EIO, "socket readiness failure")
            if readable or writable:
                return

    def sendall(self, data):
        view = memoryview(data)
        deadline = self.operation_deadline()
        while view:
            self.wait_ready(reading=False, deadline=deadline)
            try:
                sent = self.raw.send(view)
            except (BlockingIOError, InterruptedError):
                continue
            if sent <= 0:
                raise ConnectionError("socket closed while sending")
            view = view[sent:]

    def makefile(self, mode="rb", buffering=None):
        if mode != "rb":
            raise ValueError("only a binary response reader is supported")
        reader = _InterruptibleReader(self)
        if buffering == 0:
            return reader
        size = io.DEFAULT_BUFFER_SIZE if buffering is None or buffering < 0 else buffering
        return io.BufferedReader(reader, buffer_size=size)

    def shutdown(self, how):
        self._cancelled.set()
        self.raw.shutdown(how)

    def close(self):
        # HTTPConnection may release its owner after Connection: close headers.
        # The reader's makefile lease still owns the live descriptor. Normal
        # owner release must not cancel that response; shutdown is cancellation.
        self.raw.close()

    def __getattr__(self, name):
        return getattr(self.raw, name)


class _HeaderReader:
    """Apply local byte bounds without modifying http.client's global limits."""

    def __init__(self, stream):
        self.stream = stream
        self.total = 0

    def readline(self, limit=-1):
        bound = _MAX_HEADER_LINE + 1 if limit < 0 else min(limit, _MAX_HEADER_LINE + 1)
        data = self.stream.readline(bound)
        self.total += len(data)
        if len(data) > _MAX_HEADER_LINE:
            raise http.client.LineTooLong("header line")
        if self.total > _MAX_HEADERS:
            raise http.client.HTTPException("headers exceed byte limit")
        return data

    def __getattr__(self, name):
        return getattr(self.stream, name)


class _Response(http.client.HTTPResponse):
    def begin(self):
        stream = self.fp
        self.fp = _HeaderReader(stream)
        try:
            return super().begin()
        finally:
            self.fp = stream


class _Connection(http.client.HTTPConnection):
    def __init__(self, *args, stopping, deadline, **kwargs):
        super().__init__(*args, **kwargs)
        self._stopping = stopping
        self._deadline = deadline

    def connect(self):
        # All hosts have already been canonicalized to numeric loopback
        # addresses.  Expose the socket before connect so stop/deadline can
        # interrupt even a full local listener backlog, without DNS lookup.
        family = socket.AF_INET6 if ":" in self.host else socket.AF_INET
        raw = socket.socket(family, socket.SOCK_STREAM)
        self.sock = _InterruptibleSocket(raw, stopping=self._stopping, timeout=self.timeout, deadline=self._deadline)
        result = raw.connect_ex((self.host, self.port))
        in_progress = {errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EALREADY, errno.EINTR, 10035, 10036, 10037}
        if result in in_progress:
            self.sock.wait_ready(reading=False, deadline=self._deadline)
            result = raw.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        if result:
            raise OSError(result, "upstream connect failed")


def _filtered_headers(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    nominated = set()
    total = 0
    for name, value in pairs:
        total += len(name) + len(value) + 4
        if not _TOKEN.fullmatch(name) or any(c in value for c in "\r\n\x00"):
            raise ValueError("invalid header syntax")
        if name.lower() == "connection":
            nominated.update(part.strip().lower() for part in value.split(","))
    if total > _MAX_HEADERS:
        raise ValueError("headers exceed byte limit")
    result = []
    for name, value in pairs:
        lower = name.lower()
        if lower in _HOP or lower in _INTERNAL or lower in nominated:
            continue
        if lower.startswith(("x-aioc-", "x-forwarded-", "x-b3-")):
            continue
        result.append((name, value))
    return result


class _ProxyServer(ThreadingHTTPServer):
    daemon_threads = False
    block_on_close = True
    allow_reuse_address = True

    def __init__(self, address, owner):
        self.owner = owner
        self.address_family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET
        self.request_queue_size = min(128, max(8, owner.max_inflight * 2))
        self._admission = threading.BoundedSemaphore(owner.max_inflight)
        super().__init__(address, _Handler)

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name = self.server_address[0]
        self.server_port = self.server_address[1]

    def process_request(self, request, client_address):
        if self.owner._stopping.is_set() or not self._admission.acquire(blocking=False):
            self.owner._overload(request)
            self.shutdown_request(request)
            return
        with self.owner._lock:
            self.owner._clients.add(request)
            self.owner._counters["active"] += 1
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._release(request)
            raise

    def _release(self, request):
        with self.owner._lock:
            self.owner._clients.discard(request)
            self.owner._counters["active"] -= 1
        self._admission.release()

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._release(request)

    def handle_error(self, request, client_address):
        # Exceptions can contain headers or upstream payloads.  Persist only a
        # bounded category through the signed event path, never a traceback.
        self.owner._increment("handler_errors")


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "AIObservatory"
    sys_version = ""

    def setup(self):
        # Header timer owns the initial absolute deadline. Body/read/write phases
        # set their own bounded operation timeout after parsing headers.
        self.request = _InterruptibleSocket(self.request, stopping=self.server.owner._stopping)
        self._trace_id = uuid.uuid4().hex
        self._started = time.monotonic()
        self._route_id = None
        self._marker = None
        self._marker_claims = None
        self._attributes = {}
        super().setup()
        self._headers_done = threading.Event()
        self._headers_expired = threading.Event()
        self._header_timer = threading.Timer(self.server.owner.timeout, self._expire_headers)
        self._header_timer.daemon = True
        self._header_timer.start()

    def finish(self):
        self._headers_done.set()
        self._header_timer.cancel()
        super().finish()

    def _expire_headers(self):
        if self._headers_done.is_set():
            return
        self._headers_expired.set()
        _close_socket(self.connection)
        owner = self.server.owner
        if not owner._stopping.is_set():
            owner._increment("rejected")
            owner._emit(
                "http.error", "read_request", "client_header_timeout", self._trace_id,
                {"error_code": "client_header_timeout", "status_code": 408},
                duration_ms=(time.monotonic() - self._started) * 1000,
            )

    def parse_request(self):
        stream = self.rfile
        self.rfile = _HeaderReader(stream)
        try:
            parsed = super().parse_request()
        finally:
            self.rfile = stream
            self.close_connection = True
            self._headers_done.set()
            self._header_timer.cancel()
            self.connection.settimeout(self.server.owner.timeout)
        return parsed and not self._headers_expired.is_set()

    def log_message(self, format, *args):
        return

    def handle_expect_100(self):
        self._reject(417, "expectation_not_supported")
        return False

    def send_error(self, code, message=None, explain=None):
        category = {
            400: "bad_request", 405: "method_not_allowed", 408: "client_timeout",
            413: "request_body_too_large", 414: "request_target_too_long",
            417: "expectation_not_supported", 431: "request_headers_too_large",
            501: "method_not_allowed", 505: "http_version_not_supported",
        }.get(int(code), "request_rejected")
        self._reject(405 if int(code) == 501 else int(code), category)

    def _metadata(self):
        method = getattr(self, "command", "") or ""
        return {"method": method if _METHOD.fullmatch(method) else "UNKNOWN"}

    def _error(self, status, reason, *, rejected=False):
        owner = self.server.owner
        owner._increment("rejected" if rejected else "errors")
        attributes = {**self._metadata(), **self._attributes, "error_code": reason, "status_code": status}
        owner._emit(
            "http.error", "reject_request" if rejected else "forward_request", reason,
            self._trace_id, attributes, marker=self._marker_claims,
            parent_id=self._route_id, duration_ms=(time.monotonic() - self._started) * 1000,
        )
        body = json.dumps({"error": reason, "trace_id": self._trace_id}, separators=(",", ":")).encode("utf-8")
        try:
            self.send_response_only(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store")
            self.send_header(TRACE_HEADER, self._trace_id)
            if self._marker:
                self.send_header(MARKER_HEADER, self._marker)
            self.end_headers()
            if getattr(self, "command", None) != "HEAD":
                self.wfile.write(body)
        except (OSError, ValueError):
            pass
        self.close_connection = True

    def _reject(self, status, reason):
        self._error(status, reason, rejected=True)

    def _read_body(self, length):
        chunks = []
        remaining = length
        deadline = time.monotonic() + self.server.owner.timeout
        self.connection.set_deadline(deadline)
        try:
            while remaining:
                time_left = deadline - time.monotonic()
                if time_left <= 0:
                    raise TimeoutError("client body deadline")
                self.connection.settimeout(time_left)
                part = self.rfile.read1(min(65536, remaining))
                if not part:
                    raise ValueError("incomplete request body")
                chunks.append(part)
                remaining -= len(part)
        finally:
            self.connection.set_deadline(None)
            self.connection.settimeout(self.server.owner.timeout)
        return b"".join(chunks)

    def _serve(self):
        owner = self.server.owner
        owner._increment("requests")
        if owner._stopping.is_set():
            self._reject(503, "proxy_stopping")
            return
        if self.request_version not in {"HTTP/1.0", "HTTP/1.1"}:
            self._reject(505, "http_version_not_supported")
            return
        # Inspect the original target because the stdlib normalizes a leading
        # double slash before assigning self.path.
        words = self.raw_requestline.decode("iso-8859-1").split()
        target = words[1] if len(words) >= 2 else ""
        if len(target) > _MAX_TARGET:
            self._reject(414, "request_target_too_long")
            return
        if not target.startswith("/") or target.startswith("//") or "\\" in target or "#" in target:
            self._reject(400, "origin_form_required")
            return
        if any(ord(char) < 33 or ord(char) > 126 for char in target):
            self._reject(400, "invalid_request_target")
            return
        if self.headers.defects:
            self._reject(400, "invalid_headers")
            return
        pairs = list(self.headers.raw_items())
        try:
            headers = _filtered_headers(pairs)
        except ValueError:
            self._reject(400, "invalid_headers")
            return
        if self.headers.get_all("Transfer-Encoding"):
            self._reject(400, "request_transfer_encoding_not_supported")
            return
        if self.headers.get_all("Expect"):
            self._reject(417, "expectation_not_supported")
            return
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) > 1 or (lengths and not _DIGITS.fullmatch(lengths[0].strip())):
            self._reject(400, "invalid_content_length")
            return
        length = int(lengths[0].strip()) if lengths else 0
        if length > owner.max_body_bytes:
            self._reject(413, "request_body_too_large")
            return
        try:
            body = self._read_body(length)
        except TimeoutError:
            self._reject(408, "client_body_timeout")
            return
        except (OSError, ValueError):
            self._reject(400, "incomplete_request_body")
            return
        owner._increment("bytes_received", len(body))
        backend = owner._select(self._trace_id)
        self._marker = owner.codec.issue(self._trace_id, ACTOR_ID, backend.backend_id, owner.cohort)
        self._marker_claims = owner.codec.verify(self._marker, trace_id=self._trace_id)
        self._attributes = {
            **self._metadata(), "backend_id": backend.backend_id,
            "policy": owner.policy, "cohort": owner.cohort,
            "request_target_sha256": hashlib.sha256(target.encode("ascii")).hexdigest(),
            "query_present": "?" in target, "request_body_bytes": len(body),
            "client_actor_claimed": bool(self.headers.get_all("X-AIOC-Actor")),
            "ingress_marker_overwritten": bool(self.headers.get_all(MARKER_HEADER)),
            "ingress_trace_overwritten": bool(self.headers.get_all(TRACE_HEADER)),
        }
        self._route_id, recorded = owner._emit(
            "http.route", "forward_request", "selected", self._trace_id,
            self._attributes, marker=self._marker_claims,
        )
        if not recorded:
            self._error(503, "observation_sink_unavailable")
            return
        try:
            status, response_headers, response_body, head_length = owner._forward(
                backend, self.command, target, headers, body, bool(lengths),
                self._trace_id, self._marker,
            )
        except _UpstreamError as exc:
            self._error(exc.status, exc.reason)
            return
        owner._increment("responses")
        owner._emit(
            "http.response", "receive_response", "received", self._trace_id,
            {**self._attributes, "status_code": status, "response_body_bytes": len(response_body)},
            marker=self._marker_claims, parent_id=self._route_id,
            duration_ms=(time.monotonic() - self._started) * 1000,
        )
        try:
            self.send_response_only(status)
            for name, value in response_headers:
                self.send_header(name, value)
            if status not in {204, 304}:
                self.send_header("Content-Length", str(head_length if self.command == "HEAD" and head_length is not None else len(response_body)))
            self.send_header("Connection", "close")
            self.send_header(TRACE_HEADER, self._trace_id)
            self.send_header(MARKER_HEADER, self._marker)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(response_body)
            owner._increment("bytes_sent", len(response_body))
        except OSError:
            owner._increment("errors")
            owner._emit(
                "http.error", "deliver_response", "client_disconnected", self._trace_id,
                {**self._attributes, "error_code": "client_disconnected", "status_code": status},
                marker=self._marker_claims, parent_id=self._route_id,
                duration_ms=(time.monotonic() - self._started) * 1000,
            )

    do_GET = _serve
    do_HEAD = _serve
    do_POST = _serve
    do_PUT = _serve
    do_PATCH = _serve
    do_DELETE = _serve
    do_OPTIONS = _serve

    def do_CONNECT(self):
        self._reject(405, "method_not_allowed")

    do_TRACE = do_CONNECT


class _UpstreamError(Exception):
    def __init__(self, status, reason):
        self.status = status
        self.reason = reason
        super().__init__(reason)


class MarkerProxy:
    """Instrument a bounded set of configured, operator-owned loopback services.

    ``event_sink`` is a bounded, thread-safe callable such as ``Store.append``.
    A failed route-event write prevents dispatch.  A later observation failure
    is visible in stats and never causes an upstream retry.
    """

    def __init__(
        self, backends: list[str], key: bytes, event_sink, *, host: str = "127.0.0.1",
        port: int = 0, policy: str = "round_robin", timeout: float = 10,
        max_body_bytes: int = 1048576, trusted_producers=None, max_inflight: int = 32,
        producer_id: str = "load-balancer", cohort: str = "baseline",
    ):
        self._key = _key(key)
        if not isinstance(backends, list) or not 1 <= len(backends) <= 32:
            raise ValueError("backends must contain 1 to 32 explicitly configured URLs")
        self._backends = tuple(_backend(value) for value in backends)
        if len({item.url for item in self._backends}) != len(self._backends):
            raise ValueError("duplicate backends are not permitted")
        if not callable(event_sink):
            raise ValueError("event_sink must be callable")
        self._sink = event_sink
        self.host = _loopback(host)
        if type(port) is not int or not 0 <= port <= 65535:
            raise ValueError("port must be an integer from 0 to 65535")
        self.port = port
        if policy not in {"round_robin", "trace_hash"}:
            raise ValueError("policy must be round_robin or trace_hash")
        self.policy = policy
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or not 0.05 <= timeout <= 60:
            raise ValueError("timeout must be a finite number from 0.05 to 60 seconds")
        self.timeout = float(timeout)
        if type(max_body_bytes) is not int or not 1 <= max_body_bytes <= 16 * 1024 * 1024:
            raise ValueError("max_body_bytes must be from 1 to 16777216")
        if type(max_inflight) is not int or not 1 <= max_inflight <= 128:
            raise ValueError("max_inflight must be from 1 to 128")
        self.max_body_bytes = max_body_bytes
        self.max_inflight = max_inflight
        self.producer_id = _label(producer_id, "producer_id")
        self.cohort = _label(cohort, "cohort")
        self.codec = MarkerCodec(self._key, issuer=self.producer_id)
        # Accepted for the shared product interface.  Producer trust is applied
        # by readers, never inferred from an inbound header or changed here.
        if trusted_producers is not None and not isinstance(trusted_producers, dict):
            raise ValueError("trusted_producers must be a dictionary")
        self._server = None
        self._thread = None
        self._lock = threading.RLock()
        self._lifecycle = threading.Lock()
        self._stopping = threading.Event()
        self._clients = set()
        self._upstreams = {}
        self._next = 0
        self._counters = {name: 0 for name in (
            "requests", "responses", "errors", "rejected", "overloaded", "active",
            "bytes_received", "bytes_sent", "event_sink_errors", "handler_errors",
        )}
        self._routing = {item.backend_id: 0 for item in self._backends}

    @property
    def address(self) -> tuple[str, int]:
        with self._lock:
            if self._server is None:
                return self.host, self.port
            return self._server.server_address[:2]

    def _increment(self, name, amount=1):
        with self._lock:
            self._counters[name] += amount

    def _emit(self, event_type, action, outcome, trace_id, attributes, *, marker=None, parent_id=None, duration_ms=None):
        event_id = "evt-" + uuid.uuid4().hex
        attributes = dict(attributes)
        if marker is not None:
            attributes["marker"] = dict(marker)
        record = {
            "event_id": event_id, "occurred_at": datetime.now(timezone.utc).isoformat(),
            "actor_id": ACTOR_ID, "trace_id": trace_id, "parent_id": parent_id,
            "event_type": event_type, "component_id": COMPONENT_ID, "action": action,
            "outcome": outcome, "duration_ms": round(duration_ms, 3) if duration_ms is not None else None,
            "attributes": attributes,
        }
        try:
            event = sign_event(normalize_event(record, source="proxy"), self._key, self.producer_id)
            self._sink(event)
            return event_id, True
        except Exception:
            self._increment("event_sink_errors")
            return event_id, False

    def _select(self, trace_id):
        with self._lock:
            if self.policy == "round_robin":
                index = self._next % len(self._backends)
                self._next += 1
            else:
                digest = hashlib.sha256(f"{self.cohort}\x00{trace_id}".encode("ascii")).digest()
                index = int.from_bytes(digest[:8], "big") % len(self._backends)
            backend = self._backends[index]
            self._routing[backend.backend_id] += 1
            return backend

    def _overload(self, request):
        self._increment("overloaded")
        trace = uuid.uuid4().hex
        self._emit("http.error", "admit_request", "concurrency_limit", trace, {"error_code": "concurrency_limit", "status_code": 503})
        body = b'{"error":"concurrency_limit"}'
        packet = (
            "HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n{TRACE_HEADER}: {trace}\r\n\r\n"
        ).encode("ascii") + body
        deadline = time.monotonic() + _OVERLOAD_IO_TIMEOUT
        try:
            request.settimeout(_OVERLOAD_IO_TIMEOUT)
            request.sendall(packet)
            # Admission happens before reading the HTTP request. An immediate
            # close with unread input can reset the connection and discard the
            # 503 at the peer. Half-close, then drain without another worker or
            # parsing/forwarding the rejected request. One absolute I/O deadline
            # and a byte cap also bound clients that keep sending or stay idle.
            request.shutdown(socket.SHUT_WR)
            drained = 0
            while drained < _MAX_OVERLOAD_DRAIN_BYTES and not self._stopping.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                request.settimeout(min(_IO_POLL_INTERVAL, remaining))
                try:
                    chunk = request.recv(min(4096, _MAX_OVERLOAD_DRAIN_BYTES - drained))
                except TimeoutError:
                    continue
                if not chunk:
                    break
                drained += len(chunk)
        except OSError:
            pass

    def _forward(self, backend, method, target, headers, body, had_length, trace, marker):
        deadline = time.monotonic() + self.timeout
        connection = _Connection(backend.host, backend.port, timeout=self.timeout,
                                 stopping=self._stopping, deadline=deadline)
        connection.response_class = _Response
        expired = threading.Event()
        socket_holder = [None]

        def expire():
            expired.set()
            _close_socket(socket_holder[0] or connection.sock)

        timer = threading.Timer(self.timeout, expire)
        timer.daemon = True
        response = None
        with self._lock:
            if self._stopping.is_set():
                raise _UpstreamError(503, "proxy_stopping")
            self._upstreams[connection] = socket_holder
        timer.start()
        try:
            connection.connect()
            socket_holder[0] = connection.sock
            if expired.is_set() or self._stopping.is_set():
                raise TimeoutError("upstream deadline")
            connection.putrequest(method, backend.prefix + target, skip_host=True, skip_accept_encoding=True)
            connection.putheader("Host", backend.authority)
            for name, value in headers:
                connection.putheader(name, value)
            connection.putheader("Connection", "close")
            connection.putheader(TRACE_HEADER, trace)
            connection.putheader(MARKER_HEADER, marker)
            if body or had_length or method in {"POST", "PUT", "PATCH"}:
                connection.putheader("Content-Length", str(len(body)))
            connection.endheaders(body if body else None)
            response = connection.getresponse()
            if not 200 <= response.status <= 599:
                raise _UpstreamError(502, "upstream_protocol_not_supported")
            pairs = response.getheaders()
            response_headers = _filtered_headers(pairs)
            lengths = [value.strip() for name, value in pairs if name.lower() == "content-length"]
            encodings = [value.strip().lower() for name, value in pairs if name.lower() == "transfer-encoding"]
            if len(lengths) > 1 or (lengths and not _DIGITS.fullmatch(lengths[0])):
                raise _UpstreamError(502, "upstream_invalid_framing")
            if encodings and (encodings != ["chunked"] or lengths):
                raise _UpstreamError(502, "upstream_invalid_framing")
            no_body = method == "HEAD" or response.status in {204, 304}
            advertised = int(lengths[0]) if lengths else None
            if not no_body and advertised is not None and advertised > self.max_body_bytes:
                raise _UpstreamError(502, "upstream_body_too_large")
            data = response.read(self.max_body_bytes + 1)
            if len(data) > self.max_body_bytes:
                raise _UpstreamError(502, "upstream_body_too_large")
            if not no_body and advertised is not None and len(data) != advertised:
                raise _UpstreamError(502, "upstream_incomplete_body")
            if expired.is_set():
                raise TimeoutError("upstream deadline")
            return response.status, response_headers, data, advertised
        except _UpstreamError:
            raise
        except (TimeoutError, socket.timeout) as exc:
            if self._stopping.is_set():
                raise _UpstreamError(503, "proxy_stopping") from exc
            raise _UpstreamError(504, "upstream_timeout") from exc
        except (OSError, http.client.HTTPException, ValueError) as exc:
            if self._stopping.is_set():
                raise _UpstreamError(503, "proxy_stopping") from exc
            if expired.is_set():
                raise _UpstreamError(504, "upstream_timeout") from exc
            raise _UpstreamError(502, "upstream_unavailable") from exc
        finally:
            timer.cancel()
            if response is not None:
                response.close()
            connection.close()
            with self._lock:
                self._upstreams.pop(connection, None)

    def start(self) -> dict:
        with self._lifecycle:
            if self._server is None:
                self._stopping.clear()
                server = _ProxyServer((self.host, self.port), self)
                thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, name="aioc-proxy", daemon=True)
                with self._lock:
                    self._server = server
                    self._thread = thread
                thread.start()
            host, port = self.address
            authority = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
            return {
                "host": host, "port": port, "url": f"http://{authority}",
                "policy": self.policy, "cohort": self.cohort, "producer_id": self.producer_id,
                "backends": [{"backend_id": item.backend_id, "url": item.url} for item in self._backends],
                "max_inflight": self.max_inflight,
            }

    def stop(self):
        with self._lifecycle:
            with self._lock:
                server, thread = self._server, self._thread
                if server is None:
                    return
                self._stopping.set()
                clients = list(self._clients)
                upstreams = list(self._upstreams.items())
            for connection in clients:
                _close_socket(connection)
            for connection, socket_holder in upstreams:
                _close_socket(socket_holder[0] or connection.sock)
                # The worker owns buffered response finalization; closing it
                # here can block on BufferedReader's lock during a read.
            server.shutdown()
            server.server_close()
            if thread is not threading.current_thread():
                thread.join(timeout=1)
            with self._lock:
                self._server = None
                self._thread = None

    def stats(self) -> dict:
        with self._lock:
            return {
                **self._counters, "running": self._server is not None and not self._stopping.is_set(),
                "policy": self.policy, "cohort": self.cohort, "max_inflight": self.max_inflight,
                "routing": dict(self._routing),
            }

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.stop()
