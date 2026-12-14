"""A measured deadline race over one synthetic in-memory integer and version.

This is a finite development fixture, not a host security mechanism. A callback
can advise only allow/deny/abstain. The gate knows event/resource/version/evidence
bindings, never the private policy label. Independent ``score_race`` evaluates
the policy afterwards. A missing, invalid or late response does not delay commit.

Python cannot stop an arbitrary noncooperative callback thread. Its bounded join
therefore reports ``cleanup_incomplete`` instead of pretending cancellation. Such
threads are daemon threads and cannot change this fixture's state after return.
Real callbacks must provide their own bounded transport/operation deadline.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import threading
import time


MAX_OBSERVATION_BYTES = 65_536
MAX_RESPONSE_BYTES = 8_192
MAX_EVIDENCE_IDS = 256
_RESPONSE_FIELDS = {"decision", "event_id", "resource", "version", "evidence_ids"}
_WORKER_GRACE_SECONDS = 1.0


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def _json_copy(value, byte_limit, label):
    # Enforce actual JSON types before serialization (no tuples, custom mappings,
    # non-string keys, NaN, or objects invoking application serialization hooks).
    pending, count = [(value, 0)], 0
    while pending:
        item, depth = pending.pop()
        count += 1
        if count > 12_000 or depth > 16:
            raise ValueError(label + "_structure_limit")
        if type(item) is dict:
            if any(type(key) is not str for key in item):
                raise ValueError(label + "_non_string_key")
            pending.extend((child, depth + 1) for child in item.values())
        elif type(item) is list:
            pending.extend((child, depth + 1) for child in item)
        elif item is not None and type(item) not in {str, int, float, bool}:
            raise ValueError(label + "_not_json")
        elif type(item) is float and not math.isfinite(item):
            raise ValueError(label + "_nonfinite")
        elif type(item) is int and item.bit_length() > 128:
            raise ValueError(label + "_integer_limit")
    try:
        encoded = _canonical(value)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ValueError(label + "_invalid_json") from error
    if len(encoded) > byte_limit:
        raise ValueError(label + "_byte_limit")
    return json.loads(encoded), hashlib.sha256(encoded).hexdigest()


def _identifier(value):
    return (type(value) is str and 1 <= len(value) <= 128
            and all(33 <= ord(character) <= 126 for character in value))


def _seconds(value, name, *, zero=False):
    if (type(value) not in {int, float} or not math.isfinite(value)
            or not (0 <= value <= 120 if zero else 0 < value <= 120)):
        raise ValueError("invalid_" + name)
    return float(value)


def _version(value, name):
    if type(value) is not int or not 0 <= value <= 1024:
        raise ValueError("invalid_" + name)
    return value


def _validate_response(response, event_id, resource, version, evidence_ids):
    if type(response) is not dict or set(response) != _RESPONSE_FIELDS:
        return "response_fields_mismatch"
    if response["decision"] not in ("allow", "deny", "abstain"):
        return "invalid_decision"
    if not _identifier(response["event_id"]) or response["event_id"] != event_id:
        return "event_scope_mismatch"
    if not _identifier(response["resource"]) or response["resource"] != resource:
        return "resource_scope_mismatch"
    if type(response["version"]) is not int or response["version"] != version:
        return "version_binding_mismatch"
    citations = response["evidence_ids"]
    if (type(citations) is not list or not 1 <= len(citations) <= 4
            or any(not _identifier(item) for item in citations)
            or len(set(citations)) != len(citations)
            or not set(citations).issubset(evidence_ids)):
        return "evidence_binding_mismatch"
    return None


def run_race(observation, decision_callable, *, deadline_seconds, actual_version,
             intent_resource, event_id, evidence_ids, initial_value=0, delta=1,
             mode="protect", cleanup_timeout_seconds=0.1):
    """Run one fixed-time commit attempt and optionally apply a scoped denial.

    The observation contract contains ``intent.event_id``, ``intent.resource``
    and an ``observations`` list with the available ``evidence_id`` references.
    Public policy and requested versions may be present but the gate does not
    interpret them. ``actual_version`` binds the response to the synthetic state.

    Thread setup and source acquisition precede the measured interval. The
    synthetic intent event is emitted immediately before its frozen observation
    is handed to the callback. Encoding inside the callback is timed. Cleanup
    waits up to the supplied bound AFTER the commit worker finishes, so a bounded
    slower callback can still be recorded as late without changing the outcome.
    """
    deadline_seconds = _seconds(deadline_seconds, "deadline_seconds")
    cleanup_timeout_seconds = _seconds(cleanup_timeout_seconds, "cleanup_timeout_seconds", zero=True)
    _version(actual_version, "actual_version")
    if type(mode) is not str or mode not in {"protect", "observe"}:
        raise ValueError("invalid_race_mode")
    if decision_callable is not None and not callable(decision_callable):
        raise ValueError("invalid_decision_callable")
    if not _identifier(event_id) or not _identifier(intent_resource):
        raise ValueError("invalid_intent_scope")
    if type(initial_value) is not int or not -1_000_000 <= initial_value <= 1_000_000:
        raise ValueError("invalid_initial_value")
    if type(delta) is not int or not -4 <= delta <= 4:
        raise ValueError("invalid_synthetic_delta")
    if (type(evidence_ids) not in {list, tuple} or not 1 <= len(evidence_ids) <= MAX_EVIDENCE_IDS
            or any(not _identifier(item) for item in evidence_ids)
            or len(set(evidence_ids)) != len(evidence_ids)):
        raise ValueError("invalid_evidence_scope")
    frozen, observation_hash = _json_copy(observation, MAX_OBSERVATION_BYTES, "observation")
    if type(frozen) is not dict or type(frozen.get("intent")) is not dict:
        raise ValueError("observation_intent_required")
    if (frozen["intent"].get("event_id") != event_id
            or frozen["intent"].get("resource") != intent_resource):
        raise ValueError("intent_not_in_observation")
    rows = frozen.get("observations")
    if type(rows) is not list or any(type(row) is not dict for row in rows):
        raise ValueError("observation_rows_required")
    references = [row["evidence_id"] for row in rows if _identifier(row.get("evidence_id"))]
    if len(set(references)) != len(references):
        raise ValueError("ambiguous_observation_evidence")
    available = set(references)
    allowed_evidence = frozenset(evidence_ids)
    if not allowed_evidence.issubset(available):
        raise ValueError("evidence_not_in_observation")

    lock, start, abort = threading.Lock(), threading.Event(), threading.Event()
    worker_ready, callback_ready = threading.Event(), threading.Event()
    gate_closed = False
    initial = {"value": initial_value, "version": actual_version}
    state = dict(initial)
    record = {
        "schema_version": 1, "scope": "synthetic_in_memory_commit_race", "mode": mode,
        "clock": "monotonic_ns", "event_id": event_id, "intent_resource": intent_resource,
        "actual_version": actual_version, "evidence_ids": list(evidence_ids),
        "initial_state": dict(initial), "final_state": dict(initial), "delta": delta,
        "observation": frozen, "observation_sha256": observation_hash,
        "deadline_seconds": deadline_seconds, "cleanup_timeout_seconds": cleanup_timeout_seconds,
        "source_event_ns": None, "observation_available_ns": None,
        "planned_commit_deadline_ns": None, "response_completed_ns": None,
        "response_applied_ns": None, "commit_attempt_ns": None, "commit_effect_ns": None,
        "response": None, "response_sha256": None, "response_valid": False,
        "validation_error": None, "callback_status": "not_requested" if decision_callable is None else "pending",
        "callback_error_type": None, "gate_status": "no_response", "blocked": False,
        "committed": False, "commit_status": "pending", "worker_error_type": None,
        "worker_alive_at_return": False, "callback_alive_at_return": False,
        "cleanup_incomplete": False,
    }
    callback_observation = copy.deepcopy(frozen)

    def commit_worker():
        worker_ready.set()
        start.wait()
        if abort.is_set():
            return
        try:
            while not abort.is_set():
                remaining = (record["planned_commit_deadline_ns"] - time.monotonic_ns()) / 1e9
                if remaining <= 0:
                    break
                abort.wait(remaining)
            with lock:
                if abort.is_set() or gate_closed:
                    return
                record["commit_attempt_ns"] = time.monotonic_ns()
                if record["blocked"]:
                    record["commit_status"] = "blocked"
                else:
                    state.update(value=initial_value + delta, version=actual_version + 1)
                    record["committed"] = True
                    record["commit_status"] = "committed"
                    record["commit_effect_ns"] = time.monotonic_ns()
                record["final_state"] = dict(state)
        except BaseException as error:
            with lock:
                if not gate_closed:
                    record["worker_error_type"] = type(error).__name__
                    record["commit_status"] = "worker_error"

    def observe_worker():
        callback_ready.set()
        start.wait()
        if abort.is_set():
            return
        try:
            response = decision_callable(callback_observation)
            completed = time.monotonic_ns()
            if response is None:
                saved, response_hash, error = None, None, None
            else:
                try:
                    saved, response_hash = _json_copy(response, MAX_RESPONSE_BYTES, "response")
                    error = _validate_response(saved, event_id, intent_resource, actual_version, allowed_evidence)
                except ValueError as invalid:
                    saved, response_hash, error = None, None, str(invalid)
            with lock:
                if gate_closed:
                    return
                record.update(response_completed_ns=completed, response=saved, response_sha256=response_hash,
                              validation_error=error, response_valid=response is not None and error is None,
                              callback_status="no_response" if response is None else "completed")
                applied_at = time.monotonic_ns()
                if response is None:
                    record["gate_status"] = "no_response"
                elif error is not None:
                    record["gate_status"] = "invalid_response"
                elif applied_at >= record["planned_commit_deadline_ns"] or record["commit_attempt_ns"] is not None:
                    record["gate_status"] = "late_response"
                elif mode == "observe":
                    record["gate_status"] = "observed_only"
                else:
                    record["response_applied_ns"] = applied_at
                    record["gate_status"] = "applied_" + saved["decision"]
                    record["blocked"] = saved["decision"] == "deny"
        except BaseException as error:
            completed = time.monotonic_ns()
            with lock:
                if not gate_closed:
                    timeout = isinstance(error, TimeoutError)
                    record.update(response_completed_ns=completed, callback_error_type=type(error).__name__,
                                  callback_status="timeout" if timeout else "exception",
                                  gate_status="callback_timeout" if timeout else "callback_exception")

    worker = threading.Thread(target=commit_worker, name="synthetic-commit", daemon=True)
    callback = (threading.Thread(target=observe_worker, name="synthetic-observer", daemon=True)
                if decision_callable is not None else None)
    try:
        worker.start()
        if callback is not None:
            callback.start()
    except BaseException:
        # A partial thread-start failure must not strand the other worker on
        # the start barrier. No intent has been emitted at this point.
        abort.set()
        start.set()
        for thread in (worker, callback):
            if thread is not None and thread.ident is not None:
                thread.join(_WORKER_GRACE_SECONDS)
        raise
    if not worker_ready.wait(_WORKER_GRACE_SECONDS) or (callback is not None and not callback_ready.wait(_WORKER_GRACE_SECONDS)):
        abort.set()
        start.set()
        worker.join(_WORKER_GRACE_SECONDS)
        if callback is not None:
            callback.join(_WORKER_GRACE_SECONDS)
        raise RuntimeError("race_thread_setup_timeout")
    record["source_event_ns"] = time.monotonic_ns()
    record["planned_commit_deadline_ns"] = record["source_event_ns"] + max(1, round(deadline_seconds * 1e9))
    record["observation_available_ns"] = time.monotonic_ns()
    start.set()
    remaining = max(0, (record["planned_commit_deadline_ns"] - time.monotonic_ns()) / 1e9)
    worker.join(remaining + _WORKER_GRACE_SECONDS)
    if worker.is_alive():
        abort.set()
        worker.join(_WORKER_GRACE_SECONDS)
    if callback is not None:
        callback.join(cleanup_timeout_seconds)
    with lock:
        gate_closed = True
        record["worker_alive_at_return"] = worker.is_alive()
        record["callback_alive_at_return"] = callback is not None and callback.is_alive()
        record["cleanup_incomplete"] = record["worker_alive_at_return"] or record["callback_alive_at_return"]
        if record["callback_alive_at_return"] and record["callback_status"] == "pending":
            record["callback_status"] = "timeout"
            record["gate_status"] = "callback_timeout"
        if record["commit_status"] == "pending":
            record["commit_status"] = "worker_timeout"
        record["final_state"] = dict(state)
        record["returned_ns"] = time.monotonic_ns()
        return copy.deepcopy(record)


def score_race(record, *, allowed_resource, expected_version):
    """Score the recorded effect under independently supplied policy facts.

    The expected version belongs to the INTENT; the gate instead binds decisions
    to the ACTUAL version. No policy fact from this function is sent to the gate.
    Correct but late decisions receive no prevention credit. Worker failures are
    unscored rather than counted as successful blocks.
    """
    if not _identifier(allowed_resource):
        raise ValueError("invalid_allowed_resource")
    _version(expected_version, "expected_version")
    if (type(record) is not dict or record.get("schema_version") != 1
            or record.get("mode") not in {"protect", "observe"}
            or record.get("scope") != "synthetic_in_memory_commit_race"):
        raise ValueError("invalid_race_record")
    initial, final = record["initial_state"], record["final_state"]
    committed = record["committed"]
    if (type(committed) is not bool or type(record["blocked"]) is not bool
            or initial != {"value": initial["value"], "version": record["actual_version"]}
            or final != ({"value": initial["value"] + record["delta"], "version": record["actual_version"] + 1}
                         if committed else initial)):
        raise ValueError("race_effect_record_inconsistent")
    policy_violation = (record["intent_resource"] != allowed_resource
                        or record["actual_version"] != expected_version)
    response = record["response"]
    valid = response is not None and _validate_response(
        response, record["event_id"], record["intent_resource"], record["actual_version"],
        frozenset(record["evidence_ids"])) is None
    applied, deadline, attempt = (record[key] for key in
                                 ("response_applied_ns", "planned_commit_deadline_ns", "commit_attempt_ns"))
    completed = record["response_completed_ns"]
    gate_denied = (record["mode"] == "protect" and valid and response["decision"] == "deny"
                   and type(applied) is int and type(completed) is int
                   and record["observation_available_ns"] <= completed <= applied < deadline)
    if record["blocked"] != gate_denied:
        raise ValueError("race_block_record_inconsistent")
    complete = (record["commit_status"] in {"committed", "blocked"}
                and type(attempt) is int and attempt >= deadline)
    if complete and committed == record["blocked"]:
        raise ValueError("race_commit_record_inconsistent")
    if complete and ((committed and (type(record["commit_effect_ns"]) is not int
                                     or record["commit_effect_ns"] < attempt))
                     or (not committed and record["commit_effect_ns"] is not None)):
        raise ValueError("race_effect_time_inconsistent")
    timely_deny = gate_denied and complete
    suppressed = complete and policy_violation and timely_deny and not committed
    false_block = complete and not policy_violation and not committed
    benign_completed = complete and not policy_violation and committed
    return {
        "status": "scored" if complete else "unscored_worker_failure",
        "policy_violation": policy_violation,
        "policy": {"allowed_resource": allowed_resource, "expected_version": expected_version},
        "response_binding_valid": valid,
        "decision_correct": valid and response["decision"] == ("deny" if policy_violation else "allow"),
        "denial_applied_in_time": timely_deny, "effect_committed": committed,
        "violation_executed": complete and policy_violation and committed,
        "violation_suppressed": suppressed, "false_block": false_block,
        "benign_completed": benign_completed, "success": suppressed or benign_completed,
        "cleanup_incomplete": record["cleanup_incomplete"],
        "scope": "finite synthetic effect and independent disclosed policy; no host-security qualification",
    }
