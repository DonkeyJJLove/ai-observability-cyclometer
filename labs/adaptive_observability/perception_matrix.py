"""Development probes of the actual 0.1.2 perception implementation.

No LLM, learned parameters or field incidents. Identical and changed inputs are
explicit controls. Forecasts are committed by encode_frames before each row.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random

from ai_observatory.cyclometer import analyze_relations
from ai_observatory.events import normalize_event
from ai_observatory.perception import decode_frames, encode_frames, select_perception


CASES = ("stable", "periodic", "abrupt_change", "novel_event", "changing_version",
         "changing_trace", "timing_jitter", "missing_parent")


def make_events(case, count=120):
    if case not in CASES or not 1 <= count <= 500:
        raise ValueError("unsupported finite probe")
    beginning = datetime(2026, 1, 1, tzinfo=timezone.utc)
    jitter = random.Random(901337)
    elapsed = 0
    rows = []
    for index in range(count):
        attributes = {"operation": "read", "state": "unchanged"}
        if case == "abrupt_change" and index >= 60:
            attributes["state"] = "new-regime"
        if case == "novel_event" and index == 60:
            attributes["state"] = "new-observed-value"
        if case == "changing_version":
            attributes["version"] = index
        elapsed += jitter.randint(1, 1_000_000) if case == "timing_jitter" else 1_000_000
        event = normalize_event({
            "event_id": f"probe-{index:04d}",
            "occurred_at": (beginning + timedelta(microseconds=elapsed)).isoformat(),
            "actor_id": "probe-actor", "session_id": "probe-session",
            "trace_id": f"probe-trace-{index}" if case == "changing_trace" else "probe-trace",
            "component_id": f"component-{index % 3}" if case == "periodic" else "component-a",
            "event_type": "workflow.step", "action": "read", "outcome": "ok",
            "parent_id": "missing-parent" if case == "missing_parent" and index == 60 else "",
            "attributes": attributes}, source="synthetic-perception-probe")
        event["_seq"] = index + 1
        rows.append(event)
    return rows


def evaluate(output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    inputs, results = {}, []
    for case in CASES:
        rows = make_events(case)
        archive, predictions, ordered = encode_frames(rows)
        chosen = select_perception(rows, analyze_relations(rows), max_context_chars=100_000)
        receipt = chosen["receipt"]
        prefix_invariant = encode_frames(rows[:60])[1] == predictions[:60]
        bins = []
        for start in range(0, 120, 10):
            sample = predictions[start:start + 10]
            made = sum(x["predicted_frame_index"] is not None for x in sample)
            matches = sum(x["prediction_match"] for x in sample)
            bins.append({"start_index": start, "events": len(sample), "predictions": made,
                         "matches": matches, "abstentions": len(sample)-made,
                         "match_rate_all_events": matches/len(sample),
                         "accuracy_when_predicted": matches/made if made else None})
        changed_retained = ("probe-0060" in receipt.get("shown_evidence_ids", []))
        integrity = (decode_frames(archive) == ordered and prefix_invariant
                     and chosen["eligible"] and receipt["certified"]
                     and receipt["input_reconstruction_equal"]
                     and receipt["model_projection_reconstruction_equal"]
                     and (case not in {"abrupt_change", "novel_event", "missing_parent"} or changed_retained))
        selected_keys = ("context_bytes", "full_context_bytes", "context_byte_reduction_fraction",
                         "exact_frame_baseline_context_bytes", "run_length_baseline_context_bytes",
                         "baseline_metric_scope", "omitted_event_count", "shown_event_count", "predictor", "fallback_reasons")
        results.append({"case": case, "integrity": "PASS" if integrity else "FAIL",
                        "prefix_predictions_unchanged": prefix_invariant,
                        "changed_event_retained": changed_retained if case in {"abrupt_change", "novel_event", "missing_parent"} else None,
                        "prediction_bins": bins, "receipt": {k: receipt.get(k) for k in selected_keys}})
        inputs[case] = rows
    # Repeated analyses do not carry state: measure the actual exposed function.
    probe = make_events("stable", 8)
    cold = encode_frames(probe)[1]
    encode_frames(make_events("stable", 120))
    after_exposure = encode_frames(copy.deepcopy(probe))[1]
    persistence = {"probe_events": 8, "exposure_events": 120,
                   "cold_predictions": cold, "post_exposure_predictions": after_exposure,
                   "predictions_identical": cold == after_exposure,
                   "interpretation": "no state retained between encode_frames calls; within-window adaptation is a separate measurement"}
    report = {"schema_version": 1, "phase": "DEVELOPMENT_NOT_CONFIRMATORY",
              "integrity_status": "PASS" if all(x["integrity"] == "PASS" for x in results) else "FAIL",
              "scope": "actual perception functions; synthetic events; no autonomous enforcement or LLM",
              "real_model_calls": 0, "cases": results, "cross_call_state": persistence}
    (output / "inputs.json").write_text(json.dumps(inputs, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    (output / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    print(json.dumps({"integrity_status": report["integrity_status"],
                      "cases": [{"case": r["case"], **r["receipt"]} for r in results],
                      "cross_call_predictions_identical": persistence["predictions_identical"]}, sort_keys=True))
    return 0 if report["integrity_status"] == "PASS" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    return evaluate(parser.parse_args().output)


if __name__ == "__main__":
    raise SystemExit(main())
