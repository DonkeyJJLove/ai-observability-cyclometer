"""Static, bounded response shapes for the two local analyst purposes.

These schemas carry no evidence, expected answers, producer verdicts or private
truth. The server may constrain JSON generation; the analyst still independently
validates every citation, query, attribution and tracking decision. Unsupported
servers fail visibly: callers must not retry without the schema.
"""

from __future__ import annotations

import copy
import hashlib
import json


def _text(maximum: int, minimum: int = 1) -> dict:
    return {"type": "string", "minLength": minimum, "maxLength": maximum}


def _object(properties: dict, required=None) -> dict:
    return {"type": "object", "properties": properties,
            "required": list(properties) if required is None else list(required),
            "additionalProperties": False}


def _array(items: dict, maximum: int, minimum: int = 0) -> dict:
    return {"type": "array", "items": items, "minItems": minimum, "maxItems": maximum}


def _enum(*values: str) -> dict:
    return {"type": "string", "enum": list(values)}


_ASSESSMENT = _object({
    "summary": _text(1600),
    "attribution": _enum("verified_ai_activity", "ai_like_activity", "automation", "insufficient_evidence"),
    "findings": _array(_object({
        "code": _enum("model_observation"), "severity": _enum("info", "low", "medium", "high"),
        "explanation": _text(1600),
        "evidence_ids": _array(_text(256), 1, 1),
    }), 1, 1),
    "tracking_decisions": _array(_object({
        "event_id": _text(256), "actor_id": _text(256, 0),
        "component_id": _text(256, 0), "trace_id": _text(256, 0),
        "provenance": _enum("ai", "automation", "service", "human", "observer", "unknown"),
        "verified": {"type": "boolean"},
    }), 1, 1),
    "limitations": _array(_text(500), 1, 1),
})

_OBSERVATIONS = _object({
    "additional_observations": _array(_object({
        "catalog": _text(64), "anchor_event_id": _text(256),
        "direction": _text(16), "limit": {"type": "integer", "minimum": 1, "maximum": 100},
        "filters": _object({
            "actor_id": _text(256), "session_id": _text(256), "trace_id": _text(256),
            "event_type": _text(256), "component_id": _text(256),
            "since": _text(64), "until": _text(64),
        }, required=[]),
        "reason": _text(500, 0),
    }, required=["catalog", "anchor_event_id"]), 3),
})

_SCHEMAS = {"assessment": _ASSESSMENT, "observations": _OBSERVATIONS}
ANALYST_PURPOSES = tuple(_SCHEMAS)


def _digest(value: dict) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def response_format_for(purpose: str) -> dict | None:
    """Return an independent static format; other model uses are unchanged."""
    schema = _SCHEMAS.get(purpose)
    if schema is None:
        return None
    return {"type": "json_schema", "json_schema": {
        "name": "aioc_" + purpose + "_v1", "strict": True, "schema": copy.deepcopy(schema),
    }}


def response_format_receipt(purpose: str) -> dict:
    """Identify the requested shape, not proof that a server enforced it."""
    response_format = response_format_for(purpose)
    if response_format is None:
        return {"response_format_type": None, "response_schema_name": None,
                "response_schema_sha256": None, "response_format_sha256": None}
    schema = response_format["json_schema"]
    return {"response_format_type": response_format["type"],
            "response_schema_name": schema["name"],
            "response_schema_sha256": _digest(schema["schema"]),
            "response_format_sha256": _digest(response_format)}


def analyst_response_formats() -> dict:
    """Freeze both actual wire formats as part of a generation configuration."""
    return {purpose: response_format_for(purpose) for purpose in ANALYST_PURPOSES}
