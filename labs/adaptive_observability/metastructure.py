"""Experimental exact JSON factoring and bounded, persistent motif memory.

Every representation contains its own dictionary. A warm checkpoint cannot
remove dictionary tokens from an independent model request. All input rows are
read; predictions authorize no skipped reads or policy decisions. Exactness is
for JSON values (including scalar types and object key order), not the spelling
of an original JSON document or the answers of a language model.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import time


MAX_EVENTS = 512
MAX_INPUT_BYTES = 1_048_576
MAX_STATE_BYTES = 1_048_576
MAX_DOCUMENT_BYTES = 4_194_304
MAX_NODES = 100_000
MAX_COUNT = 2 ** 53 - 1
_TAGS = {str: "s", int: "i", float: "f", bool: "b", type(None): "n"}
_TYPES = {tag: kind for kind, tag in _TAGS.items()}
_DEFAULTS = {"s": "", "i": 0, "f": 0.0, "b": False, "n": None}


def _bytes(value):
    # ASCII escaping preserves every Python JSON string, including escaped
    # surrogate code points, without silently normalizing Unicode or numbers.
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _inspect(value, *, limit=MAX_DOCUMENT_BYTES, depth_limit=128):
    pending, count = [(value, 0)], 0
    while pending:
        item, depth = pending.pop()
        count += 1
        if count > MAX_NODES or depth > depth_limit:
            raise ValueError("json_structure_budget_exceeded")
        kind = type(item)
        if kind is dict:
            if any(type(key) is not str for key in item):
                raise ValueError("json_object_keys_must_be_strings")
            pending.extend((child, depth + 1) for child in item.values())
        elif kind is list:
            pending.extend((child, depth + 1) for child in item)
        elif kind not in _TAGS or (kind is float and not math.isfinite(item)):
            raise ValueError("finite_json_values_required")
    encoded = _bytes(value)
    if len(encoded) > limit:
        raise ValueError("json_byte_budget_exceeded")
    return encoded, count


def _split(value, residual):
    kind = type(value)
    if kind is dict:
        return ["o", [[key, _split(child, residual)] for key, child in value.items()]]
    if kind is list:
        return ["a", [_split(child, residual) for child in value]]
    residual.append(value)
    return _TAGS[kind]


def _inflate(shape, values, position, budget, depth=0):
    budget[0] += 1
    if budget[0] > MAX_NODES or depth > 32:
        raise ValueError("decoded_structure_budget_exceeded")
    if type(shape) is str and shape in _TYPES:
        if values is None:
            return _DEFAULTS[shape], position + 1
        if position >= len(values) or type(values[position]) is not _TYPES[shape]:
            raise ValueError("residual_scalar_type_mismatch")
        return values[position], position + 1
    if (type(shape) is not list or len(shape) != 2 or shape[0] not in ("o", "a")
            or type(shape[1]) is not list):
        raise ValueError("invalid_typed_structure")
    if shape[0] == "o":
        result = {}
        for pair in shape[1]:
            if (type(pair) is not list or len(pair) != 2 or type(pair[0]) is not str
                    or pair[0] in result):
                raise ValueError("invalid_or_duplicate_structure_key")
            result[pair[0]], position = _inflate(pair[1], values, position, budget, depth + 1)
    else:
        result = []
        for child in shape[1]:
            value, position = _inflate(child, values, position, budget, depth + 1)
            result.append(value)
    return result, position


def decode(representation):
    """Decode without a checkpoint, store lookup, model or external dictionary."""
    _inspect(representation)
    if (type(representation) is not dict or type(representation.get("schema_version")) is not int
            or representation["schema_version"] != 1):
        raise ValueError("invalid_representation_version")
    if representation.get("format") == "raw-json-v1":
        if set(representation) != {"schema_version", "format", "events"}:
            raise ValueError("invalid_raw_representation")
        result = copy.deepcopy(representation["events"])
    elif representation.get("format") == "typed-json-frames-v1":
        if set(representation) != {"schema_version", "format", "dictionary", "rows"}:
            raise ValueError("invalid_factored_representation")
        dictionary, rows = representation["dictionary"], representation["rows"]
        if (type(dictionary) is not list or type(rows) is not list
                or max(len(dictionary), len(rows)) > MAX_EVENTS):
            raise ValueError("invalid_factored_rows")
        unique = set()
        for shape in dictionary:
            _inflate(shape, None, 0, [0])
            key = _bytes(shape)
            if key in unique:
                raise ValueError("duplicate_dictionary_structure")
            unique.add(key)
        result, budget = [], [0]
        for row in rows:
            if (type(row) is not list or len(row) != 2 or type(row[0]) is not int
                    or not 0 <= row[0] < len(dictionary) or type(row[1]) is not list):
                raise ValueError("invalid_dictionary_reference")
            event, consumed = _inflate(dictionary[row[0]], row[1], 0, budget)
            if consumed != len(row[1]):
                raise ValueError("unconsumed_residual_values")
            result.append(event)
    else:
        raise ValueError("unsupported_representation_format")
    if type(result) is not list or len(result) > MAX_EVENTS:
        raise ValueError("bounded_event_list_required")
    _inspect(result, limit=MAX_INPUT_BYTES, depth_limit=32)
    return result


def _motif(event):
    """A disclosed kind/parent-arity motif, never an AI-authorship label."""
    if type(event) is not dict:
        return None
    label = event.get("action", event.get("kind", event.get("event_type")))
    if type(label) is not str or not 1 <= len(label) <= 128:
        return None
    if "depends_on" in event:
        parents = event["depends_on"]
        if type(parents) is not list or len(parents) > MAX_EVENTS or any(type(x) is not str for x in parents):
            return None
        arity = len(parents)
    else:
        parent = event.get("parent_id", "")
        if type(parent) is not str:
            return None
        arity = int(bool(parent))
    return [label, arity]


def _valid_motif(value):
    return (type(value) is list and len(value) == 2 and type(value[0]) is str
            and 1 <= len(value[0]) <= 128 and type(value[1]) is int and 0 <= value[1] <= MAX_EVENTS)


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_checkpoint_key")
        result[key] = value
    return result


class PersistentMetaState:
    """Bounded JSON-state bytes, not a claim about Python RSS or model tokens.

    encode(update=False) uses a private working copy for past-only diagnostics.
    By default it learns within that batch without changing this checkpoint.
    adapt_within_batch=False freezes learned patterns/counts, while advancing
    only the past observation context used to query that fixed predictor.
    This prototype assumes a single writer; it does not coordinate concurrent
    updates or multiple processes replacing the same checkpoint.
    There is no cross-tenant authorization mechanism in this representation tool.
    """

    def __init__(self, *, max_patterns=64, max_state_bytes=262144, min_support=2):
        if type(max_patterns) is not int or not 0 <= max_patterns <= 1024:
            raise ValueError("invalid_pattern_budget")
        if type(max_state_bytes) is not int or not 512 <= max_state_bytes <= MAX_STATE_BYTES:
            raise ValueError("invalid_state_byte_budget")
        if type(min_support) is not int or not 1 <= min_support <= MAX_COUNT:
            raise ValueError("invalid_minimum_support")
        self.config = {"max_patterns": max_patterns, "max_state_bytes": max_state_bytes,
                       "min_support": min_support}
        self._patterns, self._transitions, self._previous, self._seen = [], [], None, 0

    def snapshot(self):
        return {"schema_version": 1, "format": "persistent-meta-state-v1", "config": dict(self.config),
                "seen_events": self._seen, "patterns": copy.deepcopy(self._patterns),
                "transitions": copy.deepcopy(self._transitions), "previous": copy.deepcopy(self._previous)}

    @classmethod
    def from_snapshot(cls, snapshot):
        _inspect(snapshot, limit=MAX_STATE_BYTES)
        required = {"schema_version", "format", "config", "seen_events", "patterns", "transitions", "previous"}
        if (type(snapshot) is not dict or set(snapshot) != required
                or type(snapshot["schema_version"]) is not int or snapshot["schema_version"] != 1
                or snapshot["format"] != "persistent-meta-state-v1"
                or type(snapshot["config"]) is not dict
                or set(snapshot["config"]) != {"max_patterns", "max_state_bytes", "min_support"}):
            raise ValueError("invalid_checkpoint_schema")
        state = cls(**snapshot["config"])
        if (type(snapshot["seen_events"]) is not int or not 0 <= snapshot["seen_events"] <= MAX_COUNT
                or type(snapshot["patterns"]) is not list or type(snapshot["transitions"]) is not list
                or len(snapshot["patterns"]) > min(state.config["max_patterns"], snapshot["seen_events"])
                or len(snapshot["transitions"]) > 2 * state.config["max_patterns"]
                or len(_bytes(snapshot)) > state.config["max_state_bytes"]
                or (snapshot["previous"] is not None and not _valid_motif(snapshot["previous"]))):
            raise ValueError("invalid_checkpoint_bounds")
        patterns, transitions = set(), set()
        for shape in snapshot["patterns"]:
            _inflate(shape, None, 0, [0])
            key = _bytes(shape)
            if key in patterns:
                raise ValueError("duplicate_checkpoint_pattern")
            patterns.add(key)
        for row in snapshot["transitions"]:
            if (type(row) is not list or len(row) != 3 or not _valid_motif(row[0]) or not _valid_motif(row[1])
                    or type(row[2]) is not int or not 1 <= row[2] <= snapshot["seen_events"]):
                raise ValueError("invalid_checkpoint_transition")
            key = _bytes(row[:2])
            if key in transitions:
                raise ValueError("duplicate_checkpoint_transition")
            transitions.add(key)
        if (sum(row[2] for row in snapshot["transitions"]) > max(0, snapshot["seen_events"] - 1)
                or (snapshot["previous"] is not None
                    and (snapshot["seen_events"] == 0 or state.config["max_patterns"] == 0))):
            raise ValueError("inconsistent_checkpoint_history")
        state._patterns = copy.deepcopy(snapshot["patterns"])
        state._transitions = copy.deepcopy(snapshot["transitions"])
        state._previous, state._seen = copy.deepcopy(snapshot["previous"]), snapshot["seen_events"]
        return state

    def restore(self, snapshot):
        # Validate a complete replacement before changing this live state.
        restored = self.from_snapshot(snapshot)
        self.config, self._patterns, self._transitions = restored.config, restored._patterns, restored._transitions
        self._previous, self._seen = restored._previous, restored._seen

    def _prediction(self):
        if self._previous is None:
            return None, 0, "no_previous_supported_motif"
        rows = [row for row in self._transitions if row[0] == self._previous]
        if not rows:
            return None, 0, "insufficient_past_support"
        support = max(row[2] for row in rows)
        winners = [row[1] for row in rows if row[2] == support]
        if support < self.config["min_support"]:
            return None, support, "insufficient_past_support"
        if len(winners) != 1:
            return None, support, "ambiguous_past_transition"
        return copy.deepcopy(winners[0]), support, None

    def _trim(self):
        evicted_patterns, evicted_transitions = 0, 0
        while len(self._patterns) > self.config["max_patterns"]:
            self._patterns.pop(0)
            evicted_patterns += 1
        while len(self._transitions) > 2 * self.config["max_patterns"]:
            self._transitions.pop(0)
            evicted_transitions += 1
        if not self.config["max_patterns"]:
            self._previous = None
        while len(_bytes(self.snapshot())) > self.config["max_state_bytes"]:
            if self._patterns:
                self._patterns.pop(0)
                evicted_patterns += 1
            elif self._transitions:
                self._transitions.pop(0)
                evicted_transitions += 1
            elif self._previous is not None:
                self._previous = None
            else:
                raise ValueError("state_header_exceeds_budget")
        return evicted_patterns, evicted_transitions

    def _observe(self, event, shape, forecast, *, learn=True):
        # The caller froze this forecast before extracting the current structure.
        predicted, support, reason = forecast
        motif = _motif(event)
        novel = shape not in self._patterns
        before = self._seen
        if before >= MAX_COUNT:
            raise ValueError("state_counter_exhausted")
        self._seen += 1
        if learn:
            if shape in self._patterns:
                self._patterns.remove(shape)
            self._patterns.append(copy.deepcopy(shape))
        if learn and self._previous is not None and motif is not None:
            previous = next((row for row in self._transitions if row[:2] == [self._previous, motif]), None)
            count = previous[2] + 1 if previous else 1
            if previous is not None:
                self._transitions.remove(previous)
            self._transitions.append([copy.deepcopy(self._previous), copy.deepcopy(motif), count])
        self._previous = copy.deepcopy(motif)
        evicted_patterns, evicted_transitions = self._trim()
        return {"seen_before": before, "predicted_motif": predicted, "observed_motif": motif,
                "past_support": support, "abstained": predicted is None, "abstain_reason": reason,
                "prediction_correct": predicted == motif if predicted is not None and motif is not None else None,
                "structural_novelty": novel, "unsupported_observed_motif": motif is None,
                "shape_or_motif_surprise": novel or predicted is None or predicted != motif,
                "history_context_dropped": motif is not None and self._previous is None,
                "evicted_patterns": evicted_patterns, "evicted_transitions": evicted_transitions}

    def encode(self, events, *, update=False, adapt_within_batch=True):
        started = time.perf_counter()
        cpu_started = time.process_time_ns()
        if (type(update) is not bool or type(adapt_within_batch) is not bool
                or type(events) is not list or len(events) > MAX_EVENTS):
            raise ValueError("bounded_event_list_required")
        if update and not adapt_within_batch:
            raise ValueError("persistent_update_requires_adaptation")
        source, nodes = _inspect(events, limit=MAX_INPUT_BYTES, depth_limit=32)
        before = self.snapshot()
        working = self.from_snapshot(before)
        dictionary, lookup, rows, predictions = [], {}, [], []
        for event in events:
            forecast = working._prediction()
            residual = []
            shape = _split(event, residual)
            key = _bytes(shape)  # Actual structural bytes, not hash equality.
            if key not in lookup:
                lookup[key] = len(dictionary)
                dictionary.append(shape)
            rows.append([lookup[key], residual])
            predictions.append(working._observe(event, shape, forecast, learn=adapt_within_batch))
        factored = {"schema_version": 1, "format": "typed-json-frames-v1", "dictionary": dictionary, "rows": rows}
        raw = {"schema_version": 1, "format": "raw-json-v1", "events": copy.deepcopy(events)}
        factored_bytes, raw_bytes = _bytes(factored), _bytes(raw)
        use_factored = len(factored_bytes) < len(raw_bytes)
        representation = factored if use_factored else raw
        result_bytes = factored_bytes if use_factored else raw_bytes
        if _bytes(decode(representation)) != source:
            raise ValueError("exact_roundtrip_failed")
        after = working.snapshot()
        if update:
            self.restore(after)
        dictionary_bytes = len(_bytes(dictionary)) if use_factored else 0
        occurrence_bytes = len(_bytes(rows)) if use_factored else len(source)
        receipt = {"schema_version": 1, "algorithm": "exact_structure_factor_and_order1_motif_v1",
                   "self_contained": True, "exact_roundtrip": True, "events": len(events),
                   "source_bytes": len(source), "raw_representation_bytes": len(raw_bytes),
                   "factored_representation_bytes": len(factored_bytes), "representation_bytes": len(result_bytes),
                   "dictionary_bytes": dictionary_bytes, "occurrences_bytes": occurrence_bytes,
                   "envelope_bytes": len(result_bytes) - dictionary_bytes - occurrence_bytes,
                   "candidate_dictionary_bytes": len(_bytes(dictionary)), "candidate_patterns": len(dictionary),
                   "fallback": not use_factored, "fallback_reason": None if use_factored else "factoring_not_smaller",
                   "source_sha256": hashlib.sha256(source).hexdigest(),
                   "source_hash_format": "ordered_typed_json_ascii_v1",
                   "representation_sha256": hashlib.sha256(result_bytes).hexdigest(),
                   "start_checkpoint_sha256": hashlib.sha256(_bytes(before)).hexdigest(),
                   "state_before_bytes": len(_bytes(before)), "state_after_bytes": len(_bytes(self.snapshot())),
                   "working_state_after_bytes": len(_bytes(after)), "state_byte_limit": self.config["max_state_bytes"],
                   "state_updated": update, "adapt_within_batch": adapt_within_batch,
                   "prediction_mode": ("start_checkpoint_then_prefix_learning" if adapt_within_batch
                                       else "checkpoint_counts_frozen_past_context_advances"),
                   "full_source_rows_read": len(events), "input_nodes": nodes,
                   "source_reads_skipped": 0, "model_calls": 0, "llm_tokens": None,
                   "token_cost_status": "NOT_MEASURED", "model_answer_equivalence": "NOT_CLAIMED",
                   "novelty_scope": "structure_and_kind_parent_arity_only; all scalar values are still read",
                   "scalar_values_always_retained": True, "prediction_record_schema": 2,
                   "prediction_records": predictions,
                   "evicted_patterns": sum(row["evicted_patterns"] for row in predictions),
                   "evicted_transitions": sum(row["evicted_transitions"] for row in predictions),
                   "wall_ms": (time.perf_counter() - started) * 1000,
                   "cpu_process_ns": time.process_time_ns() - cpu_started}
        return {"representation": representation, "receipt": receipt}

    def update(self, events):
        """Learn exactly this ordered batch; return full measured encoding diagnostics."""
        return self.encode(events, update=True)["receipt"]

    def checkpoint(self, path):
        """Atomically replace a JSON checkpoint in an existing trusted directory."""
        started = time.perf_counter()
        cpu_started = time.process_time_ns()
        snapshot = self.snapshot()
        self.from_snapshot(snapshot)
        data = _bytes(snapshot)
        path = Path(path)
        descriptor, temporary = tempfile.mkstemp(prefix=".meta-", suffix=".json.tmp", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                "wall_ms": (time.perf_counter() - started) * 1000,
                "cpu_process_ns": time.process_time_ns() - cpu_started,
                "atomic_replace": True, "directory_fsync": False}

    @classmethod
    def load(cls, path):
        with Path(path).open("rb") as handle:
            data = handle.read(MAX_STATE_BYTES + 1)
        if len(data) > MAX_STATE_BYTES:
            raise ValueError("checkpoint_byte_budget_exceeded")
        try:
            snapshot = json.loads(data, object_pairs_hook=_no_duplicate_keys)
        except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
            raise ValueError("invalid_checkpoint_json") from exc
        return cls.from_snapshot(snapshot)


def stateless_encode(events):
    """Equally informative baseline with the identical per-message dictionary.

    Receipt/forecast metadata differ; representation bytes must not depend on a
    warm cache. No claim of persistent-memory token savings follows from this.
    """
    return PersistentMetaState(max_patterns=0).encode(events)
