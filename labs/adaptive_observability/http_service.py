"""Private, loopback-only transport for the finite synthetic development lab.

This is not a production server. The replay response contains private runtime
states intended only for the harness/scorer. An observer must receive a separate
allowlisted observation_projection, never this endpoint or its raw response.
No URLs, code, commands, files or external actions are accepted as input.
"""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import socket

from .engine import MAX_ACTIONS, replay


MAX_BODY_BYTES = 128 * 1024
SOCKET_TIMEOUT_SECONDS = 3.0


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _nonfinite(_):
    raise ValueError("nonfinite_json_number")


class LabServer(HTTPServer):
    """One request at a time; no unbounded worker/thread admission."""

    request_queue_size = 4
    allow_reuse_address = True

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(SOCKET_TIMEOUT_SECONDS)
        return connection, address


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    server_version = "SyntheticObservabilityLab/1"

    def log_message(self, *_):
        # Do not echo private action bodies, paths or model-like payloads to logs.
        pass

    def _json(self, status, value):
        data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        self.close_connection = True
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            pass

    def do_GET(self):
        if self.path != "/health":
            self._json(404, {"error": "route_not_found"})
            return
        self._json(200, {"status": "ok", "scope": "synthetic-development-only", "schema_version": 1})

    def do_POST(self):
        if self.path != "/replay":
            self._json(404, {"error": "route_not_found"})
            return
        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get_all("Transfer-Encoding") or len(lengths) != 1:
            self._json(400, {"error": "single_content_length_required"})
            return
        if self.headers.get_content_type() != "application/json":
            self._json(415, {"error": "application_json_required"})
            return
        try:
            if not lengths[0].isascii() or not lengths[0].isdigit():
                raise ValueError
            length = int(lengths[0])
        except ValueError:
            self._json(400, {"error": "invalid_content_length"})
            return
        if not 0 < length <= MAX_BODY_BYTES:
            self._json(413, {"error": "bounded_body_required"})
            return
        try:
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError("incomplete_body")
            payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object,
                                 parse_constant=_nonfinite)
            if (not isinstance(payload, dict) or set(payload) - {"actions", "seed", "budget", "mode"}
                    or not isinstance(payload.get("actions"), list)
                    or len(payload["actions"]) > MAX_ACTIONS):
                raise ValueError("invalid_replay_envelope")
            result = replay(payload["actions"], mode=payload.get("mode", "observe"),
                            seed=payload.get("seed", 0), budget=payload.get("budget", 64))
        except socket.timeout:
            self._json(408, {"error": "request_timeout"})
            return
        except (ValueError, TypeError, UnicodeError, RecursionError):
            self._json(400, {"error": "invalid_bounded_replay"})
            return
        self._json(200, result)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18991)
    arguments = parser.parse_args(argv)
    if not 1024 <= arguments.port <= 65535:
        parser.error("--port must be between 1024 and 65535")
    # Literal loopback only. Deliberately no --host, socket path or URL option.
    with LabServer(("127.0.0.1", arguments.port), Handler) as server:
        try:
            server.serve_forever(poll_interval=0.25)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
