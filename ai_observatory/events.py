"""Bounded normalization of untrusted log records.

Normalization is a data transformation, never a trust decision. Arbitrary log
messages remain strings, including messages that resemble model instructions.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timezone
from typing import Any

MAX_RECORD_BYTES = 262_144
MAX_EVENT_BYTES = MAX_RECORD_BYTES
MAX_STRING_LENGTH = 16_384
MAX_DEPTH = 12
MAX_NODES = 4_096
REDACTED = "[REDACTED]"
SEMANTIC_FIELDS = (
    "schema_version", "event_id", "source", "occurred_at", "actor_id",
    "session_id", "trace_id", "parent_id", "event_type", "component_id",
    "action", "outcome", "duration_ms", "attributes",
)
STORAGE_FIELDS = {"_seq", "_chain_hash", "_received_at", "_origin", "_chain_version", "duplicate"}
_ALIASES = {
    "event_id": ("event_id", "id"),
    "occurred_at": ("occurred_at", "timestamp", "@timestamp", "time"),
    "actor_id": ("actor_id", "actor"),
    "session_id": ("session_id", "session"),
    "trace_id": ("trace_id", "trace"),
    "parent_id": ("parent_id", "parent_event_id", "parent"),
    "event_type": ("event_type", "type"),
    "component_id": ("component_id", "component"),
}
_KNOWN = set(SEMANTIC_FIELDS) | {"attestation"} | STORAGE_FIELDS
for _names in _ALIASES.values():
    _KNOWN.update(_names)

_SECRET_KEY = re.compile(
    r"(?:^|[_\-.])(?:password|passwd|secret|token|api[_-]?key|apikey|"
    r"authorization|cookie|credential|private[_-]?key|access[_-]?key)(?:$|[_\-.])",
    re.IGNORECASE,
)
_SECRET_EXACT = {
    "password", "passwd", "secret", "token", "apikey", "authorization",
    "cookie", "setcookie", "credential", "credentials", "privatekey",
    "accesskey", "clientsecret", "accesstoken", "refreshtoken", "keyhex",
}
_AUTH_PATTERN = re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_PAIR_PATTERN = re.compile(
    r"(?i)\b((?:[a-z][a-z0-9]*[_-])*(?:password|passwd|api[_-]?key|access[_-]?token|refresh[_-]?token|"
    r"client[_-]?secret|secret|token))\s*([=:])\s*(?:\"[^\"]*\"|'[^']*'|[^\s&,;]+)"
)
_KEY_PATTERN = re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")
_URL_PASSWORD = re.compile(r"(https?://[^\s/:@]+:)[^\s/@]+(@)", re.IGNORECASE)
_TEXT_TIME = re.compile(
    r"^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2}))(?:\s|$)"
)


class EventValidationError(ValueError):
    """The input cannot be represented safely by the bounded event schema."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def strict_json_loads(value: str | bytes) -> Any:
    """Decode JSON without duplicate object names or non-finite numbers."""
    def object_pairs(pairs: list[tuple[str, Any]]) -> dict:
        result = {}
        for key, child in pairs:
            if key in result:
                raise EventValidationError("duplicate JSON object key")
            result[key] = child
        return result

    def nonfinite(_: str) -> None:
        raise EventValidationError("non-finite JSON number")

    try:
        return json.loads(value, object_pairs_hook=object_pairs, parse_constant=nonfinite)
    except (ValueError, RecursionError, UnicodeError) as exc:
        raise EventValidationError("malformed or ambiguous JSON") from exc


def canonical_bytes(obj: Any) -> bytes:
    """Canonical JSON used by signatures, content IDs and evidence receipts."""
    try:
        validate_json_tree(obj, max_depth=32, max_nodes=200_000, max_string=8_388_608)
        return json.dumps(
            obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        raise EventValidationError("value is not canonical JSON") from exc


def validate_json_tree(
    value: Any, *, max_depth: int = MAX_DEPTH, max_nodes: int = MAX_NODES,
    max_string: int = MAX_STRING_LENGTH,
) -> None:
    """Reject oversized, cyclic, non-JSON and non-finite values before encoding."""
    stack = [(value, 0)]
    count = 0
    while stack:
        item, depth = stack.pop()
        count += 1
        if count > max_nodes or depth > max_depth:
            raise EventValidationError("JSON depth or node budget exceeded")
        if item is None or isinstance(item, bool):
            continue
        if isinstance(item, str):
            if len(item) > max_string:
                raise EventValidationError("string length budget exceeded")
            try:
                item.encode("utf-8")
            except UnicodeError as exc:
                raise EventValidationError("invalid Unicode string") from exc
        elif isinstance(item, int):
            if item.bit_length() > 128:
                raise EventValidationError("integer magnitude budget exceeded")
        elif isinstance(item, float):
            if not math.isfinite(item):
                raise EventValidationError("non-finite numbers are forbidden")
        elif isinstance(item, dict):
            for key, child in item.items():
                if not isinstance(key, str) or len(key) > 256:
                    raise EventValidationError("object keys must be bounded strings")
                stack.append((key, depth + 1))
                stack.append((child, depth + 1))
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)
        else:
            raise EventValidationError("only JSON values are accepted")


def normalize_timestamp(value: Any) -> str:
    """Normalize an explicitly zoned ISO8601 timestamp or Unix seconds to UTC."""
    try:
        if isinstance(value, bool):
            raise ValueError("boolean timestamp")
        if isinstance(value, (int, float)):
            if not math.isfinite(value):
                raise ValueError("non-finite timestamp")
            parsed = datetime.fromtimestamp(value, tz=timezone.utc)
        elif isinstance(value, str) and 1 <= len(value) <= 64:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                raise ValueError("timestamp lacks timezone")
            parsed = parsed.astimezone(timezone.utc)
        else:
            raise ValueError("invalid timestamp type")
        return parsed.isoformat(timespec="microseconds").replace("+00:00", "Z")
    except (ValueError, TypeError, OverflowError, OSError) as exc:
        raise EventValidationError("timestamp must be valid zoned ISO8601 or Unix seconds") from exc


def redact_string(value: str) -> tuple[str, int]:
    count = 0
    for pattern, replacement in (
        (_AUTH_PATTERN, lambda m: m.group(1) + " " + REDACTED),
        (_PAIR_PATTERN, lambda m: m.group(1) + m.group(2) + REDACTED),
        (_KEY_PATTERN, REDACTED),
        (_URL_PASSWORD, lambda m: m.group(1) + REDACTED + m.group(2)),
    ):
        def substitute(match: re.Match) -> str:
            nonlocal count
            changed = replacement(match) if callable(replacement) else replacement
            count += int(changed != match.group(0))
            return changed
        value = pattern.sub(substitute, value)
    return value, count


def redact_values(value: Any) -> tuple[Any, int]:
    """Best-effort secret redaction, with no promise to identify every secret."""
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        count = 0
        for key, child in value.items():
            flattened = re.sub(r"[^a-z0-9]", "", key.lower())
            if _SECRET_KEY.search(key) or flattened in _SECRET_EXACT:
                result[key] = REDACTED
                count += int(child != REDACTED)
            else:
                result[key], changes = redact_values(child)
                count += changes
        return result, count
    if isinstance(value, list):
        result = []
        count = 0
        for child in value:
            clean, changes = redact_values(child)
            result.append(clean)
            count += changes
        return result, count
    if isinstance(value, str):
        return redact_string(value)
    return value, 0


def _field(record: dict, name: str, default: Any = "") -> Any:
    found = [record[alias] for alias in _ALIASES.get(name, (name,)) if alias in record]
    if not found:
        return default
    if any(value != found[0] for value in found[1:]):
        raise EventValidationError(f"conflicting aliases for {name}")
    return found[0]


def _string(value: Any, field: str, *, maximum: int = 256, default: str = "") -> str:
    if value is None or value == "":
        return default
    if not isinstance(value, str) or len(value) > maximum:
        raise EventValidationError(f"{field} must be a string of at most {maximum} characters")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise EventValidationError(f"{field} contains control characters")
    return redact_string(value)[0]


def generated_event_id(event: dict) -> str:
    payload = {key: event[key] for key in SEMANTIC_FIELDS if key != "event_id"}
    metadata = payload.get("attributes", {}).get("_normalization", {})
    if metadata.get("time_source") == "ingestion":
        payload["occurred_at"] = None
    return "evt_" + hashlib.sha256(canonical_bytes(payload)).hexdigest()


def normalize_event(record: dict | str, source: str = "jsonl") -> dict:
    """Normalize JSON objects or text without executing or trusting their data.

    Only the event ID is synthesized. Missing contextual identities remain empty
    and are listed in metadata, so unrelated events are never falsely joined.
    Re-normalizing the returned object preserves its first ingestion timestamp.
    """
    if isinstance(record, str):
        try:
            raw_size = len(record.encode("utf-8"))
        except UnicodeError as exc:
            raise EventValidationError("invalid UTF-8 input") from exc
        if raw_size > MAX_RECORD_BYTES:
            raise EventValidationError("record byte budget exceeded")
        stripped = record.strip()
        if not stripped:
            raise EventValidationError("empty record")
        if stripped[0] in "{[":
            parsed = strict_json_loads(stripped)
            if not isinstance(parsed, dict):
                raise EventValidationError("JSON event must be an object")
            record = parsed
        else:
            record = {"event_type": "log", "attributes": {"message": record.rstrip("\r\n")}}
            timestamp_match = _TEXT_TIME.match(stripped)
            if timestamp_match:
                record["occurred_at"] = timestamp_match.group(1)
    if not isinstance(record, dict):
        raise EventValidationError("record must be a JSON object or text string")
    validate_json_tree(record)
    if len(canonical_bytes(record)) > MAX_RECORD_BYTES:
        raise EventValidationError("record byte budget exceeded")
    if "schema_version" in record and (type(record["schema_version"]) is not int or record["schema_version"] != 1):
        raise EventValidationError("unsupported event schema_version")
    was_normalized = record.get("schema_version") == 1 and all(field in record for field in SEMANTIC_FIELDS)
    attributes = record.get("attributes", {})
    if not isinstance(attributes, dict):
        raise EventValidationError("attributes must be an object")
    attributes = dict(attributes)
    prior_metadata = attributes.pop("_normalization", {}) if was_normalized else {}
    attributes.pop("_normalization", None)
    for key, value in record.items():
        if key not in _KNOWN:
            if key not in attributes:
                attributes[key] = value
            elif attributes[key] != value:
                extra = attributes.setdefault("_extra_top_level", {})
                if not isinstance(extra, dict):
                    raise EventValidationError("_extra_top_level collision must be an object")
                extra[key] = value
    attributes, redactions = redact_values(attributes)
    supplied_time = _field(record, "occurred_at", None)
    missing_time = supplied_time is None or supplied_time == ""
    occurred_at = utc_now() if missing_time else normalize_timestamp(supplied_time)
    time_source = "ingestion" if missing_time else "observed"
    if was_normalized and isinstance(prior_metadata, dict) and prior_metadata.get("time_source") == "ingestion":
        time_source = "ingestion"
    event = {
        "schema_version": 1,
        "source": _string(record.get("source", source), "source", maximum=512, default="jsonl"),
        "occurred_at": occurred_at,
    }
    for name in ("actor_id", "session_id", "trace_id", "parent_id", "component_id"):
        event[name] = _string(_field(record, name), name)
    event["event_type"] = _string(_field(record, "event_type"), "event_type", maximum=128, default="log")
    event["action"] = _string(record.get("action"), "action", maximum=512, default=event["event_type"])
    event["outcome"] = _string(record.get("outcome"), "outcome", maximum=128, default="unknown")
    duration = record.get("duration_ms")
    if duration is not None and (
        isinstance(duration, bool) or not isinstance(duration, (int, float))
        or not math.isfinite(duration) or duration < 0 or duration > 31_536_000_000
    ):
        raise EventValidationError("duration_ms must be a finite nonnegative number within one year")
    event["duration_ms"] = duration
    prior_redactions = prior_metadata.get("redacted_fields", 0) if isinstance(prior_metadata, dict) else 0
    if type(prior_redactions) is not int or prior_redactions < 0 or prior_redactions > MAX_NODES:
        prior_redactions = 0
    attributes["_normalization"] = {
        "time_source": time_source,
        "missing_fields": [name for name in ("actor_id", "session_id", "trace_id", "component_id") if not event[name]],
        "redacted_fields": min(MAX_NODES, prior_redactions + redactions),
    }
    if "attestation" in record:
        if not isinstance(record["attestation"], dict):
            raise EventValidationError("attestation must be an object")
        # Attestations are data at this stage. Their exact bounded fields are
        # checked by verify_event, never accepted as trust by normalization.
        attestation, attestation_redactions = redact_values(record["attestation"])
        attributes["_normalization"]["redacted_fields"] = min(MAX_NODES, attributes["_normalization"]["redacted_fields"] + attestation_redactions)
        event["attestation"] = attestation
    event["attributes"] = attributes
    event["event_id"] = _string(_field(record, "event_id"), "event_id") or generated_event_id(event)
    validate_json_tree(event)
    if len(canonical_bytes(event)) > MAX_EVENT_BYTES:
        raise EventValidationError("normalized event byte budget exceeded")
    return event
