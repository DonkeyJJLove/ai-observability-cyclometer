"""Past-only forecasting with exact, store-backed repetitive-detail omission.

This module changes a model prompt, never the events passed to deterministic
analysis.  Its certificate concerns exact reconstruction and declared deterministic
queries/findings.  It cannot certify equivalence of arbitrary language-model text.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import copy
from datetime import datetime
import hashlib
import time

from .events import canonical_bytes
from .provenance import verify_event


PERCEPTION_MODES = frozenset({"full_model_context", "predictive_context"})
MAX_EVENTS = 500
MAX_SOURCE_BYTES = 8_388_608
CERTIFICATION_SCOPE = "store-backed exact reconstruction; declared deterministic queries, findings and attribution only"
_RESIDUAL_FIELDS = frozenset({"event_id", "occurred_at", "_seq", "_chain_hash", "_received_at", "duplicate", "attestation"})
_AUTHORITY_FIELDS = ("findings", "summary", "features", "attribution", "evidence_ids", "verified_ai_evidence_ids", "protected_evidence_ids")
_ROUTINE_FINDINGS = frozenset({"verified_ai_provenance", "recurring_relational_motif", "component_return_cycle", "missing_component_inventory"})
_EVENT_COLUMNS = ("event_id", "_seq", "occurred_at", "actor_id", "component_id", "trace_id", "session_id",
                  "event_type", "action", "outcome", "duration_ms", "parent_id", "source", "schema_version",
                  "_origin", "_chain_version", "attributes", "provenance_profile")
_PROVENANCE_COLUMNS = ("verified", "actor_kind", "producer", "reason")


def _digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def authority_digest(relations):
    """Commit to the complete declared deterministic result, including counts/IDs."""
    return _digest({key: relations.get(key) for key in _AUTHORITY_FIELDS})


def _micros(left, right):
    delta = datetime.fromisoformat(left.replace("Z", "+00:00")) - datetime.fromisoformat(right.replace("Z", "+00:00"))
    return delta.days * 86_400_000_000 + delta.seconds * 1_000_000 + delta.microseconds


def _lane(event):
    # Identity remains exact. Similar-looking actors/traces are never merged.
    return tuple(event.get(key, "") for key in ("actor_id", "session_id", "trace_id"))


def _public_verdict(event, trusted_producers):
    verdict = verify_event(event, trusted_producers)
    public = {key: verdict.get(key) for key in ("verified", "actor_kind", "producer", "reason")}
    producer = verdict.get("producer")
    configuration = trusted_producers.get(producer) if isinstance(producer, str) else None
    # The fingerprint is internal to a frame commitment. Keys never enter a prompt/receipt.
    trust_identity = _digest(configuration) if verdict.get("verified") and isinstance(configuration, dict) else None
    return public, trust_identity


def encode_frames(events, trusted_producers=None):
    """Build a lossless internal archive and immutable past-only prediction records.

    The archive contains raw event data and stays in memory. Persisted receipts use
    event/sequence references and hashes instead. Frames are keyed by actual bytes,
    not by digest equality, so a hash alone never authorizes omission.
    """
    if not isinstance(events, (list, tuple)) or len(events) > MAX_EVENTS:
        raise ValueError("perception requires at most 500 event rows")
    trust = copy.deepcopy(trusted_producers or {})
    rows = list(events)
    ids, sequences = [], []
    for event in rows:
        if not isinstance(event, dict) or not isinstance(event.get("event_id"), str) or not event["event_id"]:
            raise ValueError("invalid_perception_event_identity")
        seq = event.get("_seq")
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
            raise ValueError("perception_requires_ingestion_sequence")
        ids.append(event["event_id"])
        sequences.append(seq)
    if len(set(ids)) != len(ids) or len(set(sequences)) != len(sequences):
        raise ValueError("duplicate_perception_identity_or_sequence")
    rows.sort(key=lambda event: event["_seq"])
    source_bytes = canonical_bytes(rows)
    if len(source_bytes) > MAX_SOURCE_BYTES:
        raise ValueError("perception_source_byte_budget_exceeded")
    rows = copy.deepcopy(rows)
    frame_lookup, frames, occurrences, decisions = {}, [], [], []
    histories, lane_events, transitions = defaultdict(list), defaultdict(list), defaultdict(Counter)
    seen_by_id = {}
    semantic_hashes = {}
    for event in rows:
        lane = _lane(event)
        history = histories[lane]
        past_context = tuple(history[-2:])
        counts = transitions[(lane, past_context)] if len(past_context) == 2 else Counter()
        ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        prediction = None
        support = 0
        if ranked and ranked[0][1] >= 2 and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
            prediction, support = ranked[0]
        # Prediction is fixed above, before computing the current event's frame.
        verdict, trust_identity = _public_verdict(event, trust)
        semantic = {key: value for key, value in event.items() if key not in _RESIDUAL_FIELDS}
        semantic_hash = _digest(semantic)
        previous = lane_events[lane][-1] if lane_events[lane] else None
        parent_id = event.get("parent_id", "")
        parent = seen_by_id.get(parent_id)
        recent_components = [item.get("component_id", "") for item in lane_events[lane][-2:]] + [event.get("component_id", "")]
        role_names = {}
        roles = [role_names.setdefault(component, "c" + str(len(role_names))) if component else "unknown"
                 for component in recent_components]
        relation = {
            "previous_semantic_sha256": semantic_hashes.get(previous["event_id"]) if previous else None,
            "gap_microseconds": _micros(event["occurred_at"], previous["occurred_at"]) if previous else None,
            "recent_component_roles": roles,
            "parent_status": "none" if not parent_id else ("seen_in_past" if parent else "not_seen_in_past"),
            "parent_semantic_sha256": semantic_hashes.get(parent_id),
            "parent_gap_microseconds": _micros(event["occurred_at"], parent["occurred_at"]) if parent else None,
        }
        frame = {"semantic": semantic, "provenance": verdict, "trust_identity_sha256": trust_identity,
                 "relation": relation}
        frame_bytes = canonical_bytes(frame)
        frame_index = frame_lookup.get(frame_bytes)
        novel = frame_index is None
        if novel:
            frame_index = len(frames)
            frame_lookup[frame_bytes] = frame_index
            frames.append(frame)
        matched = prediction is not None and prediction == frame_index
        unsafe_provenance = "attestation" in event and verdict.get("verified") is not True
        temporal_discrepancy = ((relation["gap_microseconds"] is not None and relation["gap_microseconds"] < 0)
                                or (relation["parent_gap_microseconds"] is not None and relation["parent_gap_microseconds"] < 0))
        residual = {key: value for key, value in event.items() if key in _RESIDUAL_FIELDS}
        occurrences.append({"frame_index": frame_index, "residual": residual})
        decisions.append({"event_id": event["event_id"], "seq": event["_seq"], "frame_index": frame_index,
                          "frame_sha256": hashlib.sha256(frame_bytes).hexdigest(),
                          "predicted_frame_index": prediction, "prediction_support": support,
                          "prediction_match": matched, "novel": novel,
                          "unsafe_provenance": unsafe_provenance, "temporal_discrepancy": temporal_discrepancy,
                          "missing_context": any(not event.get(key) for key in ("actor_id", "session_id", "trace_id", "component_id")),
                          "provenance": verdict})
        # Learn only after recording the prediction and checking the actual row.
        if len(past_context) == 2:
            transitions[(lane, past_context)][frame_index] += 1
        history.append(frame_index)
        lane_events[lane].append(event)
        seen_by_id[event["event_id"]] = event
        semantic_hashes[event["event_id"]] = semantic_hash
    archive = {"version": 1, "frames": frames, "occurrences": occurrences}
    return archive, decisions, rows


def decode_frames(archive):
    """Reconstruct all original event fields from the internal exact archive."""
    if not isinstance(archive, dict) or archive.get("version") != 1:
        raise ValueError("unsupported_perception_archive")
    frames, occurrences = archive.get("frames"), archive.get("occurrences")
    if not isinstance(frames, list) or not isinstance(occurrences, list) or len(occurrences) > MAX_EVENTS:
        raise ValueError("invalid_perception_archive")
    result = []
    for occurrence in occurrences:
        index = occurrence["frame_index"]
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(frames):
            raise ValueError("invalid_perception_frame_reference")
        event = copy.deepcopy(frames[index]["semantic"])
        residual = occurrence["residual"]
        if not isinstance(residual, dict) or set(event).intersection(residual):
            raise ValueError("overlapping_perception_residual")
        event.update(copy.deepcopy(residual))
        result.append(event)
    return result


def _default_projection(event, verdict):
    # No truncation of novel attributes: if mandatory content cannot fit, fail
    # closed at the context budget instead of silently hiding a changed value.
    fields = ("schema_version", "event_id", "source", "occurred_at", "_seq", "_origin", "_chain_version",
              "actor_id", "session_id", "trace_id", "parent_id", "event_type", "component_id",
              "action", "outcome", "duration_ms", "attributes")
    projected = {key: copy.deepcopy(event[key]) for key in fields if key in event and event[key] not in (None, "")}
    projected["provenance_status"] = dict(verdict)
    projected["verified_ai_provenance"] = verdict.get("verified") is True and verdict.get("actor_kind") == "ai"
    return projected


def _make_context(rows, decisions, retained, representatives, relations, mode):
    groups = {}
    full_rows, profiles, profile_lookup = [], [], {}
    for event, decision in zip(rows, decisions):
        event_id = event["event_id"]
        if event_id in retained:
            projection = _default_projection(event, decision["provenance"])
            verdict = projection.pop("provenance_status")
            projection.pop("verified_ai_provenance")
            profile_tuple = tuple(verdict.get(key) for key in _PROVENANCE_COLUMNS)
            if profile_tuple not in profile_lookup:
                profile_lookup[profile_tuple] = len(profiles)
                profiles.append(list(profile_tuple))
            projection["provenance_profile"] = profile_lookup[profile_tuple]
            full_rows.append([projection.get(key) for key in _EVENT_COLUMNS])
        else:
            frame = decision["frame_index"]
            group = groups.setdefault(frame, {
                "representative_event_id": representatives[frame],
                "occurrences": [],
            })
            group["occurrences"].append([event_id, event["_seq"], event["occurred_at"]])
    for group in groups.values():
        group["count"] = len(group["occurrences"])
    sequences = {event["event_id"]: event["_seq"] for event in rows}
    verified = [item["event_id"] for item in decisions
                if item["provenance"].get("verified") is True and item["provenance"].get("actor_kind") == "ai"]
    findings = []
    for finding in relations.get("findings", []):
        value = {key: copy.deepcopy(item) for key, item in finding.items() if key != "evidence_ids"}
        value["evidence_seq"] = [sequences[item] for item in finding.get("evidence_ids", [])]
        findings.append(value)
    summary = relations.get("summary", {})
    if isinstance(summary, dict):
        # Standard trust/coverage caveats are supplied once in the common system
        # message. The full authoritative summary remains in the case and digest.
        summary = {key: value for key, value in summary.items() if key not in {"limitations", "attribution_basis"}}
    return {"format": "event_table_v1", "event_columns": list(_EVENT_COLUMNS), "event_rows": full_rows,
            "provenance_columns": list(_PROVENANCE_COLUMNS), "provenance_profiles": profiles,
            "occurrence_columns": ["event_id", "_seq", "occurred_at"], "repetition_groups": list(groups.values()),
            "omitted_evidence_count": 0, "omitted_detail_count": len(rows) - len(full_rows),
            "deterministic_attribution": relations.get("attribution", "insufficient_evidence"),
            "deterministic_summary": summary, "deterministic_findings": findings,
            "verified_ai_evidence_ids": verified,
            "perception_mode": mode}


def model_context_events(context):
    """Decode the public, lossless model-field projection (not raw attestations)."""
    if context.get("format") != "event_table_v1" or context.get("event_columns") != list(_EVENT_COLUMNS):
        raise ValueError("unsupported_model_context_format")
    profiles = [dict(zip(_PROVENANCE_COLUMNS, values, strict=True)) for values in context["provenance_profiles"]]
    by_id = {}
    for values in context["event_rows"]:
        row = dict(zip(_EVENT_COLUMNS, values, strict=True))
        profile_index = row.pop("provenance_profile")
        if not isinstance(profile_index, int) or isinstance(profile_index, bool) or not 0 <= profile_index < len(profiles):
            raise ValueError("invalid_model_provenance_reference")
        row = {key: copy.deepcopy(value) for key, value in row.items() if value is not None}
        row["provenance_status"] = dict(profiles[profile_index])
        row["verified_ai_provenance"] = row["provenance_status"]["verified"] is True and row["provenance_status"]["actor_kind"] == "ai"
        if row["event_id"] in by_id:
            raise ValueError("duplicate_model_event_identity")
        by_id[row["event_id"]] = row
    for group in context["repetition_groups"]:
        representative = by_id[group["representative_event_id"]]
        for values in group["occurrences"]:
            residual = dict(zip(("event_id", "_seq", "occurred_at"), values, strict=True))
            if residual["event_id"] in by_id:
                raise ValueError("duplicate_model_occurrence_identity")
            row = copy.deepcopy(representative)
            row.update(residual)
            by_id[row["event_id"]] = row
    return sorted(by_id.values(), key=lambda event: event["_seq"])


def context_evidence_ids(context):
    return [event["event_id"] for event in model_context_events(context)]


def select_perception(events, relations, *, mode="predictive_context", trusted_producers=None,
                      protected_ids=(), snapshot_last_seq=None, max_context_chars=48_000):
    """Return {context, receipt, eligible} for a model call over a fixed snapshot.

    Every actual deterministic finding citation remains represented. Security
    contributors and routine citation landmarks retain full detail. Novel, unexpected,
    newly acquired, invalidly attested and temporally inconsistent events remain
    full rows. Ordinary exact-frame and run-length byte baselines are computed on
    the same frames/guard; no model-quality comparison is inferred from them.
    """
    if not isinstance(mode, str) or mode not in PERCEPTION_MODES:
        raise ValueError("unknown perception_mode")
    if isinstance(max_context_chars, bool) or not isinstance(max_context_chars, int) or not 1 <= max_context_chars <= 100_000:
        raise ValueError("invalid perception context budget")
    started = time.monotonic()
    receipt = {"schema_version": 1, "mode": mode, "algorithm": "past_only_order2_exact_frame_v1",
               "certification_scope": CERTIFICATION_SCOPE, "model_text_equivalence_certified": False,
               "decoder_requires_store_backed_residuals": True, "standalone_model_context_lossless": False,
               "snapshot_last_seq": snapshot_last_seq, "max_context_chars": max_context_chars,
               "fallback": False, "fallback_reasons": [], "certified": False}
    try:
        archive, decisions, rows = encode_frames(events, trusted_producers)
        if snapshot_last_seq is not None and (isinstance(snapshot_last_seq, bool) or not isinstance(snapshot_last_seq, int)
                                             or snapshot_last_seq < 0 or any(row["_seq"] > snapshot_last_seq for row in rows)):
            raise ValueError("perception_snapshot_boundary_mismatch")
        decoded = decode_frames(archive)
        source_bytes = canonical_bytes(rows)
        reconstructed_bytes = canonical_bytes(decoded)
        if source_bytes != reconstructed_bytes:
            raise ValueError("perception_reconstruction_mismatch")
    except (ValueError, KeyError, TypeError, OverflowError, AttributeError) as exc:
        receipt.update(status="guard_refused", fallback=True, fallback_reasons=[str(exc)[:160]],
                       original_event_count=len(events) if isinstance(events, (list, tuple)) else 0,
                       shown_event_count=0, omitted_event_count=0, guard_wall_ms=round((time.monotonic() - started) * 1000, 3))
        return {"context": None, "receipt": receipt, "eligible": False}

    ids = [row["event_id"] for row in rows]
    known = set(ids)
    citation_ids = {event_id for finding in relations.get("findings", []) for event_id in finding.get("evidence_ids", [])}
    full_detail_citation_ids = set()
    routine_citation_ids = set()
    for finding in relations.get("findings", []):
        cited = finding.get("evidence_ids", [])
        if finding.get("code") in _ROUTINE_FINDINGS:
            routine_citation_ids.update(cited)
            if cited:
                full_detail_citation_ids.update((cited[0], cited[-1]))
        else:
            full_detail_citation_ids.update(cited)
    new_ids = set(protected_ids)
    security_ids = relations.get("protected_evidence_ids")
    if security_ids is None:
        # Older analyzers cannot expose complete contributors behind shortened
        # display citations. Preserve the entire source if any security finding
        # is present instead of certifying an incomplete protection set.
        security_ids = list(known) if any(item.get("code") not in _ROUTINE_FINDINGS for item in relations.get("findings", [])) else []
        if security_ids:
            receipt["fallback"] = True
            receipt["fallback_reasons"].append("complete_security_coverage_unavailable")
    if not isinstance(security_ids, list) or any(not isinstance(item, str) for item in security_ids):
        security_ids = ["[invalid security coverage]"]
    security_ids = set(security_ids)
    if not citation_ids.issubset(known) or not new_ids.issubset(known) or not security_ids.issubset(known):
        receipt.update(status="guard_refused", fallback=True, fallback_reasons=["unknown_protected_evidence"],
                       original_event_count=len(rows), shown_event_count=0, omitted_event_count=0,
                       guard_wall_ms=round((time.monotonic() - started) * 1000, 3))
        return {"context": None, "receipt": receipt, "eligible": False}
    representatives, last_by_frame = {}, {}
    for decision in decisions:
        representatives.setdefault(decision["frame_index"], decision["event_id"])
        last_by_frame[decision["frame_index"]] = decision["event_id"]
    parent_ids = {row.get("parent_id") for row in rows if row.get("parent_id") in known}
    boundary_ids = set(representatives.values()) | set(last_by_frame.values())
    protected = full_detail_citation_ids | security_ids | new_ids | parent_ids | boundary_ids
    retained, exact_retained, run_retained = set(), set(), set()
    reasons = {}
    previous_frame = None
    for decision in decisions:
        event_id = decision["event_id"]
        frame = decision["frame_index"]
        mandatory = []
        if event_id in full_detail_citation_ids:
            mandatory.append("deterministic_finding_citation")
        if event_id in security_ids:
            mandatory.append("security_finding_contributor")
        if event_id in new_ids:
            mandatory.append("newly_acquired_observation")
        if event_id in parent_ids:
            mandatory.append("referenced_parent")
        if event_id in boundary_ids:
            mandatory.append("frame_boundary")
        if decision["unsafe_provenance"]:
            mandatory.append("invalid_or_unknown_provenance")
        if decision["temporal_discrepancy"]:
            mandatory.append("temporal_discrepancy")
        if decision["missing_context"]:
            mandatory.append("missing_correlation_context")
        if decision["novel"]:
            mandatory.append("novel_semantic_or_relational_frame")
        predictive_reasons = list(mandatory)
        if not decision["prediction_match"]:
            predictive_reasons.append("prediction_miss" if decision["predicted_frame_index"] is not None else "insufficient_past_support")
        if mode == "full_model_context":
            predictive_reasons.append("full_context_baseline")
        if predictive_reasons:
            retained.add(event_id)
            reasons[event_id] = predictive_reasons
        else:
            reasons[event_id] = ["predicted_exact_repetition"]
        if mandatory:
            exact_retained.add(event_id)
        if mandatory or previous_frame != frame:
            run_retained.add(event_id)
        previous_frame = frame

    full_context = _make_context(rows, decisions, known, representatives, relations, "full_model_context")
    selected_context = _make_context(rows, decisions, retained, representatives, relations, mode)
    exact_context = _make_context(rows, decisions, exact_retained, representatives, relations, "predictive_context")
    run_context = _make_context(rows, decisions, run_retained, representatives, relations, "predictive_context")
    full_bytes = canonical_bytes(full_context)
    selected_bytes = canonical_bytes(selected_context)
    exact_bytes = canonical_bytes(exact_context)
    run_bytes = canonical_bytes(run_context)
    expected_projection = [_default_projection(row, decision["provenance"]) for row, decision in zip(rows, decisions)]
    model_projection_equal = canonical_bytes(model_context_events(selected_context)) == canonical_bytes(expected_projection)
    if not model_projection_equal:
        receipt.update(status="guard_refused", fallback=True, fallback_reasons=["model_projection_reconstruction_mismatch"],
                       original_event_count=len(rows), shown_event_count=0, omitted_event_count=0,
                       guard_wall_ms=round((time.monotonic() - started) * 1000, 3))
        return {"context": None, "receipt": receipt, "eligible": False}
    if mode == "predictive_context" and (retained == known or len(selected_bytes) >= len(full_bytes)):
        receipt["fallback"] = True
        receipt["fallback_reasons"].append("no_certified_repetition" if retained == known else "compression_not_smaller")
        retained = set(known)
        selected_context = full_context
        selected_bytes = full_bytes
        for event_id in ids:
            if reasons[event_id] == ["predicted_exact_repetition"]:
                reasons[event_id] = ["full_context_cost_fallback"]
    omitted = known - retained
    shown_ids = [event_id for event_id in ids if event_id in retained]
    omitted_ids = [event_id for event_id in ids if event_id in omitted]
    source_membership = [[row["event_id"], row["_seq"]] for row in rows]
    source_hash = hashlib.sha256(source_bytes).hexdigest()
    context_chars = len(selected_bytes.decode("utf-8"))
    eligible = context_chars <= max_context_chars
    if not eligible:
        receipt["fallback"] = True
        receipt["fallback_reasons"].append("required_context_exceeds_budget")
    receipt.update({
        "status": "certified" if eligible else "context_budget_exceeded", "certified": True,
        "original_event_count": len(rows), "shown_event_count": len(retained), "omitted_event_count": len(omitted),
        "ledger_event_count": len(omitted), "model_visible_event_count": len(rows),
        "shown_evidence_ids": shown_ids, "omitted_evidence_ids": omitted_ids,
        "protected_evidence_ids": [item for item in ids if item in protected],
        "finding_citation_evidence_ids": [item for item in ids if item in citation_ids],
        "full_detail_citation_evidence_ids": [item for item in ids if item in full_detail_citation_ids],
        "routine_repetition_citation_evidence_ids": [item for item in ids if item in routine_citation_ids],
        "all_finding_citations_represented": citation_ids.issubset(known),
        "security_protected_evidence_ids": [item for item in ids if item in security_ids],
        "all_protected_retained": protected.issubset(retained),
        "new_evidence_ids": [item for item in ids if item in new_ids],
        "novel_evidence_ids": [item["event_id"] for item in decisions if item["novel"]],
        "unexpected_evidence_ids": [item["event_id"] for item in decisions if item["predicted_frame_index"] is not None and not item["prediction_match"]],
        "source_events_sha256": source_hash, "reconstruction_sha256": hashlib.sha256(reconstructed_bytes).hexdigest(),
        "input_reconstruction_equal": source_bytes == reconstructed_bytes,
        "model_projection_reconstruction_equal": model_projection_equal,
        "source_membership_sha256": _digest(source_membership),
        "shown_membership_sha256": _digest([item for item in source_membership if item[0] in retained]),
        "omitted_membership_sha256": _digest([item for item in source_membership if item[0] in omitted]),
        "authority_sha256": authority_digest(relations), "frame_dictionary_sha256": _digest(archive["frames"]),
        "model_context_format": "event_table_v1", "context_sha256": hashlib.sha256(selected_bytes).hexdigest(),
        "context_bytes": len(selected_bytes), "context_chars": context_chars,
        "full_context_bytes": len(full_bytes), "exact_frame_baseline_context_bytes": len(exact_bytes),
        "run_length_baseline_context_bytes": len(run_bytes),
        "baseline_metric_scope": "serialized context only; counterfactual baselines did not call a model",
        "omission_fraction": round(len(omitted) / len(rows), 6) if rows else 0.0,
        "context_byte_reduction_fraction": round(1 - len(selected_bytes) / len(full_bytes), 6) if full_bytes else 0.0,
        "predictor": {"order": 2, "minimum_past_support": 2, "update_after_prediction": True,
                      "predictions": sum(item["predicted_frame_index"] is not None for item in decisions),
                      "matches": sum(item["prediction_match"] for item in decisions),
                      "abstentions": sum(item["predicted_frame_index"] is None for item in decisions)},
        "retention_reason_counts": dict(Counter(reason for item in shown_ids for reason in reasons[item])),
        "decisions": [{"event_id": item, "disposition": "shown" if item in retained else "ledger_reference", "reasons": reasons[item]} for item in ids],
        "omission_reference_fields": ["event_id", "seq", "representative_event_id", "raw_event_sha256"],
        "omission_references": [[row["event_id"], row["_seq"], representatives[decision["frame_index"]], _digest(row)]
                                for row, decision in zip(rows, decisions) if row["event_id"] in omitted],
        "guard_wall_ms": round((time.monotonic() - started) * 1000, 3),
    })
    return {"context": selected_context if eligible else None, "receipt": receipt, "eligible": eligible}
