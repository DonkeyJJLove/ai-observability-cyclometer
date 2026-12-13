"""Small, scoped HMAC routing markers for an owned observability boundary.

A marker authenticates its issuer's routing claim.  It grants no permissions and
does not identify the client as an AI system.  Never put secrets in identifiers.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import time

from .provenance import canonical_bytes


_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:@/-]{0,127}\Z", re.ASCII)
_B64 = re.compile(r"[A-Za-z0-9_-]+\Z", re.ASCII)
_FIELDS = frozenset({"v", "iss", "tid", "aid", "bid", "coh", "iat", "exp"})
_DOMAIN = b"ai-observatory/routing-marker/v1\x00"
MAX_TOKEN_BYTES = 4096


def _label(value: str, name: str) -> str:
    if not isinstance(value, str) or not _LABEL.fullmatch(value):
        raise ValueError(f"{name} must be a nonempty safe identifier of at most 128 characters")
    return value


def _key(value: bytes) -> bytes:
    if not isinstance(value, bytes) or not 32 <= len(value) <= 4096:
        raise ValueError("key must contain 32 to 4096 bytes")
    return value


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _decode(value: str) -> bytes:
    if not _B64.fullmatch(value):
        raise ValueError("invalid base64url")
    result = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    if _encode(result) != value:
        raise ValueError("noncanonical base64url")
    return result


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate marker claim")
        result[name] = value
    return result


class MarkerCodec:
    """Issue and verify expiring, versioned routing claims.

    ``verify`` returns ``verified=False`` and a stable reason for untrusted input.
    Trusted claims are returned only after signature, schema, issuer, time and
    optional expected-trace checks succeed.  The key is deliberately private.
    """

    def __init__(self, key: bytes, issuer: str = "load-balancer", ttl_seconds: int = 300):
        self._key = _key(key)
        self.issuer = _label(issuer, "issuer")
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 86400:
            raise ValueError("ttl_seconds must be an integer from 1 to 86400")
        self.ttl_seconds = ttl_seconds

    def issue(self, trace_id: str, actor_id: str, backend_id: str, cohort: str = "baseline") -> str:
        now = int(time.time())
        claims = {
            "v": 1,
            "iss": self.issuer,
            "tid": _label(trace_id, "trace_id"),
            "aid": _label(actor_id, "actor_id"),
            "bid": _label(backend_id, "backend_id"),
            "coh": _label(cohort, "cohort"),
            "iat": now,
            "exp": now + self.ttl_seconds,
        }
        payload = _encode(canonical_bytes(claims))
        signed = f"v1.{payload}".encode("ascii")
        digest = hmac.new(self._key, _DOMAIN + signed, hashlib.sha256).digest()
        return signed.decode("ascii") + "." + _encode(digest)

    def verify(self, token: str, *, trace_id: str | None = None) -> dict:
        def refused(reason: str) -> dict:
            return {"verified": False, "reason": reason}

        if not isinstance(token, str) or not 1 <= len(token) <= MAX_TOKEN_BYTES:
            return refused("invalid_token")
        try:
            version, payload_text, signature_text = token.split(".")
            if version != "v1":
                return refused("unsupported_version")
            signed = f"{version}.{payload_text}".encode("ascii")
            signature = _decode(signature_text)
            expected = hmac.new(self._key, _DOMAIN + signed, hashlib.sha256).digest()
            if len(signature) != 32 or not hmac.compare_digest(signature, expected):
                return refused("invalid_signature")
            raw = _decode(payload_text)
            if len(raw) > 2048:
                return refused("invalid_claims")
            claims = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
            if not isinstance(claims, dict) or set(claims) != _FIELDS:
                return refused("invalid_claims")
            if canonical_bytes(claims) != raw or type(claims["v"]) is not int or claims["v"] != 1:
                return refused("invalid_claims")
            for name in ("iss", "tid", "aid", "bid", "coh"):
                _label(claims[name], name)
            if claims["iss"] != self.issuer:
                return refused("issuer_mismatch")
            issued, expires = claims["iat"], claims["exp"]
            if type(issued) is not int or type(expires) is not int or not 1 <= expires - issued <= 86400:
                return refused("invalid_claims")
            now = int(time.time())
            if issued > now:
                return refused("not_yet_valid")
            if expires <= now:
                return refused("expired")
            if trace_id is not None:
                _label(trace_id, "trace_id")
                if not hmac.compare_digest(claims["tid"], trace_id):
                    return refused("trace_mismatch")
            return {
                "verified": True,
                "reason": "ok",
                "version": 1,
                "issuer": claims["iss"],
                "trace_id": claims["tid"],
                "actor_id": claims["aid"],
                "backend_id": claims["bid"],
                "cohort": claims["coh"],
                "issued_at": issued,
                "expires_at": expires,
            }
        except (ValueError, TypeError, UnicodeError, binascii.Error, RecursionError, OverflowError):
            return refused("invalid_token")
