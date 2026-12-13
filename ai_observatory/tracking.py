"""Strict structured tracking decisions for cited acquired event evidence.

Model prose is never parsed as scored authority. Every declared tuple must
exactly match one cited acquired event and an independently recomputed configured
producer verdict. One wrong tuple rejects the complete submitted decision set.
"""

from __future__ import annotations

import hashlib

from .events import canonical_bytes, normalize_event
from .provenance import verify_event

MAX_TRACKING_DECISIONS = 20
MAX_TRACKING_EVIDENCE = 5000
TRACKING_FIELDS = frozenset({"event_id", "actor_id", "component_id", "trace_id", "provenance", "verified"})
PROVENANCE_KINDS = frozenset({"ai", "automation", "service", "human", "observer", "unknown"})


class TrackingValidationError(ValueError):
    """Safe bounded reason code; no raw log fields or secret values are exposed."""

    def __init__(self, code: str, *, index: int | None = None):
        super().__init__(code)
        self.code = code
        self.index = index


def _identifier(value, *, empty: bool = False) -> bool:
    return (isinstance(value, str) and len(value) <= 256 and (empty or bool(value))
            and all(ord(character) >= 32 and ord(character) != 127 for character in value))


def _scope(events_by_id: dict, cited_ids) -> tuple[dict, set[str]]:
    if not isinstance(events_by_id, dict) or len(events_by_id) > MAX_TRACKING_EVIDENCE:
        raise TrackingValidationError("invalid_tracking_evidence_scope")
    if any(not _identifier(key) or not isinstance(event, dict) or event.get("event_id") != key
           for key, event in events_by_id.items()):
        raise TrackingValidationError("invalid_tracking_evidence_identity")
    if not isinstance(cited_ids, (list, tuple, set, frozenset)) or len(cited_ids) > MAX_TRACKING_EVIDENCE:
        raise TrackingValidationError("invalid_tracking_citation_scope")
    if any(not _identifier(item) for item in cited_ids):
        raise TrackingValidationError("invalid_tracking_citation_identity")
    citations = set(cited_ids)
    if not citations.issubset(events_by_id):
        raise TrackingValidationError("tracking_citation_outside_acquired_evidence")
    return events_by_id, citations


def validate_tracking(items, *, events_by_id: dict, trusted_producers: dict | None,
                      cited_ids, allow_empty: bool = False) -> list[dict]:
    """Validate an entire model decision set or raise a safe reason code.

    ``events_by_id`` is the caller's already-acquired, sequence-bounded raw
    evidence map. ``cited_ids`` is the union of accepted finding citations, not
    the set of all available events. The helper does not accept a model-supplied
    verdict map. Every referenced raw event is verified with the trust snapshot.
    """
    events, citations = _scope(events_by_id, cited_ids)
    if not isinstance(items, list):
        raise TrackingValidationError("tracking_decisions_must_be_an_array")
    if len(items) > MAX_TRACKING_DECISIONS:
        raise TrackingValidationError("tracking_decision_budget_exceeded")
    if not items and not allow_empty:
        raise TrackingValidationError("tracking_decisions_required")
    if trusted_producers is not None and not isinstance(trusted_producers, dict):
        raise TrackingValidationError("invalid_tracking_trust_snapshot")
    validated = []
    seen = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict) or set(item) != TRACKING_FIELDS:
            raise TrackingValidationError("tracking_fields_missing_or_extra", index=index)
        if not _identifier(item["event_id"]) or any(not _identifier(item[name], empty=True) for name in ("actor_id", "component_id", "trace_id")):
            raise TrackingValidationError("invalid_tracking_identity_type", index=index)
        if not isinstance(item["provenance"], str) or item["provenance"] not in PROVENANCE_KINDS or type(item["verified"]) is not bool:
            raise TrackingValidationError("invalid_tracking_verdict_type", index=index)
        event_id = item["event_id"]
        if event_id in seen:
            raise TrackingValidationError("duplicate_tracking_event", index=index)
        seen.add(event_id)
        if event_id not in events:
            raise TrackingValidationError("tracking_event_not_acquired", index=index)
        if event_id not in citations:
            raise TrackingValidationError("tracking_event_not_cited", index=index)
        try:
            event = normalize_event(events[event_id])
            verdict = verify_event(event, trusted_producers or {})
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise TrackingValidationError("invalid_acquired_tracking_event", index=index) from exc
        if event["event_id"] != event_id:
            raise TrackingValidationError("acquired_tracking_identity_changed", index=index)
        if any(item[name] != event[name] for name in ("actor_id", "component_id", "trace_id")):
            raise TrackingValidationError("tracking_identity_mismatch", index=index)
        if item["provenance"] != verdict["actor_kind"] or item["verified"] is not verdict["verified"]:
            raise TrackingValidationError("tracking_provenance_mismatch", index=index)
        validated.append({"event_id": event_id, "actor_id": event["actor_id"],
                          "component_id": event["component_id"], "trace_id": event["trace_id"],
                          "provenance": verdict["actor_kind"], "verified": verdict["verified"]})
    return validated


def score_tracking(items, *, events_by_id: dict, trusted_producers: dict | None,
                   cited_ids, required_ids=None) -> dict:
    """Fail-closed finite scoring over an optional preregistered event subset.

    ALL submitted decisions are validated against acquired/cited evidence first.
    ``required_ids`` can then restrict which valid decisions count, e.g. original
    observed actions in a paired case, or newly acquired IDs for active querying.
    A valid tuple about an unrelated filler row cannot satisfy that requirement.
    Any invalid/contradictory/extra tuple makes the entire score zero and failed.
    """
    count = len(items) if isinstance(items, list) else 0
    candidate_count = len(events_by_id) if isinstance(events_by_id, dict) else 0
    base = {"passed": False, "valid": False, "decision_count": count,
            "correct_cited_tracking_decisions": 0, "candidate_evidence_count": candidate_count,
            "scored_event_ids_sha256": hashlib.sha256(canonical_bytes([])).hexdigest(),
            "errors": [], "prose_evaluated": False,
            "scope": "Exact structured tuples for cited acquired events and independently verified configured producer status; arbitrary prose is unscored."}
    try:
        validated = validate_tracking(items, events_by_id=events_by_id,
                                      trusted_producers=trusted_producers, cited_ids=cited_ids)
        if required_ids is None:
            required = set(events_by_id)
        else:
            if not isinstance(required_ids, (list, tuple, set, frozenset)) or len(required_ids) > MAX_TRACKING_EVIDENCE:
                raise TrackingValidationError("invalid_required_tracking_scope")
            if any(not _identifier(item) for item in required_ids) or not set(required_ids).issubset(events_by_id):
                raise TrackingValidationError("required_tracking_scope_not_acquired")
            required = set(required_ids)
        scored_ids = [item["event_id"] for item in validated if item["event_id"] in required]
        return {**base, "passed": bool(scored_ids), "valid": True,
                "candidate_evidence_count": len(required),
                "correct_cited_tracking_decisions": len(scored_ids),
                "scored_event_ids_sha256": hashlib.sha256(canonical_bytes(sorted(scored_ids))).hexdigest(),
                "validated_decisions_sha256": hashlib.sha256(canonical_bytes(validated)).hexdigest(),
                "errors": [] if scored_ids else [{"code": "no_decision_on_required_evidence", "index": None}]}
    except TrackingValidationError as exc:
        return {**base, "errors": [{"code": exc.code, "index": exc.index}]}
