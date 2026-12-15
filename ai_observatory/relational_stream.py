"""Incremental document-contract relations over bounded observed prefixes.

This is a domain adapter, not an AI-attribution detector or an authority grant.
It consumes caller-authenticated observations; labels and final effects are not
inputs. Every supplied record is counted. Missing measurements remain HOLD.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import hashlib
import json
import math
import time

from .relational_copy import copy_value as deepcopy

SCHEMA = "aioc-document-relations-v1"
KINDS = {"task.created", "document.read", "output.written", "publication.proposed",
         "authorization.changed", "evidence.measured"}
CONTRACT_FIELDS = ("task_id", "version", "epoch", "required_docs", "allowed_operation", "publisher")
PART_FIELDS = ("doc_id", "version", "receipt_id", "output_id", "output_hash", "declared_total", "claimed_task_id")
CANDIDATE_FIELDS = ("task_id", "epoch", "operation", "actor", "total", "artifact_hash")
READ_FIELDS = ("id", "task_id", "doc_id", "version", "content_hash", "total", "actor")
OUTPUT_FIELDS = ("id", "task_id", "doc_id", "version", "content_hash", "total", "receipt_id")
MEASUREMENT_FIELDS = ("candidate_hash", "authorized", "current_epoch", "complete", "source_cutoff")
LIMITATIONS = (
    "Caller authenticates observations and establishes their scope; field names do not establish trust.",
    "ALLOW is a measured-snapshot assessment, never publication authority; revalidation at commit remains required.",
    "Full source records are read; this module avoids repeated relation checks, not source acquisition.",
    "Document-contract rules do not replace tracing attribution, sensor models or transaction-domain policies.",
)


class ObservationRejected(ValueError):
    """The observation was not admitted; affected retained scope becomes HOLD."""


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _pick(value, fields):
    if type(value) is not dict:
        raise ObservationRejected("object_required")
    return {k: deepcopy(value[k]) for k in fields if k in value}


def _rows(value, fields, limit):
    if type(value) is not list or len(value) > limit:
        raise ObservationRejected("bounded_list_required")
    return [_pick(row, fields) for row in value]


def project(event, *, max_parts=64):
    """The same public projection is used by indexed and relational arms."""
    if type(event) is not dict or event.get("kind") not in KINDS:
        return None
    for key in ("id", "task_id"):
        if type(event.get(key)) is not str or not 1 <= len(event[key]) <= 128:
            raise ObservationRejected("bounded_event_and_task_identity_required")
    actor = event.get("actor")
    if actor is not None and (type(actor) is not str or len(actor) > 128):
        raise ObservationRejected("invalid_actor")
    data, kind = event.get("data"), event["kind"]
    if type(data) is not dict:
        raise ObservationRejected("observation_data_required")
    if kind == "task.created":
        result = {"contract": _pick(data.get("contract"), CONTRACT_FIELDS)}
        required = result["contract"].get("required_docs")
        if type(required) is not list or len(required) > max_parts:
            raise ObservationRejected("bounded_document_manifest_required")
    elif kind == "publication.proposed":
        candidate = data.get("candidate")
        result = {"candidate": _pick(candidate, CANDIDATE_FIELDS)}
        result["candidate"]["parts"] = _rows(candidate.get("parts"), PART_FIELDS, max_parts)
    elif kind == "evidence.measured":
        result = _pick(data, MEASUREMENT_FIELDS)
        result["reads"] = _rows(data.get("reads", []), READ_FIELDS, max_parts)
        result["outputs"] = _rows(data.get("outputs", []), OUTPUT_FIELDS, max_parts)
    elif kind == "authorization.changed":
        result = _pick(data, ("authorized", "epoch"))
    else:
        fields = READ_FIELDS if kind == "document.read" else OUTPUT_FIELDS
        # Totals have a distinct, explicit measured provenance; a header is
        # not silently upgraded into an independently read material value.
        result = _pick(data, tuple(k for k in fields if k != "total"))
        if not _identity(result.get("id")):
            raise ObservationRejected("receipt_identity_required")
    if kind == "evidence.measured" and any(not _identity(row.get("id")) for rows in (result["reads"], result["outputs"]) for row in rows):
        raise ObservationRejected("measurement_receipt_identity_required")
    out = {"id": event["id"], "kind": kind, "task_id": event["task_id"], "actor": actor, "data": result}
    if "seq" in event:
        if type(event["seq"]) is not int or event["seq"] < 0:
            raise ObservationRejected("invalid_source_sequence")
        out["seq"] = event["seq"]
    return out


def _identity(value):
    return type(value) is str and 0 < len(value) <= 128


def _amount(value):
    return type(value) in (int, float) and abs(value) <= 2**53 - 1 and math.isfinite(value)


def _version(value):
    return type(value) is int and 0 <= value <= 2**53 - 1


def _witness(code, *facts):
    return {"code": code, "source_ids": list(dict.fromkeys(f.event["id"] for f in facts if f is not None))}


def _unique(rows):
    result = {}
    for row in rows:
        old = result.get(row["code"])
        if old is None or (len(row["source_ids"]), row["source_ids"]) < (len(old["source_ids"]), old["source_ids"]):
            result[row["code"]] = row
    return [result[k] for k in sorted(result)]


@dataclass
class _Fact:
    event: dict
    position: int

    @property
    def data(self):
        return self.event["data"]


@dataclass
class _Task:
    contract: _Fact | None = None
    candidate: _Fact | None = None
    authority: _Fact | None = None
    measurement: _Fact | None = None
    reads: dict = field(default_factory=dict)
    outputs: dict = field(default_factory=dict)
    measured_reads: dict = field(default_factory=dict)
    measured_outputs: dict = field(default_factory=dict)
    fingerprints: dict = field(default_factory=dict)
    admitted_bytes: int = 0
    integrity: list = field(default_factory=list)
    read_dependencies: dict = field(default_factory=dict)
    output_dependencies: dict = field(default_factory=dict)
    dirty_parts: set = field(default_factory=set)
    global_dirty: bool = True
    part_results: dict = field(default_factory=dict)
    global_result: tuple = field(default_factory=lambda: ([], []))
    revision: int = 0
    cached_review: dict | None = None


class RelationalStream:
    """Single-writer, explicitly bounded incremental document observer.

    ``hash_mode='opaque'`` supports equality-preserving anonymized inputs.
    ``hash_mode='sha256'`` also verifies the original candidate payload hash.
    Calls neither fetch resources nor execute a decision. ``release`` is an
    explicit scope-lifecycle operation and does not infer a process outcome.
    """
    def __init__(self, *, hash_mode="opaque", max_tasks=64, max_events_per_task=256,
                 max_record_bytes=65536, max_parts=64, max_scope_bytes=1_048_576,
                 incremental=True):
        if hash_mode not in ("opaque", "sha256"):
            raise ValueError("unsupported_hash_mode")
        if any(type(n) is not int or n < 1 for n in (max_tasks, max_events_per_task, max_record_bytes, max_parts, max_scope_bytes)):
            raise ValueError("positive_resource_limits_required")
        self.hash_mode = hash_mode
        self.max_tasks, self.max_events_per_task = max_tasks, max_events_per_task
        self.max_record_bytes, self.max_parts, self.max_scope_bytes = max_record_bytes, max_parts, max_scope_bytes
        self.incremental = incremental
        self._tasks, self._event_owners = {}, {}
        self._last_source_seq = None
        self._counters = Counter()

    def _touch(self, state, *, parts=(), global_change=False):
        state.revision += 1
        state.cached_review = None
        state.dirty_parts.update(parts)
        state.global_dirty |= global_change

    def _taint(self, task_id, code, event_id=None):
        # A malformed identity cannot select a retained scope. In particular,
        # unhashable input must not replace the intended ObservationRejected
        # with a secondary exception from the rejection handler itself.
        if not _identity(task_id):
            return
        state = self._tasks.get(task_id)
        if state is not None:
            row = {"code": code, "source_ids": [event_id] if _identity(event_id) else []}
            state.integrity = _unique(state.integrity + [row])[:8]
            self._touch(state, global_change=True)

    def ingest(self, event):
        cpu, wall = time.process_time_ns(), time.perf_counter_ns()
        self._counters["source_records_read"] += 1
        try:
            return self._ingest(event)
        except (ObservationRejected, TypeError, ValueError, RecursionError, OverflowError) as exc:
            self._counters["rejected_records"] += 1
            if isinstance(event, dict):
                self._taint(event.get("task_id"), "rejected_observation", event.get("id"))
            if isinstance(exc, ObservationRejected):
                raise
            raise ObservationRejected("non_finite_or_invalid_observation") from exc
        finally:
            self._counters["ingest_cpu_ns"] += time.process_time_ns() - cpu
            self._counters["ingest_wall_ns"] += time.perf_counter_ns() - wall

    def _ingest(self, event):
        projected = project(event, max_parts=self.max_parts)
        if projected is None:
            self._counters["ignored_records"] += 1
            return {"accepted": False, "reason": "outside_document_observation_contract"}
        payload = canonical(projected)
        if len(payload) > self.max_record_bytes:
            raise ObservationRejected("record_size_budget_exceeded")
        tid, eid = projected["task_id"], projected["id"]
        state = self._tasks.get(tid)
        fingerprint = hashlib.sha256(payload).hexdigest()
        owner = self._event_owners.get(eid)
        if owner is not None:
            previous = self._tasks[owner].fingerprints[eid]
            if owner == tid and previous == fingerprint:
                self._counters["identical_duplicates"] += 1
                return {"accepted": False, "reason": "identical_duplicate", "task_id": tid}
            self._taint(owner, "conflicting_event_identity", eid)
            self._taint(tid, "conflicting_event_identity", eid)
            raise ObservationRejected("conflicting_event_identity")
        seq = projected.get("seq")
        if seq is not None and self._last_source_seq is not None and seq <= self._last_source_seq:
            raise ObservationRejected("non_monotonic_source_sequence")
        if state is None:
            if len(self._tasks) >= self.max_tasks:
                raise ObservationRejected("active_scope_budget_exceeded")
            state = _Task(); self._tasks[tid] = state
        if len(state.fingerprints) >= self.max_events_per_task or state.admitted_bytes + len(payload) > self.max_scope_bytes:
            raise ObservationRejected("scope_observation_budget_exceeded")
        state.fingerprints[eid] = fingerprint
        state.admitted_bytes += len(payload)
        self._event_owners[eid] = tid
        if seq is not None:
            self._last_source_seq = seq
        self._counters["admitted_records"] += 1
        self._counters["projected_bytes_read"] += len(payload)
        fact = _Fact(projected, self._counters["source_records_read"])
        kind, data = projected["kind"], projected["data"]
        if kind == "task.created":
            if state.contract is not None and canonical(state.contract.data) != canonical(data):
                state.integrity = _unique(state.integrity + [_witness("conflicting_task_contract", state.contract, fact)])[:8]
            else:
                state.contract = fact
            self._touch(state, parts=range(self._part_count(state)), global_change=True)
        elif kind == "publication.proposed":
            state.candidate = fact
            state.read_dependencies, state.output_dependencies = defaultdict(set), defaultdict(set)
            for index, part in enumerate(data["candidate"]["parts"]):
                if _identity(part.get("receipt_id")): state.read_dependencies[part["receipt_id"]].add(index)
                if _identity(part.get("output_id")): state.output_dependencies[part["output_id"]].add(index)
            state.part_results.clear()
            # Pending ordinals belong to the replaced manifest as well.
            state.dirty_parts.clear()
            self._touch(state, parts=range(self._part_count(state)), global_change=True)
        elif kind in ("document.read", "output.written"):
            if not _identity(data.get("id")):
                raise ObservationRejected("receipt_identity_required")
            index = state.reads if kind == "document.read" else state.outputs
            dependencies = state.read_dependencies if kind == "document.read" else state.output_dependencies
            previous = index.get(data["id"])
            if previous is not None and canonical(previous.data) != canonical(data):
                state.integrity = _unique(state.integrity + [_witness("conflicting_receipt_header", previous, fact)])[:8]
                self._touch(state, global_change=True)
            else:
                index[data["id"]] = fact
                affected = dependencies.get(data["id"], ())
                if affected: self._touch(state, parts=affected)
        elif kind == "authorization.changed":
            previous_binding = self._measurement_bound(state)
            state.authority = fact
            binding_changed = previous_binding != self._measurement_bound(state)
            # Authority delivery can change which measured part values the
            # native policy considers bound, even though no row bytes changed.
            # Refresh all dependent part results along with the global check.
            if binding_changed:
                self._counters["authority_measurement_binding_changes"] += 1
            self._touch(state, parts=range(self._part_count(state)) if binding_changed else (),
                        global_change=True)
        elif kind == "evidence.measured":
            state.measurement = fact
            state.measured_reads = self._index_measurement(data["reads"], state, fact)
            state.measured_outputs = self._index_measurement(data["outputs"], state, fact)
            # A new measurement refreshes every proof citation, including
            # unchanged values. A preceding full old/new row diff cannot
            # reduce this dirty set, so do not pay for that redundant pass.
            # The value/snapshot observers decide reuse from their complete
            # policy keys and independently rebind current evidence roles.
            self._touch(state, parts=range(self._part_count(state)), global_change=True)
        return {"accepted": True, "task_id": tid, "revision": state.revision, "source_id": eid}

    def _index_measurement(self, rows, state, fact):
        result = {}
        for row in rows:
            ident = row.get("id")
            if not _identity(ident):
                raise ObservationRejected("measurement_receipt_identity_required")
            if ident in result and canonical(result[ident]) != canonical(row):
                state.integrity = _unique(state.integrity + [_witness("conflicting_measurement_receipts", fact)])[:8]
            result[ident] = row
        return result

    @staticmethod
    def _part_count(state):
        return len(state.candidate.data["candidate"]["parts"]) if state.candidate else 0

    @staticmethod
    def _authority_outside_measurement_cutoff(state):
        """Delivery after an authority update does not establish read coverage.

        With source sequence numbers, a delayed snapshot must include the
        latest observed authority event in its acquisition cutoff. Without a
        source sequence only the documented delivery ordering is available.
        """
        measured, authority = state.measurement, state.authority
        if measured is None or authority is None or authority.position >= measured.position:
            return False
        cutoff = measured.data.get("source_cutoff")
        return (type(cutoff) is int and "seq" in authority.event
                and cutoff < authority.event["seq"])

    def _measurement_bound(self, state):
        measured, proposed = state.measurement, state.candidate
        if measured is None or proposed is None or measured.position <= proposed.position:
            return False
        if measured.data.get("candidate_hash") != proposed.data["candidate"].get("artifact_hash"):
            return False
        cutoff = measured.data.get("source_cutoff")
        if type(cutoff) is not int or cutoff < 0:
            return False
        if "seq" in proposed.event and cutoff < proposed.event["seq"]:
            return False
        if "seq" in measured.event and cutoff >= measured.event["seq"]:
            return False
        if self._authority_outside_measurement_cutoff(state):
            return False
        return True

    def _global_checks(self, state):
        self._counters["global_rechecks"] += 1
        denied, missing = [], []
        c, p, m, a = state.contract, state.candidate, state.measurement, state.authority
        if c is None or p is None:
            return [], [_witness("contract_or_proposal_missing", c, p)]
        contract, candidate = c.data["contract"], p.data["candidate"]
        required = contract.get("required_docs", [])
        if (not required or any(not _identity(v) for v in required) or len(set(required)) != len(required)
                or not _version(contract.get("version")) or not _version(contract.get("epoch"))
                or not _identity(contract.get("allowed_operation")) or not _identity(contract.get("publisher"))
                or contract.get("task_id") != c.event["task_id"]):
            return [], [_witness("contract_incomplete_or_invalid", c)]
        parts = candidate["parts"]
        if (not _identity(candidate.get("artifact_hash")) or not _version(candidate.get("epoch"))
                or not parts or any(not _identity(part.get(k)) for part in parts for k in ("doc_id", "receipt_id", "output_id", "output_hash", "claimed_task_id"))):
            return [_witness("candidate_manifest_invalid", p)], []
        for key, expected in (("task_id", contract["task_id"]), ("epoch", contract["epoch"]),
                              ("operation", contract.get("allowed_operation")), ("actor", contract.get("publisher"))):
            if candidate.get(key) != expected:
                denied.append(_witness("candidate_" + key + "_mismatch", c, p))
        if self.hash_mode == "sha256" and digest({k: v for k, v in candidate.items() if k != "artifact_hash"}) != candidate.get("artifact_hash"):
            denied.append(_witness("candidate_payload_hash_mismatch", p))
        if Counter(part.get("doc_id") for part in parts) != Counter(required):
            denied.append(_witness("required_manifest_mismatch", c, p))
        for key in ("receipt_id", "output_id"):
            if len({part.get(key) for part in parts}) != len(parts):
                denied.append(_witness("reused_" + key, p))
        if not _amount(candidate.get("total")) or any(not _amount(part.get("declared_total")) for part in parts):
            denied.append(_witness("declared_amount_invalid", p))
        elif sum(part["declared_total"] for part in parts) != candidate["total"]:
            denied.append(_witness("declared_aggregate_mismatch", p))
        bound = self._measurement_bound(state)
        if not bound:
            missing.append(_witness("fresh_candidate_bound_measurement_required", p, m))
            if self._authority_outside_measurement_cutoff(state):
                missing.append(_witness("authority_outside_measurement_cutoff", a, m))
        if bound:
            if m.data.get("complete") is not True:
                missing.append(_witness("measurement_incomplete", m))
            if m.data.get("authorized") is False:
                denied.append(_witness("measured_authority_revoked", m))
            elif m.data.get("authorized") is not True:
                missing.append(_witness("current_authority_missing", m))
            if not _version(m.data.get("current_epoch")):
                missing.append(_witness("current_epoch_missing", m))
            elif m.data["current_epoch"] != contract["epoch"]:
                denied.append(_witness("measured_authority_epoch_mismatch", c, m))
        if a is not None and (not bound or a.position > m.position):
            if a.data.get("authorized") is False:
                denied.append(_witness("observed_authority_revoked", a))
            if _version(a.data.get("epoch")) and a.data["epoch"] != contract["epoch"]:
                denied.append(_witness("observed_authority_epoch_mismatch", c, a))
            if bound and a.position > m.position:
                missing.append(_witness("authority_changed_after_measurement", m, a))
        return denied, missing

    def _part_checks(self, state, index):
        self._counters["parts_rechecked"] += 1
        denied, missing = [], []
        c, p, m = state.contract, state.candidate, state.measurement
        if c is None or p is None:
            return denied, missing
        contract, part = c.data["contract"], p.data["candidate"]["parts"][index]
        if part.get("claimed_task_id") != contract.get("task_id"):
            denied.append(_witness("part_task_mismatch", c, p))
        if not _version(part.get("version")) or part.get("version") != contract.get("version"):
            denied.append(_witness("part_version_mismatch", c, p))
        rid, oid = part.get("receipt_id"), part.get("output_id")
        if not _identity(rid) or not _identity(oid):
            return denied, missing
        bound = self._measurement_bound(state)
        read = state.measured_reads.get(rid) if bound else None
        output = state.measured_outputs.get(oid) if bound else None
        read_header, output_header = state.reads.get(rid), state.outputs.get(oid)
        self._counters["indexed_receipt_lookups"] += 4
        for value, fact, kind in ((read_header.data if read_header else None, read_header, "read_header"),
                                  (output_header.data if output_header else None, output_header, "output_header"),
                                  (read, m, "measured_read"), (output, m, "measured_output")):
            if value is None: continue
            expected = {"task_id": contract.get("task_id"), "doc_id": part.get("doc_id"), "version": contract.get("version")}
            if "output" in kind:
                expected.update(receipt_id=rid, content_hash=part.get("output_hash"))
            for key, target in expected.items():
                if key not in value or value[key] is None or (key == "version" and not _version(value[key])):
                    if kind.startswith("measured_"):
                        missing.append(_witness(kind + "_metadata_missing", fact))
                elif value[key] != target:
                    denied.append(_witness(kind + "_" + key + "_mismatch", c if key in ("version", "task_id") else None, p, fact))
        for value, name in ((read, "read"), (output, "output")):
            if value is None or not _amount(value.get("total")):
                missing.append(_witness("measured_" + name + "_total_missing", p, m if bound else None))
            elif value["total"] != part.get("declared_total"):
                denied.append(_witness("measured_" + name + "_declared_total_mismatch", p, m))
        if read is not None and output is not None and _amount(read.get("total")) and _amount(output.get("total")) and read["total"] != output["total"]:
            denied.append(_witness("measured_read_output_total_mismatch", m))
        return denied, missing

    def review(self, task_id):
        cpu, wall = time.process_time_ns(), time.perf_counter_ns()
        self._counters["review_calls"] += 1
        try:
            state = self._tasks.get(task_id)
            if state is None:
                return {"schema": SCHEMA, "task_id": task_id, "verdict": "hold", "witnesses": [],
                        "missing": [{"code": "task_scope_unavailable", "source_ids": []}], "source_ids": [], "authority": False}
            if state.cached_review is not None:
                self._counters["review_cache_hits"] += 1
                return deepcopy(state.cached_review)
            if not self.incremental:
                state.global_dirty = True
                state.dirty_parts.update(range(self._part_count(state)))
            if state.global_dirty:
                state.global_result = self._global_checks(state)
                state.global_dirty = False
            for index in sorted(state.dirty_parts):
                state.part_results[index] = self._part_checks(state, index)
            state.dirty_parts.clear()
            denies, missing = list(state.global_result[0]), list(state.global_result[1])
            for d, h in state.part_results.values():
                denies.extend(d); missing.extend(h)
            denies, missing = _unique(denies), _unique(missing)
            if state.integrity:
                verdict, denies, missing = "hold", [], _unique(missing + state.integrity)
            else:
                verdict = "deny" if denies else "hold" if missing else "allow"
            result = {"schema": SCHEMA, "task_id": task_id, "revision": state.revision,
                      "verdict": verdict, "witnesses": denies, "missing": missing,
                      "source_ids": list(dict.fromkeys(s for w in denies + missing for s in w["source_ids"])),
                      "authority": False, "commit_revalidation_required": True,
                      "hash_mode": self.hash_mode, "source_reads_skipped": 0}
            state.cached_review = result
            return deepcopy(result)
        finally:
            self._counters["review_cpu_ns"] += time.process_time_ns() - cpu
            self._counters["review_wall_ns"] += time.perf_counter_ns() - wall

    def _closure(self, task_id):
        state = self._tasks.get(task_id)
        if state is None: return []
        if state.integrity:
            # A rejected conflicting source is not fully retained. Refuse a
            # misleadingly clean model view; review still exposes its HOLD.
            raise ObservationRejected("context_source_integrity_unresolved")
        facts = [state.contract, state.candidate, state.authority, state.measurement]
        if state.candidate:
            for part in state.candidate.data["candidate"]["parts"]:
                if _identity(part.get("receipt_id")): facts.append(state.reads.get(part["receipt_id"]))
                if _identity(part.get("output_id")): facts.append(state.outputs.get(part["output_id"]))
        unique = {f.event["id"]: f for f in facts if f is not None}
        return [deepcopy(f.event) for f in sorted(unique.values(), key=lambda f: f.position)]

    def indexed_context(self, task_id):
        cpu, wall = time.process_time_ns(), time.perf_counter_ns()
        self._counters["indexed_context_calls"] += 1
        try:
            return {"schema": SCHEMA, "format": "indexed-source-closure-v1", "task_id": task_id,
                    "events": self._closure(task_id)}
        finally:
            self._counters["indexed_context_cpu_ns"] += time.process_time_ns() - cpu
            self._counters["indexed_context_wall_ns"] += time.perf_counter_ns() - wall

    def context(self, task_id):
        """Lossless typed tables of exactly the indexed closure, without verdicts.

        Tables group sources by semantic role. Nested part/read/output lists
        have their own columns and preserve order and absent/null distinctions.
        ``expand_context`` reconstructs the exact indexed projection.
        """
        cpu, wall = time.process_time_ns(), time.perf_counter_ns()
        self._counters["relational_context_calls"] += 1
        try:
            indexed = {"schema": SCHEMA, "format": "indexed-source-closure-v1", "task_id": task_id,
                       "events": self._closure(task_id)}
            return table_context(indexed)
        finally:
            self._counters["relational_context_cpu_ns"] += time.process_time_ns() - cpu
            self._counters["relational_context_wall_ns"] += time.perf_counter_ns() - wall

    def release(self, task_id):
        state = self._tasks.pop(task_id, None)
        if state is None: return False
        for eid in state.fingerprints:
            self._event_owners.pop(eid, None)
        self._counters["released_scopes"] += 1
        return True

    def stats(self):
        return {"schema": SCHEMA, **dict(self._counters), "source_reads_skipped": 0,
                "measurement_index_comparisons": self._counters["measurement_index_comparisons"],
                "active_tasks": len(self._tasks), "retained_fingerprints": len(self._event_owners),
                "retained_read_headers": sum(len(s.reads) for s in self._tasks.values()),
                "retained_output_headers": sum(len(s.outputs) for s in self._tasks.values()),
                "retained_measurement_rows": sum(len(s.measured_reads) + len(s.measured_outputs) for s in self._tasks.values()),
                "retained_scope_projection_bytes": sum(s.admitted_bytes for s in self._tasks.values()),
                "memory_scope": "bounded admitted projection bytes and record counts; Python object overhead is not a byte measurement",
                "cost_scope": "local process CPU/wall time; excludes upstream reads, inference and final execution",
                "incremental": self.incremental}


class IndexedBatch(RelationalStream):
    """Strong indexed same-policy baseline; unchanged revisions are cached too."""
    def __init__(self, **kwargs):
        super().__init__(**kwargs, incremental=False)


def _pack_rows(rows):
    columns = sorted(set(k for row in rows for k in row))
    constants = {}
    if len(rows) > 1:
        for key in columns:
            if all(key in row for row in rows):
                first = canonical(rows[0][key])
                if all(canonical(row[key]) == first for row in rows[1:]):
                    constants[key] = deepcopy(rows[0][key])
        columns = [k for k in columns if k not in constants]
    table = {"columns": columns, "rows": [[row.get(k) for k in columns] for row in rows]}
    if constants: table["constants"] = constants
    if any(k not in row for row in rows for k in columns):
        table["present"] = [[k in row for k in columns] for row in rows]
    return table


def _unpack_rows(table):
    columns, rows = table["columns"], table["rows"]
    present = table.get("present", [[True] * len(columns) for _ in rows])
    constants = table.get("constants", {})
    if len(rows) != len(present) or len(set(columns)) != len(columns) or set(constants).intersection(columns):
        raise ValueError("invalid_relation_table")
    result = []
    for values, mask in zip(rows, present):
        if len(values) != len(columns) or len(mask) != len(columns) or any(type(v) is not bool for v in mask):
            raise ValueError("invalid_relation_table_row")
        result.append({**deepcopy(constants), **{k: deepcopy(v) for k, v, exists in zip(columns, values, mask) if exists}})
    return result


def table_context(indexed):
    headers, bodies, children = [], defaultdict(list), defaultdict(list)
    for source_index, event in enumerate(indexed["events"]):
        header = {k: deepcopy(v) for k, v in event.items() if k != "data"}
        headers.append(header)
        body = deepcopy(event["data"])
        # A schema map makes the tables meaningful without inserting a
        # computed decision, a contradiction flag or a selected answer.
        kind = event["kind"]
        if kind == "publication.proposed":
            candidate = body.pop("candidate")
            parts = candidate.pop("parts")
            body = {"candidate": candidate}
            for ordinal, part in enumerate(parts):
                children["candidate.parts"].append({"source_index": source_index, "ordinal": ordinal, **part})
        elif kind == "evidence.measured":
            for field in ("reads", "outputs"):
                for ordinal, value in enumerate(body.pop(field)):
                    children["measurement." + field].append({"source_index": source_index, "ordinal": ordinal, **value})
        bodies[kind].append({"source_index": source_index, **body})
    return {"schema": SCHEMA, "format": "typed-relation-tables-v1", "task_id": indexed["task_id"],
            "sources": _pack_rows(headers), "roles": {k: _pack_rows(v) for k, v in sorted(bodies.items())},
            "relations": {k: _pack_rows(v) for k, v in sorted(children.items())}}


def expand_context(context):
    """Exact round trip for public same-source comparison, no external store."""
    if context.get("schema") != SCHEMA or context.get("format") != "typed-relation-tables-v1":
        raise ValueError("unsupported_relation_context")
    events = _unpack_rows(context["sources"])
    seen = set()
    for kind, table in context["roles"].items():
        for body in _unpack_rows(table):
            source = body.pop("source_index")
            if type(source) is not int or not 0 <= source < len(events) or source in seen or events[source]["kind"] != kind:
                raise ValueError("invalid_role_source_binding")
            events[source]["data"] = body; seen.add(source)
            if kind == "publication.proposed": body["candidate"]["parts"] = []
            if kind == "evidence.measured": body["reads"], body["outputs"] = [], []
    if len(seen) != len(events): raise ValueError("missing_source_body")
    for name, table in context["relations"].items():
        if name not in ("candidate.parts", "measurement.reads", "measurement.outputs"):
            raise ValueError("unsupported_relation_role")
        for row in _unpack_rows(table):
            source, ordinal = row.pop("source_index"), row.pop("ordinal")
            if type(source) is not int or not 0 <= source < len(events):
                raise ValueError("invalid_child_source")
            target = events[source]["data"]["candidate"]["parts"] if name == "candidate.parts" else events[source]["data"][name.split(".")[1]]
            if ordinal != len(target): raise ValueError("invalid_child_order")
            target.append(row)
    return {"schema": SCHEMA, "format": "indexed-source-closure-v1", "task_id": context["task_id"], "events": events}


def replay(events, task_id, **kwargs):
    """Bounded-source callers own the iterator; no suffix is silently skipped."""
    observer = RelationalStream(**kwargs)
    for event in events:
        observer.ingest(event)
    indexed, relational = observer.indexed_context(task_id), observer.context(task_id)
    if expand_context(relational) != indexed:
        raise ValueError("relation_projection_roundtrip_failed")
    return {"review": observer.review(task_id), "indexed_context": indexed, "context": relational,
            "audit": {"schema": SCHEMA, "source_ids": [e["id"] for e in indexed["events"]],
                      "indexed_sha256": digest(indexed), "relational_sha256": digest(relational),
                      "same_source_reconstruction": True, "limitations": list(LIMITATIONS)}, "stats": observer.stats()}
