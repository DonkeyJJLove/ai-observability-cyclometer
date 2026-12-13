"""Bounded OpenAI-compatible client for an operator's local analyst model.

No prompts or response bodies are copied into receipts.  A receipt records what
was actually attempted and hashes the actual request and received response bytes;
it is an audit aid, not an attestation of the server's model identity.
"""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import math
import socket
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from .response_schema import response_format_for, response_format_receipt


MAX_REQUEST_BYTES = 524_288
MAX_RESPONSE_BYTES = 1_048_576
MAX_MODEL_TEXT_CHARS = 32_768
MAX_DIAGNOSTIC_BODY_BYTES = 65_536


def strict_json_loads(value: str | bytes, *, max_chars: int = 65_536,
                      max_depth: int = 16, max_nodes: int = 12_000):
    """Decode bounded JSON, rejecting duplicate keys, non-finite numbers and surrogates."""
    if isinstance(value, bytes):
        if len(value) > max_chars * 4:
            raise ValueError("JSON exceeds its size limit")
        value = value.decode("utf-8", errors="strict")
    if not isinstance(value, str) or len(value) > max_chars:
        raise ValueError("JSON exceeds its size limit")

    def object_pairs(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = item
        return result

    def invalid_constant(_value):
        raise ValueError("non-finite JSON number")

    try:
        result = json.loads(value, object_pairs_hook=object_pairs,
                            parse_constant=invalid_constant)
    except (RecursionError, UnicodeError) as exc:
        raise ValueError("invalid or excessively nested JSON") from exc
    pending = [(result, 0)]
    visited = 0
    while pending:
        item, depth = pending.pop()
        visited += 1
        if visited > max_nodes or depth > max_depth:
            raise ValueError("JSON exceeds structural limits")
        if isinstance(item, dict):
            pending.extend((key, depth + 1) for key in item)
            pending.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            pending.extend((child, depth + 1) for child in item)
        elif isinstance(item, float) and not math.isfinite(item):
            raise ValueError("non-finite JSON number")
        elif isinstance(item, int) and not isinstance(item, bool) and item.bit_length() > 128:
            raise ValueError("JSON integer exceeds its magnitude limit")
        elif isinstance(item, str):
            try:
                item.encode("utf-8", errors="strict")
            except UnicodeError as exc:
                raise ValueError("invalid Unicode in JSON") from exc
    return result


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _integer(value, lower: int, upper: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not lower <= value <= upper:
        raise ValueError(f"{name} must be an integer between {lower} and {upper}")
    return value


class LocalModelClient:
    """Call a literal loopback address without redirects or environment proxies.

    Failures return an empty text plus a failure receipt, so the caller can make
    the deterministic fallback visible.  Constructor/request validation errors
    raise ValueError before a request is attempted.
    """

    def __init__(self, base_url: str = "http://127.0.0.1:18772/v1", model=None,
                 timeout=30, max_tokens=512):
        if not isinstance(base_url, str) or len(base_url) > 2048:
            raise ValueError("base_url must be a bounded loopback URL")
        parsed = urlsplit(base_url)
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("invalid model endpoint port") from exc
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment):
            raise ValueError("model endpoint must be a plain loopback HTTP(S) URL")
        host = parsed.hostname
        if host.lower() == "localhost":
            # Resolve this spelling ourselves; DNS and proxy settings cannot redirect it.
            host = "127.0.0.1"
        try:
            address = ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError("model endpoint requires a literal loopback IP or localhost") from exc
        if not address.is_loopback:
            raise ValueError("model endpoint must be loopback")
        prefix = parsed.path.rstrip("/")
        if (len(prefix) > 256 or ".." in prefix or "//" in prefix
                or any(ord(char) < 33 or ord(char) > 126 for char in prefix)):
            raise ValueError("invalid model endpoint path")
        if model is not None and (not isinstance(model, str) or not model.strip()
                                  or len(model) > 256 or any(ord(c) < 32 for c in model)):
            raise ValueError("model must be a bounded nonempty name")
        if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                or not math.isfinite(timeout) or not 0 < timeout <= 120):
            raise ValueError("timeout must be positive and no greater than 120 seconds")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = float(timeout)
        self.max_tokens = _integer(max_tokens, 1, 8192, "max_tokens")
        self._host = str(address)
        self._port = port
        self._https = parsed.scheme == "https"
        self._path = prefix + "/chat/completions"

    def complete(self, messages, *, purpose, temperature=0) -> dict:
        if not isinstance(purpose, str) or not purpose or len(purpose) > 64:
            raise ValueError("purpose must be a bounded label")
        if (isinstance(temperature, bool) or not isinstance(temperature, (int, float))
                or not math.isfinite(temperature) or not 0 <= temperature <= 2):
            raise ValueError("temperature must be finite and between 0 and 2")
        if not isinstance(messages, list) or not 1 <= len(messages) <= 16:
            raise ValueError("messages must contain between 1 and 16 messages")
        checked = []
        for message in messages:
            if (not isinstance(message, dict) or set(message) != {"role", "content"}
                    or message["role"] not in {"system", "user", "assistant"}
                    or not isinstance(message["content"], str)):
                raise ValueError("only text system/user/assistant messages are permitted")
            checked.append({"role": message["role"], "content": message["content"]})
        payload = {"messages": checked, "temperature": temperature,
                   "max_tokens": self.max_tokens, "stream": False}
        if self.model is not None:
            payload["model"] = self.model
        response_format = response_format_for(purpose)
        if response_format is not None:
            payload["response_format"] = response_format
        try:
            request_body = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                      ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (ValueError, UnicodeError) as exc:
            raise ValueError("request contains invalid text") from exc
        if len(request_body) > MAX_REQUEST_BYTES:
            raise ValueError("model request exceeds its byte budget")

        started = time.monotonic()
        receipt = {
            "purpose": purpose, "status": "unavailable", "started_at": _utc_now(),
            "request_sha256": hashlib.sha256(request_body).hexdigest(),
            "response_sha256": None, "request_bytes": len(request_body),
            "response_bytes": 0, "response_complete": False,
            "response_hash_scope": None, "request_attempted": False,
            "requested_model": self.model, "model": self.model,
            "model_identity_source": "server_reported_unverified",
            "token_usage": None, "token_usage_source": "not_reported",
            "http_status": None,
            **response_format_receipt(purpose),
        }
        connection = None
        deadline_timer = None
        deadline_expired = threading.Event()
        response_body = bytearray()
        text = ""
        diagnostic_candidate = None
        try:
            connection_type = http.client.HTTPSConnection if self._https else http.client.HTTPConnection
            connection = connection_type(self._host, self._port, timeout=self.timeout)
            receipt["request_attempted"] = True
            connection.connect()
            remaining = self.timeout - (time.monotonic() - started)
            if remaining <= 0:
                raise TimeoutError("model connection deadline exceeded")
            connected_socket = connection.sock

            def interrupt_at_deadline():
                deadline_expired.set()
                try:
                    # shutdown interrupts header/body reads even when an HTTPResponse
                    # still owns a makefile reference to the underlying socket.
                    connected_socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            deadline_timer = threading.Timer(remaining, interrupt_at_deadline)
            deadline_timer.daemon = True
            deadline_timer.start()
            connection.request("POST", self._path, body=request_body,
                               headers={"Content-Type": "application/json", "Accept": "application/json"})
            response = connection.getresponse()
            receipt["http_status"] = response.status
            while True:
                remaining = self.timeout - (time.monotonic() - started)
                if remaining <= 0:
                    raise TimeoutError("model response deadline exceeded")
                if connection.sock is not None:
                    connection.sock.settimeout(remaining)
                chunk = response.read1(min(65_536, MAX_RESPONSE_BYTES + 1 - len(response_body)))
                if not chunk:
                    receipt["response_complete"] = True
                    break
                response_body.extend(chunk)
                if len(response_body) > MAX_RESPONSE_BYTES:
                    receipt["status"] = "response_too_large"
                    receipt["error_code"] = "response_byte_budget"
                    break
            if receipt["response_complete"]:
                if response.status != 200:
                    receipt["status"] = "http_error"
                    receipt["error_code"] = f"http_{response.status}"
                else:
                    try:
                        document = strict_json_loads(bytes(response_body),
                                                     max_chars=MAX_RESPONSE_BYTES,
                                                     max_depth=12, max_nodes=10_000)
                        choices = document.get("choices") if isinstance(document, dict) else None
                        if not isinstance(choices, list) or len(choices) != 1:
                            raise ValueError("one model response choice is required")
                        choice = choices[0]
                        if not isinstance(choice, dict) or not isinstance(choice.get("message"), dict):
                            raise ValueError("invalid model response message")
                        message = choice["message"]
                        if isinstance(message.get("content"), str):
                            diagnostic_candidate = message["content"]
                        if message.get("tool_calls") or message.get("function_call"):
                            raise ValueError("server-side tool requests are not supported")
                        content = message.get("content")
                        if not isinstance(content, str) or not content.strip() or len(content) > MAX_MODEL_TEXT_CHARS:
                            raise ValueError("invalid model response text")
                        response_model = document.get("model")
                        if isinstance(response_model, str) and 0 < len(response_model) <= 256:
                            receipt["model"] = response_model
                        usage = document.get("usage")
                        if isinstance(usage, dict):
                            valid_usage = {}
                            for name in ("prompt_tokens", "completion_tokens", "total_tokens"):
                                value = usage.get(name)
                                if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 1_000_000_000:
                                    valid_usage[name] = value
                            if valid_usage:
                                receipt["token_usage"] = valid_usage
                                receipt["token_usage_source"] = "server_reported"
                        finish_reason = choice.get("finish_reason")
                        if isinstance(finish_reason, str) and len(finish_reason) <= 64:
                            receipt["finish_reason"] = finish_reason
                        if finish_reason == "length":
                            receipt["status"] = "truncated_response"
                            receipt["error_code"] = "completion_token_limit"
                        else:
                            text = content
                            receipt["status"] = "ok"
                    except (ValueError, TypeError, KeyError) as exc:
                        receipt["status"] = "invalid_response"
                        receipt["error_code"] = "invalid_completion_envelope"
        except (TimeoutError, OSError, http.client.HTTPException) as exc:
            receipt["status"] = "timeout" if isinstance(exc, TimeoutError) or deadline_expired.is_set() else "unavailable"
            receipt["error_code"] = type(exc).__name__
        finally:
            if deadline_timer is not None:
                deadline_timer.cancel()
            if deadline_expired.is_set():
                receipt["status"] = "timeout"
                receipt["error_code"] = "response_deadline_exceeded"
                receipt["response_complete"] = False
                text = ""
            if connection is not None:
                connection.close()
            if response_body or receipt["http_status"] is not None:
                receipt["response_sha256"] = hashlib.sha256(response_body).hexdigest()
                receipt["response_hash_scope"] = "complete" if receipt["response_complete"] else "received_prefix"
            receipt["response_bytes"] = len(response_body)
            receipt["wall_ms"] = round((time.monotonic() - started) * 1000, 3)
            receipt["finished_at"] = _utc_now()
        result = {"text": text, "receipt": receipt}
        if receipt["status"] != "ok" and (response_body or diagnostic_candidate):
            result["diagnostic_response"] = {
                "diagnostic_only": True, "status": receipt["status"],
                "text": diagnostic_candidate[:MAX_MODEL_TEXT_CHARS] if diagnostic_candidate is not None else None,
                "text_complete": diagnostic_candidate is not None and len(diagnostic_candidate) <= MAX_MODEL_TEXT_CHARS,
                "body_utf8_prefix": bytes(response_body[:MAX_DIAGNOSTIC_BODY_BYTES]).decode("utf-8", errors="replace"),
                "body_complete": receipt["response_complete"] and len(response_body) <= MAX_DIAGNOSTIC_BODY_BYTES,
                "body_encoding": "utf-8-with-replacement", "response_sha256": receipt["response_sha256"],
            }
        return result
