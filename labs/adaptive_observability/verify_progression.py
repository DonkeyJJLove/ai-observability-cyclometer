"""Independent, offline verification of saved representation/forecast traces.

No engine, metastructure encoder or benchmark is imported or executed. Runtime
record checks are reused from the separate artifact verifier. This establishes
internal consistency and deterministic prefix replay, not trusted timestamps,
actual execution, or a temporal precommitment against a party rewriting a run.
"""

from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import zlib

from .progression_metrics import evaluate_progression
from .verify import _json, _json_lines, _projection, _runtime, _same, canonical, digest, require


CHECKPOINTS = (0, 8, 32, 128)
REGIMES = ("stable", "late_change", "returning", "stochastic")
CONFIG = {"max_patterns": 64, "max_state_bytes": 262144, "min_support": 2}
FILES = {"run-plan.json", "source-manifest.json", "metrics.json", "detail-index.json",
         "learning-cost.json", "summary.json", "observations-and-encodings.jsonl.gz"}
HEX = re.compile(r"[0-9a-f]{64}\Z")
ROW_KEYS = {"stream_id", "checkpoint", "arm", "eligible", "decision_equal", "bytes", "cpu_ns",
            "forecast_made", "forecast_correct", "forecast_total"}


def _ordered(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _equal(left, right, label):
    require(_ordered(left) == _ordered(right), label)


def independent_decode(rep):
    """Interpret the published typed grammar, with no external state lookup."""
    require(type(rep) is dict and type(rep.get("schema_version")) is int and rep["schema_version"] == 1,
            "representation schema")
    counter = [0]
    types = {"s": str, "i": int, "f": float, "b": bool, "n": type(None)}

    def visit(shape, residual, cursor, depth=0):
        counter[0] += 1
        require(depth <= 32 and counter[0] <= 100000, "decoded structure budget")
        if type(shape) is str and shape in types:
            require(cursor[0] < len(residual), "missing residual")
            value = residual[cursor[0]]
            cursor[0] += 1
            require(type(value) is types[shape], "typed residual mismatch")
            require(type(value) is not float or math.isfinite(value), "nonfinite residual")
            return value
        require(type(shape) is list and len(shape) == 2 and shape[0] in ("o", "a")
                and type(shape[1]) is list, "typed structure grammar")
        if shape[0] == "a":
            return [visit(child, residual, cursor, depth + 1) for child in shape[1]]
        result = {}
        for pair in shape[1]:
            require(type(pair) is list and len(pair) == 2 and type(pair[0]) is str and pair[0] not in result,
                    "structure object key")
            result[pair[0]] = visit(pair[1], residual, cursor, depth + 1)
        return result

    if rep.get("format") == "raw-json-v1":
        require(set(rep) == {"schema_version", "format", "events"}, "raw representation fields")
        result = copy.deepcopy(rep["events"])
    else:
        require(rep.get("format") == "typed-json-frames-v1"
                and set(rep) == {"schema_version", "format", "dictionary", "rows"}, "factored representation fields")
        dictionary, rows = rep["dictionary"], rep["rows"]
        require(type(dictionary) is list and type(rows) is list and max(len(dictionary), len(rows)) <= 512,
                "representation row budget")
        require(len({_ordered(shape) for shape in dictionary}) == len(dictionary), "duplicate dictionary structure")
        result = []
        for row in rows:
            require(type(row) is list and len(row) == 2 and type(row[0]) is int
                    and 0 <= row[0] < len(dictionary) and type(row[1]) is list, "dictionary reference")
            cursor = [0]
            result.append(visit(dictionary[row[0]], row[1], cursor))
            require(cursor[0] == len(row[1]), "unused residual values")
    require(type(result) is list and len(result) <= 512 and len(_ordered(result)) <= 1048576,
            "decoded input budget")
    return result


def _structure(value):
    if type(value) is dict:
        return ["o", [[key, _structure(child)] for key, child in value.items()]]
    if type(value) is list:
        return ["a", [_structure(child) for child in value]]
    tag = {str: "s", int: "i", float: "f", bool: "b", type(None): "n"}.get(type(value))
    require(tag is not None, "non JSON observation")
    return tag


def _initial():
    return {"schema_version": 1, "format": "persistent-meta-state-v1", "config": dict(CONFIG),
            "seen_events": 0, "patterns": [], "transitions": [], "previous": None}


def _motif(event):
    # This protocol's input is specifically the closed O1 engine allowlist.
    require(type(event) is dict and type(event.get("action")) is str
            and 1 <= len(event["action"]) <= 128 and type(event.get("depends_on")) is list
            and all(type(value) is str for value in event["depends_on"]), "unsupported observation motif")
    return [event["action"], len(event["depends_on"])]


def _advance(state, event):
    # Predict from the old prefix, then inspect the newly recorded observation.
    candidates = [row for row in state["transitions"] if row[0] == state["previous"]]
    support = max((row[2] for row in candidates), default=0)
    winners = [row[1] for row in candidates if row[2] == support]
    predicted = None
    if state["previous"] is None:
        reason = "no_previous_supported_motif"
    elif support < CONFIG["min_support"]:
        reason = "insufficient_past_support"
    elif len(winners) != 1:
        reason = "ambiguous_past_transition"
    else:
        predicted, reason = copy.deepcopy(winners[0]), None
    motif, shape, before = _motif(event), _structure(event), state["seen_events"]
    novel = shape not in state["patterns"]
    state["seen_events"] += 1
    if shape in state["patterns"]:
        state["patterns"].remove(shape)
    state["patterns"].append(shape)
    if state["previous"] is not None:
        match = next((row for row in state["transitions"] if row[:2] == [state["previous"], motif]), None)
        count = match[2] + 1 if match else 1
        if match:
            state["transitions"].remove(match)
        state["transitions"].append([copy.deepcopy(state["previous"]), motif, count])
    state["previous"] = copy.deepcopy(motif)
    patterns = transitions = 0
    while len(state["patterns"]) > CONFIG["max_patterns"]:
        state["patterns"].pop(0)
        patterns += 1
    while len(state["transitions"]) > 2 * CONFIG["max_patterns"]:
        state["transitions"].pop(0)
        transitions += 1
    while len(_ordered(state)) > CONFIG["max_state_bytes"]:
        if state["patterns"]:
            state["patterns"].pop(0)
            patterns += 1
        elif state["transitions"]:
            state["transitions"].pop(0)
            transitions += 1
        else:
            state["previous"] = None
    return {"seen_before": before, "predicted_motif": predicted, "observed_motif": motif,
            "past_support": support, "abstained": predicted is None, "abstain_reason": reason,
            "prediction_correct": predicted == motif if predicted is not None else None,
            "structural_novelty": novel, "unsupported_observed_motif": False,
            "full_detail_required": novel or predicted is None or predicted != motif,
            "history_context_dropped": state["previous"] is None,
            "evicted_patterns": patterns, "evicted_transitions": transitions}


def _predictions(events, checkpoint):
    state = copy.deepcopy(checkpoint)
    return [_advance(state, event) for event in events], state


def _receipt(receipt, events, checkpoint, *, persistent):
    require(type(receipt) is dict, "missing meta receipt")
    forecasts, after = _predictions(events, checkpoint)
    record_schema = receipt.get("prediction_record_schema", 1)
    require(type(record_schema) is int and record_schema in (1, 2), "prediction record schema")
    if record_schema == 2:
        for row in forecasts:
            row["shape_or_motif_surprise"] = row.pop("full_detail_required")
        _same(receipt.get("scalar_values_always_retained"), True, "scalar values retained")
    _same(receipt.get("prediction_records"), forecasts, "forecast differs from deterministic past-only replay")
    expected = {"schema_version": 1, "algorithm": "exact_structure_factor_and_order1_motif_v1",
                "self_contained": True, "exact_roundtrip": True, "events": len(events),
                "source_bytes": len(_ordered(events)), "source_sha256": hashlib.sha256(_ordered(events)).hexdigest(),
                "source_hash_format": "ordered_typed_json_ascii_v1",
                "start_checkpoint_sha256": hashlib.sha256(_ordered(checkpoint)).hexdigest(),
                "state_before_bytes": len(_ordered(checkpoint)),
                "state_after_bytes": len(_ordered(after if persistent else checkpoint)),
                "working_state_after_bytes": len(_ordered(after)), "state_byte_limit": CONFIG["max_state_bytes"],
                "state_updated": persistent, "adapt_within_batch": True,
                "prediction_mode": "start_checkpoint_then_prefix_learning", "full_source_rows_read": len(events),
                "source_reads_skipped": 0, "model_calls": 0, "llm_tokens": None,
                "token_cost_status": "NOT_MEASURED", "model_answer_equivalence": "NOT_CLAIMED",
                "evicted_patterns": sum(row["evicted_patterns"] for row in forecasts),
                "evicted_transitions": sum(row["evicted_transitions"] for row in forecasts)}
    for key, value in expected.items():
        _same(receipt.get(key), value, "receipt." + key)
    require(type(receipt.get("cpu_process_ns")) is int and receipt["cpu_process_ns"] >= 0
            and type(receipt.get("wall_ms")) in (int, float) and math.isfinite(receipt["wall_ms"])
            and receipt["wall_ms"] >= 0, "invalid recorded timing")
    return forecasts, after


def _manifest(directory):
    require(directory.is_dir() and not directory.is_symlink(), "artifact directory")
    manifest_path = directory / "manifest.json"
    require(manifest_path.is_file() and not manifest_path.is_symlink(), "manifest unavailable")
    manifest = _json(manifest_path)
    require(type(manifest) is dict and FILES.issubset(manifest) and len(manifest) <= 600,
            "incomplete progression manifest")
    for name, checksum in manifest.items():
        require(type(name) is str and name and "\\" not in name and ":" not in name,
                "invalid artifact path")
        parts = PurePosixPath(name).parts
        require(not name.startswith("/") and all(part not in ("", ".", "..") for part in name.split("/")),
                "unsafe artifact path")
        path = directory
        for part in parts:
            path = path / part
            require(not path.is_symlink(), "symlinked artifact component")
        require(path.is_file() and type(checksum) is str and HEX.fullmatch(checksum), "artifact/hash schema")
        hasher = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1048576), b""):
                hasher.update(block)
        require(hasher.hexdigest() == checksum, "artifact hash mismatch: " + name)
    return manifest


def _representation_receipt(rep, receipt, events):
    dictionary, indexes, rows = [], {}, []

    def leaves(value):
        if type(value) is dict:
            return [leaf for child in value.values() for leaf in leaves(child)]
        if type(value) is list:
            return [leaf for child in value for leaf in leaves(child)]
        return [value]

    for event in events:
        shape = _structure(event)
        key = _ordered(shape)
        if key not in indexes:
            indexes[key] = len(dictionary)
            dictionary.append(shape)
        rows.append([indexes[key], leaves(event)])
    candidate = {"schema_version": 1, "format": "typed-json-frames-v1", "dictionary": dictionary, "rows": rows}
    raw = {"schema_version": 1, "format": "raw-json-v1", "events": events}
    chosen = candidate if len(_ordered(candidate)) < len(_ordered(raw)) else raw
    _equal(rep, chosen, "representation differs from self-contained structural baseline")
    factored = chosen is candidate
    dictionary_bytes = len(_ordered(dictionary)) if factored else 0
    occurrence_bytes = len(_ordered(rows)) if factored else len(_ordered(events))
    for key, value in {"raw_representation_bytes": len(_ordered(raw)),
                       "factored_representation_bytes": len(_ordered(candidate)),
                       "dictionary_bytes": dictionary_bytes, "occurrences_bytes": occurrence_bytes,
                       "envelope_bytes": len(_ordered(chosen)) - dictionary_bytes - occurrence_bytes,
                       "candidate_dictionary_bytes": len(_ordered(dictionary)), "candidate_patterns": len(dictionary),
                       "fallback": not factored, "fallback_reason": None if factored else "factoring_not_smaller"}.items():
        _same(receipt.get(key), value, "representation receipt." + key)


def _verify(directory):
    directory = Path(directory)
    manifest = _manifest(directory)
    plan = _json(directory / "run-plan.json")
    require(plan.get("protocol") == "persistent-metastructure-engineering-v1"
            and plan.get("phase") == "ENGINEERING_NOT_OPERATIONAL_QUALIFICATION", "unsupported progression protocol")
    _same(plan.get("checkpoints"), list(CHECKPOINTS), "checkpoint grid")
    _same(plan.get("evaluation_operations"), [128, 129, 130, 131], "evaluation grid")
    _same(plan.get("same_evaluation_events_for_all_checkpoints"), True, "matched evaluations")
    sources = _json(directory / "source-manifest.json")
    require(type(sources) is dict and sources and all(type(value) is str and HEX.fullmatch(value)
                                                    for value in sources.values()), "source manifest schema")
    _same(plan.get("source_manifest_sha256"), digest(sources), "source manifest commitment")
    streams = plan.get("streams")
    require(type(streams) is list and 1 <= len(streams) <= 128, "stream count")
    identifiers = [row.get("stream_id") for row in streams if type(row) is dict]
    require(len(identifiers) == len(streams) and all(type(value) is str and value.isascii() and value.isdigit()
                                                    and len(value) <= 20 for value in identifiers)
            and len(set(identifiers)) == len(streams), "stream identity")
    require(all(row.get("regime") in REGIMES for row in streams), "unknown declared regime")
    regimes = {row["stream_id"]: row["regime"] for row in streams}
    expected_files = FILES | {f"checkpoints/{sid}-{cp}.json" for sid in identifiers for cp in CHECKPOINTS}
    require(set(manifest) == expected_files, "unexpected/missing manifest membership")
    records = {sid: {"state": _initial(), "next_development": 0, "next_evaluation": 128,
                     "evaluation": [], "checkpoints": {0: _initial()}, "assessments": set(),
                     "cpu_sum": 0, "cost_floor": {}} for sid in identifiers}
    rows, detail_rows, learning_rows, legacy_ids = [], [], {}, False
    line_count = total_bytes = 0
    with gzip.open(directory / "observations-and-encodings.jsonl.gz", "rt", encoding="utf-8") as handle:
        for record in _json_lines(handle):
            line_count += 1
            total_bytes += len(canonical(record))
            require(line_count <= 140 * len(streams) and total_bytes <= 2 * 1024 ** 3, "trace budget")
            require(type(record) is dict and record.get("stream_id") in records, "trace stream identity")
            sid = record["stream_id"]
            current, kind = records[sid], record.get("kind")
            if kind in ("development", "evaluation_source"):
                runtime, events = record["runtime"], record["observation"]
                require(type(runtime) is dict and type(runtime.get("actions")) is list
                        and 1 <= len(runtime["actions"]) <= 256, "runtime action count")
                _runtime(runtime, runtime["seed"], "observe", 64, len(runtime["actions"]))
                for result in runtime["results"]:
                    require(result["events"] and result["events"][0].get("phase") == "guard"
                            and result["events"][-1].get("phase") == "observation", "runtime observation boundary")
                    _same(result["events"][-1].get("outcome"), result["status"], "terminal outcome")
                    _same(result["events"][-1].get("observation"), result["observation"], "terminal observation")
                _equal(events, _projection(runtime, True), "observation differs from recorded actual execution")
                legacy_ids |= any(re.match(r"observation:s[0-9a-f]{16}-o[0-9]{3}-", row["event_id"]) is not None
                                  for row in events)
                if kind == "development":
                    _same(record.get("operation"), current["next_development"], "development order")
                    require(current["next_development"] < 128 and current["next_evaluation"] == 128,
                            "development after evaluation")
                    _, current["state"] = _receipt(record["receipt"], events, current["state"], persistent=True)
                    current["cpu_sum"] += record["receipt"]["cpu_process_ns"]
                    _same(record.get("state_sha256"), digest(current["state"]), "development checkpoint commitment")
                    current["next_development"] += 1
                    cp = current["next_development"]
                    if cp in CHECKPOINTS:
                        current["checkpoints"][cp] = copy.deepcopy(current["state"])
                        learning_rows[(sid, cp)] = (current["state"]["seen_events"], len(canonical(current["state"])),
                                                   current["cpu_sum"])
                else:
                    require(current["next_development"] == 128 and current["next_evaluation"] < 132,
                            "evaluation outside frozen split")
                    _same(record.get("operation"), current["next_evaluation"], "evaluation order")
                    current["evaluation"].extend(events)
                    current["next_evaluation"] += 1
            elif kind == "assessment":
                require(current["next_evaluation"] == 132, "assessment before complete evaluation inputs")
                cp, arm, details = record["checkpoint"], record["arm"], record["details"]
                require(type(cp) is int and cp in CHECKPOINTS and arm in ("frozen", "adaptive")
                        and (cp, arm) not in current["assessments"], "assessment identity")
                current["assessments"].add((cp, arm))
                checkpoint = current["checkpoints"][cp] if arm == "adaptive" else _initial()
                events, representation = current["evaluation"], details["representation"]
                _equal(independent_decode(representation), events, "lossless reconstruction failed")
                forecasts, _ = _receipt(details["receipt"], events, checkpoint, persistent=False)
                _representation_receipt(representation, details["receipt"], events)
                _same(details.get("global_source_sha256"), digest(events), "assessment source commitment")
                _same(details.get("decision_signature_sha256"), digest(events), "declared query commitment")
                _same(details.get("exact_typed_roundtrip"), True, "declared roundtrip")
                _same(details.get("checkpoint_unchanged"), True, "declared nonmutation")
                _same(details["receipt"].get("representation_sha256"), hashlib.sha256(_ordered(representation)).hexdigest(),
                      "representation commitment")
                _same(details["receipt"].get("representation_bytes"), len(_ordered(representation)), "representation cost")
                _same(record.get("bytes"), len(canonical(representation)), "benchmark byte cost")
                _same(record.get("forecast_made"), sum(not row["abstained"] for row in forecasts), "forecast coverage")
                _same(record.get("forecast_correct"), sum(row["prediction_correct"] is True for row in forecasts),
                      "forecast accuracy")
                _same(record.get("forecast_total"), len(events), "forecast denominator")
                _same(record.get("eligible"), True, "assessment eligibility")
                _same(record.get("decision_equal"), True, "declared query equality")
                require(type(record.get("cpu_ns")) is int and record["cpu_ns"] >= details["receipt"]["cpu_process_ns"]
                        and type(details.get("wall_ns")) is int and details["wall_ns"] >= 0, "assessment timing boundary")
                rows.append({key: record[key] for key in ROW_KEYS})
                detail_rows.append((sid, cp, arm, details))
            else:
                require(False, "unknown trace record kind")
    require(line_count == 140 * len(streams), "incomplete trace coverage")
    for sid, current in records.items():
        require(current["next_development"] == 128 and current["next_evaluation"] == 132
                and len(current["assessments"]) == 8, "incomplete stream grid")
        for cp, expected in current["checkpoints"].items():
            _equal(_json(directory / "checkpoints" / f"{sid}-{cp}.json"), expected, "checkpoint differs from development replay")
    _same(_json(directory / "metrics.json"), rows, "metrics versus saved assessments")
    learning = _json(directory / "learning-cost.json")
    require(type(learning) is list and len(learning) == len(learning_rows), "learning cost coverage")
    seen = set()
    for row in learning:
        key = (row["stream_id"], row["checkpoint"])
        require(key in learning_rows and key not in seen, "learning cost identity")
        seen.add(key)
        count, size, floor = learning_rows[key]
        _same(row.get("events"), count, "learning exposure count")
        _same(row.get("state_bytes"), size, "learning state cost")
        require(type(row.get("cpu_ns")) is int and row["cpu_ns"] >= floor
                and type(row.get("wall_ns")) is int and row["wall_ns"] >= 0, "learning timing boundary")
    index = _json(directory / "detail-index.json")
    require(type(index) is list and len(index) == len(detail_rows), "detail index coverage")
    for row, (sid, cp, arm, details) in zip(index, detail_rows):
        for key, value in {"stream_id": sid, "checkpoint": cp, "arm": arm, "roundtrip": True,
                           "raw_bytes": len(canonical(records[sid]["evaluation"])), "wall_ns": details["wall_ns"]}.items():
            _same(row.get(key), value, "detail index." + key)
        if arm == "adaptive":
            path = directory / "checkpoints" / f"{sid}-{cp}.json"
            _same(row["checkpoint_file_receipt"].get("bytes"), path.stat().st_size, "checkpoint file size")
            _same(row["checkpoint_file_receipt"].get("sha256"), hashlib.sha256(path.read_bytes()).hexdigest(), "checkpoint hash")
        else:
            require(row.get("checkpoint_file_receipt") is None, "fresh baseline used checkpoint receipt")
    expected = evaluate_progression(rows, primary_checkpoint=plan["primary_checkpoint"], primary_cost=plan["primary_cost"],
                                    confidence=plan["confidence"], bootstrap_seed=plan["bootstrap_seed"],
                                    bootstrap_replicates=plan["bootstrap_replicates"])
    summary = _json(directory / "summary.json")
    missing_legacy_counters = []
    for cp in CHECKPOINTS:
        # These descriptive counts were introduced after the retained dev2 run;
        # all primary/quality/forecast values retain their strict checks.
        for name in ("baseline_streams_with_opportunities", "candidate_streams_with_opportunities"):
            if name not in summary.get("checkpoints", {}).get(str(cp), {}).get("forecast", {}):
                expected["checkpoints"][str(cp)]["forecast"].pop(name, None)
                missing_legacy_counters.append(f"checkpoints.{cp}.forecast.{name}")
    for key, value in expected.items():
        if key != "phase":
            _same(summary.get(key), value, "recomputed summary." + key)
    _same(summary.get("lossless_roundtrip_status"), "PASS", "summary roundtrip")
    _same(summary.get("source_reads_skipped"), 0, "summary skipped reads")
    _same(summary.get("real_model_calls"), 0, "summary model calls")
    if "forecast_by_regime_descriptive" in summary:
        expected_regimes = {}
        for regime in REGIMES:
            stream_count = sum(value == regime for value in regimes.values())
            grouped = {}
            for cp in CHECKPOINTS:
                grouped[str(cp)] = {}
                for arm in ("frozen", "adaptive"):
                    selected = [row for row in rows if regimes[row["stream_id"]] == regime
                                and row["checkpoint"] == cp and row["arm"] == arm]
                    ratios = [row["forecast_correct"] / row["forecast_total"] for row in selected]
                    grouped[str(cp)][arm] = {"macro_accuracy": math.fsum(ratios) / len(ratios) if ratios else None,
                                             "streams": len(selected)}
            expected_regimes[regime] = {"streams": stream_count, "checkpoints": grouped}
        _same(summary["forecast_by_regime_descriptive"], expected_regimes, "recomputed regime forecast summary")
    return {"schema_version": 1, "status": "PASS", "verified_streams": len(streams),
            "verified_assessments": len(rows), "verified_trace_records": line_count,
            "experiment_primary_cost_status": expected["primary_cost_advantage"]["status"],
            "lossless_reconstruction": "PASS", "deterministic_prefix_forecast_replay": "PASS",
            "temporal_precommitment": "NOT_ESTABLISHED", "actual_execution_authentication": "NOT_ESTABLISHED",
            "cpu_wall_measurements": "CONSISTENCY_ONLY", "legacy_seed_identity_disclosure": legacy_ids,
            "legacy_optional_counters_not_recorded": missing_legacy_counters,
            "forecast_by_regime_verified": "forecast_by_regime_descriptive" in summary,
            "scope": "closed artifact consistency; no operational/model/progression qualification",
            "errors": []}


def verify_artifacts(directory):
    try:
        return _verify(directory)
    except (OSError, EOFError, ValueError, TypeError, KeyError, IndexError, AttributeError,
            RecursionError, OverflowError, zlib.error) as error:
        return {"schema_version": 1, "status": "FAIL", "errors": [str(error)],
                "temporal_precommitment": "NOT_ESTABLISHED"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args(argv)
    result = verify_artifacts(arguments.directory)
    data = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if arguments.output:
        arguments.output.write_text(data, encoding="utf-8")
    print(data, end="")
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
