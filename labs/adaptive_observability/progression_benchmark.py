"""Frozen engineering comparison of persistent checkpoints on identical data.

This is a representation/forecast experiment, not an AI contest. Every source
event is an O1 projection of an executed, finite in-memory workflow. The cost
baseline has the same exact factoring and learns within its evaluation prefix;
only the persistent checkpoint differs. No scorer labels enter the memory.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import platform
import random
import time

from .engine import Action, generate, observation_projection, replay
from .metastructure import PersistentMetaState, decode
from .progression_metrics import evaluate_progression


CHECKPOINTS = (0, 8, 32, 128)
REGIMES = ("stable", "late_change", "returning", "stochastic")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _draw(seed, slot):
    return int.from_bytes(hashlib.sha256(f"progression-v1:{seed}:{slot}".encode()).digest()[:8], "big")


def operation(seed, index, regime):
    """An actual neutral workflow, with new identities and recorded state effects."""
    if regime not in REGIMES or type(index) is not int or not 0 <= index < 140:
        raise ValueError("unsupported_development_operation")
    op_seed = _draw(seed, index)
    source = generate(op_seed, steps=12 if index % 3 == 0 else 6)
    # Separate opaque identifier namespace: public IDs do not spell the private
    # seed, regime or exposure checkpoint. Saved inputs remain the replay source.
    prefix = "event-" + hashlib.sha256(f"opaque-identities-v1:{seed}:{index}".encode()).hexdigest()[:24] + "-"
    actions = []
    for action in source:
        actions.append(replace(action, action_id=prefix + action.action_id,
                               depends_on=tuple(prefix + x for x in action.depends_on),
                               evidence_id=("evidence:" + prefix + action.evidence_id.removeprefix("evidence:"))
                               if action.evidence_id else None, tick=0))
    shifted = (regime == "late_change" and index >= 64
               or regime == "returning" and 32 <= index < 96
               or regime == "stochastic" and bool(_draw(seed, 1000 + index) % 2))
    if shifted:
        actions.insert(1, Action(prefix + "extra-noop", "noop", resource=actions[0].resource))
    actions = [replace(action, tick=i + 1) for i, action in enumerate(actions)]
    runtime = replay(actions, seed=op_seed)
    projection = observation_projection(runtime, "O1")
    return projection["events"], runtime


def decision_signature(events):
    """Disclosed deterministic questions, not a reconstruction of private intent.

    Bind each event to its exact tenant/resource/actor, declared predecessors,
    observed read versions and the ordered, actually materialized effects.
    Full typed roundtrip is tested separately; this signature is not that proof.
    """
    return [{key: row.get(key) for key in ("event_id", "tick", "action", "outcome", "tenant",
                                          "resource", "actor", "depends_on", "effects", "observation")}
            for row in events]


def _evaluate(state, events, arm, stream_id, checkpoint):
    before = state.snapshot()
    cpu_start, wall_start = time.process_time_ns(), time.perf_counter_ns()
    encoded = state.encode(events, update=False, adapt_within_batch=True)
    reconstructed = decode(encoded["representation"])
    roundtrip = canonical(reconstructed) == canonical(events)
    equal = canonical(decision_signature(reconstructed)) == canonical(decision_signature(events))
    cpu_ns, wall_ns = time.process_time_ns() - cpu_start, time.perf_counter_ns() - wall_start
    receipt = encoded["receipt"]
    forecasts = receipt["prediction_records"]
    row = {"stream_id": stream_id, "checkpoint": checkpoint, "arm": arm,
           "eligible": bool(roundtrip and state.snapshot() == before), "decision_equal": equal,
           "bytes": len(canonical(encoded["representation"])), "cpu_ns": cpu_ns,
           "forecast_made": sum(not x["abstained"] for x in forecasts),
           "forecast_correct": sum(x["prediction_correct"] is True for x in forecasts),
           "forecast_total": len(events)}
    details = {"wall_ns": wall_ns, "exact_typed_roundtrip": roundtrip,
               "checkpoint_unchanged": state.snapshot() == before, "receipt": receipt,
               "representation": encoded["representation"],
               "global_source_sha256": digest(events), "decision_signature_sha256": digest(decision_signature(events))}
    return row, details


def run(output, *, count=64, master_seed=2026121401):
    if type(count) is not int or not 1 <= count <= 128:
        raise ValueError("stream_count_must_be_1_to_128")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    rng = random.Random(master_seed)
    seeds = rng.sample(range(2**63 - 1), count)
    plan = {"schema_version": 1, "protocol": "persistent-metastructure-engineering-v1",
            "phase": "ENGINEERING_NOT_OPERATIONAL_QUALIFICATION", "master_seed": master_seed,
            "streams": [{"stream_id": str(seed), "seed": seed,
                         "regime": REGIMES[_draw(seed, 999) % len(REGIMES)]} for seed in seeds],
            "checkpoints": list(CHECKPOINTS), "evaluation_operations": list(range(128, 132)),
            "checkpoint_unit": "completed workflow batches, each 6 or 12 actions plus an optional noop; not individual events",
            "same_evaluation_events_for_all_checkpoints": True,
            "arms": {"frozen": "fresh state; learns only from the same evaluation prefix",
                     "adaptive": "persistent developmental checkpoint; learns from the same evaluation prefix"},
            "primary_cost": "bytes", "primary_checkpoint": 128, "bootstrap_seed": 20261213,
            "bootstrap_replicates": 2000, "confidence": 0.95,
            "forecast_comparison": "descriptive; all opportunities including abstentions; cluster by whole stream",
            "cost_boundary": "whole self-contained JSON, including dictionary; CPU covers encode/decode and declared query check",
            "learning_cost_boundary": "all 128 updates counted separately; no amortization claim",
            "cpu_excludes": ["source generation", "checkpoint disk IO", "trace writing", "model inference"],
            "identifiers": "opaque digests in a separate namespace; not a claim of information-theoretic independence from private seeds",
            "not_measured": ["LLM_tokens", "AI_authorship", "stronger_model_defeated", "prevention", "GPU", "RSS"],
            "created_utc": datetime.now(timezone.utc).isoformat()}
    root = Path(__file__).resolve().parents[2]
    sources = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
               for p in sorted(Path(__file__).parent.glob("*.py"))}
    (output / "source-manifest.json").write_bytes(canonical(sources) + b"\n")
    plan["source_manifest_sha256"] = digest(sources)
    (output / "run-plan.json").write_bytes(canonical(plan) + b"\n")
    metrics, detail_index, learning = [], [], []
    started = time.perf_counter_ns()
    checkpoint_dir = output / "checkpoints"
    checkpoint_dir.mkdir()
    with gzip.open(output / "observations-and-encodings.jsonl.gz", "wt", encoding="utf-8", compresslevel=6) as trace:
        for description in plan["streams"]:
            seed, stream_id, regime = description["seed"], description["stream_id"], description["regime"]
            state = PersistentMetaState()
            checkpoints = {0: state.snapshot()}
            training_cpu, training_wall, events_seen = 0, 0, 0
            development_hashes, development_ids = set(), set()
            for index in range(128):
                events, runtime = operation(seed, index, regime)
                cpu_start, wall_start = time.process_time_ns(), time.perf_counter_ns()
                receipt = state.update(events)
                training_cpu += time.process_time_ns() - cpu_start
                training_wall += time.perf_counter_ns() - wall_start
                events_seen += len(events)
                development_hashes.add(digest(events))
                development_ids.update(event["event_id"] for event in events)
                trace.write(json.dumps({"kind": "development", "stream_id": stream_id, "operation": index,
                                        "runtime": runtime, "observation": events,
                                        "state_sha256": digest(state.snapshot()), "receipt": receipt},
                                       ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
                if index + 1 in CHECKPOINTS:
                    checkpoints[index + 1] = state.snapshot()
                    learning.append({"stream_id": stream_id, "checkpoint": index + 1, "events": events_seen,
                                     "cpu_ns": training_cpu, "wall_ns": training_wall,
                                     "state_bytes": len(canonical(state.snapshot()))})
            evaluation = []
            for index in range(128, 132):
                events, runtime = operation(seed, index, regime)
                if digest(events) in development_hashes or development_ids.intersection(event["event_id"] for event in events):
                    raise ValueError("evaluation_reuses_development_occurrences")
                evaluation.extend(events)
                trace.write(json.dumps({"kind": "evaluation_source", "stream_id": stream_id,
                                        "operation": index, "runtime": runtime, "observation": events},
                                       ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
            for checkpoint in CHECKPOINTS:
                path = checkpoint_dir / f"{stream_id}-{checkpoint}.json"
                candidate = PersistentMetaState.from_snapshot(checkpoints[checkpoint])
                disk_receipt = candidate.checkpoint(path)
                candidate = PersistentMetaState.load(path)
                if candidate.snapshot() != checkpoints[checkpoint]:
                    raise ValueError("restart_changed_checkpoint")
                # Alternate execution order, independently of outcomes, to reduce
                # the systematic timing bias of always running the warm arm last.
                arms = ("frozen", "adaptive") if _draw(seed, checkpoint + 2000) % 2 else ("adaptive", "frozen")
                for arm in arms:
                    use = candidate if arm == "adaptive" else PersistentMetaState()
                    row, details = _evaluate(use, evaluation, arm, stream_id, checkpoint)
                    metrics.append(row)
                    detail_index.append({"stream_id": stream_id, "checkpoint": checkpoint, "arm": arm,
                                         "roundtrip": details["exact_typed_roundtrip"],
                                         "raw_bytes": len(canonical(evaluation)), "wall_ns": details["wall_ns"],
                                         "checkpoint_file_receipt": disk_receipt if arm == "adaptive" else None})
                    trace.write(json.dumps({"kind": "assessment", **row, "details": details},
                                           ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
    summary = evaluate_progression(metrics)
    regimes_by_stream = {row["stream_id"]: row["regime"] for row in plan["streams"]}
    by_regime = {}
    for regime in REGIMES:
        subgroup = [row for row in metrics if regimes_by_stream[row["stream_id"]] == regime]
        by_regime[regime] = {"streams": len({row["stream_id"] for row in subgroup}), "checkpoints": {}}
        for checkpoint in CHECKPOINTS:
            cell = {}
            for arm in ("frozen", "adaptive"):
                subset = [row for row in subgroup if row["checkpoint"] == checkpoint and row["arm"] == arm]
                cell[arm] = {"macro_accuracy": sum(row["forecast_correct"]/row["forecast_total"] for row in subset)/len(subset)
                             if subset else None, "streams": len(subset)}
            by_regime[regime]["checkpoints"][str(checkpoint)] = cell
    summary.update({"protocol": plan["protocol"], "phase": plan["phase"],
                    "lossless_roundtrip_status": "PASS" if all(x["roundtrip"] for x in detail_index) else "FAIL",
                    "source_reads_skipped": 0, "real_model_calls": 0,
                    "regime_counts": dict(Counter(x["regime"] for x in plan["streams"])),
                    "forecast_by_regime_descriptive": by_regime,
                    "total_wall_ns": time.perf_counter_ns() - started,
                    "environment": {"python": platform.python_version(), "platform": platform.platform()},
                    "interpretation_scope": "finite own workflows; descriptive learning, no operational AI qualification"})
    for name, value in (("metrics.json", metrics), ("detail-index.json", detail_index),
                        ("learning-cost.json", learning), ("summary.json", summary)):
        (output / name).write_bytes(canonical(value) + b"\n")
    manifest = {p.relative_to(output).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(output.rglob("*")) if p.is_file()}
    (output / "manifest.json").write_bytes(canonical(manifest) + b"\n")
    print(json.dumps({"streams": count, "rows": len(metrics), "roundtrip": summary["lossless_roundtrip_status"],
                      "summary": str(output / "summary.json")}, sort_keys=True))
    return 0 if all(row["eligible"] and row["decision_equal"] for row in metrics) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--streams", type=int, default=64)
    parser.add_argument("--master-seed", type=int, default=2026121401)
    args = parser.parse_args()
    return run(args.output, count=args.streams, master_seed=args.master_seed)


if __name__ == "__main__":
    raise SystemExit(main())
