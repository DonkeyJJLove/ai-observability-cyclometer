"""Component-bound producer attestations using a configured shared HMAC key.

An HMAC proves possession of the configured shared key under that trust model.
It is not independent non-repudiation, model identity measurement or proof that
the underlying logged claim is true. Markers and labels cannot promote trust.
"""

from __future__ import annotations

import hashlib
import hmac
import re

from .events import SEMANTIC_FIELDS, canonical_bytes, normalize_event

_DOMAIN = b"aioc.producer-attestation.v1\x00"
_ACTOR_KINDS = {"ai", "human", "service", "observer", "automation", "unknown"}


def _check_key(key: bytes) -> bytes:
    if not isinstance(key, bytes) or len(key) < 16 or len(key) > 4096:
        raise ValueError("HMAC key must contain 16 to 4096 bytes; use 32 random bytes")
    return key


def _payload(event: dict, producer: str) -> bytes:
    return _DOMAIN + canonical_bytes({
        "version": 1, "algorithm": "hmac-sha256", "producer": producer,
        "event": {field: event[field] for field in SEMANTIC_FIELDS},
    })


def sign_event(event: dict, key: bytes, producer: str) -> dict:
    key = _check_key(key)
    if not isinstance(producer, str) or not 1 <= len(producer) <= 128 or any(ord(char) < 32 for char in producer):
        raise ValueError("producer must be a nonempty bounded identifier")
    normalized = normalize_event(event)
    normalized.pop("attestation", None)
    signature = hmac.new(key, _payload(normalized, producer), hashlib.sha256).hexdigest()
    return {**normalized, "attestation": {
        "version": 1, "algorithm": "hmac-sha256", "producer": producer,
        "signature": signature,
    }}


def verify_event(event: dict, trusted_producers: dict | None = None) -> dict:
    """Return a public verification result with no key or secret material."""
    result = {"verified": False, "actor_kind": "unknown", "producer": None, "reason": "missing_attestation"}
    if not isinstance(event, dict):
        return {**result, "reason": "invalid_event"}
    attestation = event.get("attestation")
    if attestation is None:
        return result
    if not isinstance(attestation, dict):
        return {**result, "reason": "malformed_attestation"}
    producer = attestation.get("producer")
    if not isinstance(producer, str) or not 1 <= len(producer) <= 128:
        return {**result, "reason": "malformed_attestation"}
    result["producer"] = producer
    if set(attestation) != {"version", "algorithm", "producer", "signature"} or type(attestation.get("version")) is not int or attestation.get("version") != 1 or attestation.get("algorithm") != "hmac-sha256":
        return {**result, "reason": "unsupported_attestation"}
    signature = attestation.get("signature")
    if not isinstance(signature, str) or re.fullmatch(r"[0-9a-f]{64}", signature) is None:
        return {**result, "reason": "malformed_signature"}
    if not isinstance(trusted_producers, dict) or producer not in trusted_producers:
        return {**result, "reason": "untrusted_producer"}
    configuration = trusted_producers[producer]
    if not isinstance(configuration, dict):
        return {**result, "reason": "invalid_trust_configuration"}
    actor_kind = configuration.get("actor_kind")
    component_id = configuration.get("component_id")
    if not isinstance(actor_kind, str) or actor_kind not in _ACTOR_KINDS or not isinstance(component_id, str) or not component_id:
        return {**result, "reason": "invalid_trust_configuration"}
    key_hex = configuration.get("key_hex")
    if not isinstance(key_hex, str) or re.fullmatch(r"[0-9a-fA-F]{32,8192}", key_hex) is None or len(key_hex) % 2:
        return {**result, "reason": "invalid_trust_configuration"}
    try:
        key = _check_key(bytes.fromhex(key_hex))
        normalized = normalize_event(event)
    except (ValueError, TypeError, OverflowError):
        return {**result, "reason": "invalid_event_or_configuration"}
    if normalized["component_id"] != component_id:
        return {**result, "reason": "component_mismatch"}
    expected = hmac.new(key, _payload(normalized, producer), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return {**result, "reason": "signature_mismatch"}
    return {"verified": True, "actor_kind": actor_kind, "producer": producer, "reason": "valid_configured_producer_attestation"}
