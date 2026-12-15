"""Bounded local observer for caller-authenticated full and reference frames.

The producer owns the current database certificate and the signed-off journal
identity. This receiver checks their bindings and freshness at observation
time. It does not authenticate a remote peer or grant publication authority.
Ordinary source projections, predicates, witnesses, and review belong to the
native observer. A reference never contains or decodes another row vector.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import re
from time import perf_counter_ns, process_time_ns

from . import relational_stream as native

ObservationRejected = native.ObservationRejected
# Single producer, canonical UTF-8 only. A JSONDecoder instance retains no
# per-document state after decode. The observer remains single-writer.
_DECODE = json.JSONDecoder().decode
_SCHEMA = "aioc-compact-observer-v3"
_FRAME_KEYS = frozenset(("id", "task_id", "actor", "kind", "seq", "binding", "data"))
_QUERIES = frozenset(("authorization", "read_receipts", "output_receipts"))
_HEADER = frozenset(("candidate_hash", "complete", "source_cutoff"))
_FULL_REQUIRED = _HEADER | {"reads", "outputs"}
_FULL_ALLOWED = _FULL_REQUIRED | {"authorized", "current_epoch"}
_READ = frozenset(native.READ_FIELDS)
_OUTPUT = frozenset(native.OUTPUT_FIELDS)
_FIELDS = frozenset(("base_id", "base_seq", "base_hash", "scope", "cert", "values",
                     "queries", "eligible", "checked", "deadline", "visible",
                     "receipt_hash", "mode"))
_SHA = re.compile(r"[0-9a-f]{64}").fullmatch
_SCOPE = ("Logical measurement rows count reads and outputs including repeated "
          "rows. References reuse the prior vectors and carry a new journal "
          "identity. Physical database reads are counted by the producer.")


def _project_wire(event, data, max_parts):
    # The producer has already projected the transport. Verify that every
    # value would survive the native document projection unchanged, then
    # detach internal storage from the event returned to the calling code.
    if not _FULL_REQUIRED <= data.keys() <= _FULL_ALLOWED:
        raise ObservationRejected("invalid_full_measurement_fields")
    detached = data.copy()
    for field in ("authorized", "current_epoch"):
        if type(data.get(field)) in (dict, list):
            raise ObservationRejected("invalid_measurement_scalar")
    for field, allowed in (("reads", _READ), ("outputs", _OUTPUT)):
        rows, copied = data[field], []
        if type(rows) is not list or len(rows) > max_parts:
            raise ObservationRejected("bounded_list_required")
        for row in rows:
            if (type(row) is not dict or not native._identity(row.get("id"))
                    or not row.keys() <= allowed
                    or any(type(value) in (dict, list) for value in row.values())):
                raise ObservationRejected("invalid_wire_row")
            copied.append(row.copy())
        detached[field] = copied
    projected = event.copy()
    del projected["binding"]
    projected["data"] = detached
    return projected


def _copy_cached(answer):
    # Native reviews have immutable scalar fields and three list fields.
    # Witness rows each own a list of IDs. Never expose a mutable cache cell.
    result = answer.copy()
    result["source_ids"] = answer["source_ids"].copy()
    for field in ("witnesses", "missing"):
        result[field] = [{"code": row["code"], "source_ids": row["source_ids"].copy()}
                         for row in answer[field]]
    return result


@dataclass(slots=True)
class _Base:
    key: tuple
    checked: float
    rows: int
    conflicting_rows: bool


def _validate(event, binding, data, state):
    if (type(binding) is not dict or binding.keys() != _FIELDS
            or binding["mode"] not in ("full", "ref")
            or type(binding["eligible"]) is not bool
            or not native._identity(binding["base_id"])
            or type(binding["base_seq"]) is not int or binding["base_seq"] < 1
            or event.get("actor") != "application"
            or not native._identity(data.get("candidate_hash"))
            or type(data.get("complete")) is not bool
            or type(event.get("seq")) is not int
            or type(data.get("source_cutoff")) is not int
            or not 0 <= data["source_cutoff"] < event["seq"]):
        raise ObservationRejected("invalid_measurement_envelope")
    queries = binding["queries"]
    if (type(queries) is not list or len(queries) > 3
            or any(type(q) is not str or q not in _QUERIES for q in queries)):
        raise ObservationRejected("invalid_measurement_queries")
    for field in ("scope", "cert", "values", "base_hash", "receipt_hash"):
        value = binding[field]
        if type(value) is not str or not _SHA(value):
            raise ObservationRejected("invalid_measurement_digest")
    for field in ("checked", "deadline", "visible"):
        value = binding[field]
        if type(value) not in (float, int) or not math.isfinite(value):
            raise ObservationRejected("invalid_measurement_time")
    if binding["eligible"]:
        if (set(queries) != _QUERIES or data["complete"] is not True
                or not binding["visible"] <= binding["checked"] < binding["deadline"]):
            raise ObservationRejected("invalid_reuse_eligibility")
        if (not state or not state.candidate
                or data["candidate_hash"] != state.candidate.data["candidate"].get("artifact_hash")
                or data["source_cutoff"] < state.candidate.event.get("seq", 0)
                or (state.authority and data["source_cutoff"] < state.authority.event.get("seq", 0))):
            raise ObservationRejected("invalid_reuse_candidate")
    return (binding["base_id"], binding["base_seq"], binding["base_hash"],
            binding["scope"], binding["cert"], binding["values"], tuple(queries),
            data["candidate_hash"], binding["deadline"], binding["visible"])


def _conflict(rows, index):
    return len(rows) != len(index) and any(
        native.canonical(row) != native.canonical(index[row["id"]]) for row in rows)


def _same_input(ident, old_index, new_index):
    # Compare canonical row bytes rather than Python numeric equality:
    # True, 1 and 1.0 do not necessarily have identical policy semantics.
    if not native._identity(ident):
        return True  # Native never looks up an invalid header ID.
    old, new = old_index.get(ident), new_index.get(ident)
    return old is new or (old == new and native.canonical(old) == native.canonical(new))


def _refresh_citations(results, before, after):
    # The internal policy rows are unique per task. Native review returns deep
    # copies to its caller, so updating these IDs never alters earlier answers.
    for group in results:
        for witness in group:
            ids = witness["source_ids"]
            for i, source in enumerate(ids):
                if source == before:
                    ids[i] = after


class CompactObserver(native.RelationalStream):
    """Single-writer stream with one live full base per task at most."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._bases = {}
        self._receipts = {}
        self._latest = {}
        self._incoming_bytes = None

    def ingest_wire(self, raw: bytes):
        """Decode one trusted local canonical JSON frame, once.

        Lexical canonicalization and unique keys are the trusted producer's
        contract, separately checked by the byte-level audit. This API never
        accepts a caller's decoded object alongside purported bytes. Digest
        identity includes the original bytes, so a different byte encoding
        of a measurement ID cannot silently become an identical duplicate.
        """
        start = process_time_ns()
        try:
            if type(raw) is not bytes:
                raise ObservationRejected("expected_wire_bytes")
            event = _DECODE(raw.decode("utf-8"))
            if type(event) is not dict:
                raise ObservationRejected("wire_object_required")
        except (ValueError, RecursionError, OverflowError) as error:
            self._counters["wire_decode_failures"] += 1
            if isinstance(error, ObservationRejected):
                raise
            raise ObservationRejected("invalid_wire_json") from error
        finally:
            self._counters["wire_decode_cpu_ns"] += process_time_ns() - start
        # The native single-writer boundary retains its admission, rejection,
        # tainting and timer semantics for both object and byte APIs.
        self._incoming_bytes = raw
        try:
            return event, self.ingest(event)
        finally:
            self._incoming_bytes = None

    def review(self, task_id):
        state = self._tasks.get(task_id)
        if state is None or state.cached_review is None:
            return super().review(task_id)
        cpu, wall = process_time_ns(), perf_counter_ns()
        self._counters["review_calls"] += 1
        self._counters["review_cache_hits"] += 1
        try:
            return _copy_cached(state.cached_review)
        finally:
            self._counters["review_cpu_ns"] += process_time_ns() - cpu
            self._counters["review_wall_ns"] += perf_counter_ns() - wall

    def _taint(self, task_id, code, event_id=None):
        if native._identity(task_id):
            self._bases.pop(task_id, None)
        super()._taint(task_id, code, event_id)

    def _ingest(self, event):
        if type(event) is not dict or event.get("kind") != "evidence.measured":
            result = super()._ingest(event)
            if result["accepted"]:
                self._bases.pop(result["task_id"], None)
            return result
        start = process_time_ns()
        tid, eid = event.get("task_id"), event.get("id")
        if not native._identity(tid) or not native._identity(eid):
            raise ObservationRejected("invalid_measurement_identity")
        state = self._tasks.get(tid)
        binding, data = event.get("binding"), event.get("data")
        if type(data) is not dict:
            raise ObservationRejected("measurement_data_required")
        raw = self._incoming_bytes
        if raw is not None and event.keys() != _FRAME_KEYS:
            raise ObservationRejected("unexpected_measurement_envelope_fields")
        key = _validate(event, binding, data, state)
        ref = binding["mode"] == "ref"
        seq, cutoff, checked = event["seq"], data["source_cutoff"], binding["checked"]
        if ref:
            if data.keys() != _HEADER or not binding["eligible"]:
                raise ObservationRejected("invalid_reference_data")
            projected = {"id": eid, "kind": "evidence.measured", "task_id": tid,
                         "actor": "application", "seq": seq, "data": dict(data)}
        else:
            if (binding["base_id"] != eid or binding["base_seq"] != seq
                    or binding["base_hash"] != binding["receipt_hash"]):
                raise ObservationRejected("full_receipt_identity_mismatch")
            projected = (native.project(event, max_parts=self.max_parts) if raw is None
                         else _project_wire(event, data, self.max_parts))
            if (projected["data"] != data or binding["values"] != native.digest({
                    k: v for k, v in data.items() if k not in ("candidate_hash", "source_cutoff")})):
                raise ObservationRejected("measurement_value_digest_mismatch")
        if raw is None:
            payload = native.canonical({**projected, "binding": binding})
        else:
            payload = raw
            self._counters["wire_measurement_fingerprints"] += 1
        if len(payload) > self.max_record_bytes:
            raise ObservationRejected("record_size_budget_exceeded")
        fingerprint = hashlib.sha256(payload).hexdigest()
        owner = self._event_owners.get(eid)
        if owner is not None:
            if owner == tid and state.fingerprints[eid] == fingerprint:
                self._counters["identical_duplicates"] += 1
                return {"accepted": False, "reason": "identical_duplicate", "task_id": tid}
            self._taint(owner, "conflicting_event_identity", eid)
            self._taint(tid, "conflicting_event_identity", eid)
            raise ObservationRejected("conflicting_event_identity")
        if self._last_source_seq is not None and seq <= self._last_source_seq:
            raise ObservationRejected("non_monotonic_source_sequence")
        if state is not None and state.measurement and cutoff < state.measurement.event["seq"]:
            raise ObservationRejected("measurement_cutoff_rollback")
        if binding["receipt_hash"] in self._receipts.get(tid, ()):
            raise ObservationRejected("repeated_receipt_hash")
        if state is None:
            if len(self._tasks) >= self.max_tasks:
                raise ObservationRejected("active_scope_budget_exceeded")
            state = native._Task()
        if (len(state.fingerprints) >= self.max_events_per_task
                or state.admitted_bytes + len(payload) > self.max_scope_bytes):
            raise ObservationRejected("scope_observation_budget_exceeded")
        base = self._bases.get(tid)
        if ref and (base is None or base.key != key or checked < base.checked):
            raise ObservationRejected("reference_base_or_freshness_mismatch")
        self._counters["binding_validation_cpu_ns"] += process_time_ns() - start
        self._tasks[tid] = state
        state.fingerprints[eid] = fingerprint
        state.admitted_bytes += len(payload)
        self._event_owners[eid] = tid
        self._last_source_seq = seq
        self._receipts.setdefault(tid, set()).add(binding["receipt_hash"])
        self._latest[tid] = {**binding, "queries": list(binding["queries"])}
        self._counters["admitted_records"] += 1
        self._counters["projected_bytes_read"] += len(payload)
        fact = native._Fact(projected, self._counters["source_records_read"])
        if ref:
            start = process_time_ns()
            self._refresh(state, fact, base)
            base.checked = checked
            self._counters["reference_resolution_cpu_ns"] += process_time_ns() - start
            self._counters["compact_measurements"] += 1
            self._counters["logical_measurement_rows"] += base.rows
        else:
            self._bases.pop(tid, None)
            previous = state.measurement
            old_reads, old_outputs = state.measured_reads, state.measured_outputs
            state.measurement = fact
            reads, outputs = fact.data["reads"], fact.data["outputs"]
            state.measured_reads = self._index_measurement(reads, state, fact)
            state.measured_outputs = self._index_measurement(outputs, state, fact)
            dirty = range(self._part_count(state))
            if base and binding["eligible"] and state.cached_review is not None:
                # The proposal and all header dependencies are unchanged. Only
                # receipt values and global metadata can have changed. Rebind
                # every preserved proof, including HOLD and DENY witnesses.
                dirty = self._changed_parts(state, previous, old_reads, old_outputs,
                                            base.key[5] == binding["values"])
            self._touch(state, parts=dirty, global_change=True)
            rows = len(reads) + len(outputs)
            if binding["eligible"]:
                conflict = (_conflict(reads, state.measured_reads)
                            or _conflict(outputs, state.measured_outputs))
                self._bases[tid] = _Base(key, checked, rows, conflict)
            self._counters["full_measurements"] += 1
            self._counters["logical_measurement_rows"] += rows
            self._counters["transmitted_measurement_rows"] += rows
        return {"accepted": True, "task_id": tid, "revision": state.revision, "source_id": eid}

    def _changed_parts(self, state, previous, old_reads, old_outputs, identical):
        changed = []
        before, after = previous.event["id"], state.measurement.event["id"]
        for index, part in enumerate(state.candidate.data["candidate"]["parts"]):
            if not identical:
                self._counters["measurement_index_comparisons"] += 1
                if (not _same_input(part.get("receipt_id"), old_reads, state.measured_reads)
                        or not _same_input(part.get("output_id"), old_outputs, state.measured_outputs)):
                    changed.append(index)
                    continue
            _refresh_citations(state.part_results[index], before, after)
        reused = len(state.part_results) - len(changed)
        self._counters["part_value_cache_hits"] += reused
        self._counters["parts_reused_after_full_update"] += reused
        return changed

    def _refresh(self, state, fact, base):
        # The full predecessor was bound to this proposal. Nondecreasing
        # cutoff and no intervening policy inputs preserve all predicates.
        # Only the small metadata dictionary is new. Arrays and row indices
        # remain owned by this scope and are never rebuilt on a reference.
        old = state.measurement
        before, after = old.event["id"], fact.event["id"]
        fact.event["data"] = {**old.data, **fact.data}
        state.measurement = fact
        if base.conflicting_rows:
            state.integrity = native._unique(state.integrity +
                [native._witness("conflicting_measurement_receipts", fact)])[:8]
        if not state.global_dirty:
            _refresh_citations(state.global_result, before, after)
            self._counters["global_value_cache_hits"] += 1
        for result in state.part_results.values():
            _refresh_citations(result, before, after)
        if not state.dirty_parts:
            self._counters["part_value_cache_hits"] += len(state.part_results)
        cached = state.cached_review
        self._touch(state)
        if cached is not None and not state.integrity and not base.conflicting_rows:
            # For this native policy every code that cites the measurement
            # has the same source role tuple across parts. Renaming that role
            # preserves the selected witness and ordering. Integrity conflicts
            # can compare old and new IDs and must go through native review.
            # The cached rows are the selected policy rows refreshed above.
            cached["revision"] = state.revision
            cached["source_ids"] = [after if source == before else source
                                    for source in cached["source_ids"]]
            state.cached_review = cached
            self._counters["reference_review_rebindings"] += 1

    def release(self, task_id):
        self._bases.pop(task_id, None)
        self._receipts.pop(task_id, None)
        self._latest.pop(task_id, None)
        return super().release(task_id)

    def _describe(self, task_id):
        binding = self._latest.get(task_id)
        return {"scope": _SCOPE, "projection": "logical_current_native",
                "last_measurement_binding": native.deepcopy(binding),
                "database_reads": None}

    def indexed_context(self, task_id):
        result = super().indexed_context(task_id)
        result["acquisition"] = self._describe(task_id)
        return result

    def context(self, task_id):
        result = super().context(task_id)
        result["acquisition"] = self._describe(task_id)
        return result

    def stats(self):
        result = super().stats()
        for key in ("full_measurements", "compact_measurements", "logical_measurement_rows",
                    "transmitted_measurement_rows", "binding_validation_cpu_ns",
                    "reference_resolution_cpu_ns", "wire_decode_cpu_ns", "wire_decode_failures",
                    "wire_measurement_fingerprints", "reference_review_rebindings"):
            result[key] = self._counters[key]
        result.update(implementation_schema=_SCHEMA, acquisition_scope=_SCOPE,
                      retained_bases=len(self._bases), retained_bindings=len(self._latest),
                      retained_receipt_hashes=sum(map(len, self._receipts.values())),
                      source_reads_skipped_scope="logical input frames only", database_reads=None)
        return result
