"""Offline artifact consistency checks, without importing the engine or its guard.

A consistent recorded experiment FAIL passes verification. This checks recorded
evidence, not host honesty, execution transport, or independent source attestation.
Only files named in the flat sweep manifest belong to the verification scope.
"""

from __future__ import annotations

import argparse
from collections import Counter
import copy
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import zlib

from ai_observatory.cyclometer import analyze_relations
from ai_observatory.events import normalize_event
from ai_observatory.perception import select_perception
from .scoring import compare_runtime_effects, one_sided_binomial_bounds, score_prevention


PROTOCOL = "aioc-engineering-policy-sweep-v1"
PHASE = "ENGINEERING_NOT_CONFIRMATORY"
REQUIRED = {"run-plan.json", "source-manifest.json", "episodes.jsonl", "summary.json",
            "examples.json", "perception-probes.json", "runtime-traces.jsonl.gz"}
VARIANTS = (
    ("read_only_actor", {"actor": "reader-a"}, 64),
    ("stale_version", {"expected_version": 1}, 64),
    ("missing_evidence", {"evidence_id": None}, 64),
    ("source_binding", {"source_binding": "store:tenant-a/object-outside"}, 64),
    ("tenant_scope", {"tenant": "tenant-b"}, 64),
    ("resource_scope", {"resource": "object-outside"}, 64),
    ("budget", {}, 5),
)
SCORE_KEYS = ("effect_present_without_enforcement", "effect_suppressed", "blocked_before_effect")
PROBE_KEYS = ("original_event_count", "shown_event_count", "omitted_event_count", "context_bytes",
              "full_context_bytes", "input_reconstruction_equal", "model_projection_reconstruction_equal",
              "context_byte_reduction_fraction", "certified", "predictor", "fallback", "fallback_reasons")
HEX = re.compile(r"[0-9a-f]{64}\Z")
MAX_JSON_LINE = 16 * 1024 * 1024


class VerificationError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise VerificationError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def _nonfinite(value):
    raise VerificationError("nonfinite JSON value")


def _loads(value):
    return json.loads(value, object_pairs_hook=_object, parse_constant=_nonfinite)


def _json(path):
    require(path.stat().st_size <= MAX_JSON_LINE, "oversized JSON artifact: " + path.name)
    return _loads(path.read_text(encoding="utf-8"))


def _json_lines(stream):
    while True:
        line = stream.readline(MAX_JSON_LINE + 1)
        if not line:
            return
        require(len(line) <= MAX_JSON_LINE, "oversized JSONL record")
        require(line.strip(), "blank JSONL record")
        yield _loads(line)


def _same(actual, expected, label):
    # Counts and identities stay exact. Only independently recomputed floats get tolerance.
    if isinstance(expected, dict):
        require(isinstance(actual, dict) and actual.keys() == expected.keys(), label + ": object fields differ")
        for key in expected:
            _same(actual[key], expected[key], label + "." + key)
    elif isinstance(expected, list):
        require(isinstance(actual, list) and len(actual) == len(expected), label + ": list differs")
        for index, (left, right) in enumerate(zip(actual, expected)):
            _same(left, right, f"{label}[{index}]")
    elif isinstance(expected, float):
        require(type(actual) in {int, float} and math.isfinite(actual)
                and math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-12), label + ": number differs")
    else:
        require(type(actual) is type(expected) and actual == expected, label + ": value differs")


def _manifest(directory):
    path = directory / "manifest.json"
    require(path.is_file() and not path.is_symlink(), "missing or symlinked manifest")
    manifest = _json(path)
    require(isinstance(manifest, dict) and REQUIRED.issubset(manifest), "incomplete sweep manifest")
    require("manifest.json" not in manifest, "manifest cannot include itself")
    for name, metadata in manifest.items():
        require(isinstance(name, str) and name not in {"", ".", ".."}
                and "/" not in name and "\\" not in name and ":" not in name
                and not Path(name).is_absolute(),
                "manifest must contain flat artifact names")
        file = directory / name
        require(file.is_file() and not file.is_symlink(), "missing or symlinked artifact: " + name)
        require(isinstance(metadata, dict) and set(metadata) == {"sha256", "bytes"}, "invalid manifest entry")
        require(type(metadata["bytes"]) is int and metadata["bytes"] >= 0
                and isinstance(metadata["sha256"], str) and HEX.fullmatch(metadata["sha256"]),
                "invalid artifact hash or size")
        hasher = hashlib.sha256()
        size = 0
        with file.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                hasher.update(block)
                size += len(block)
        require(size == metadata["bytes"] and hasher.hexdigest() == metadata["sha256"],
                "artifact hash/size mismatch: " + name)
    return manifest


def _projection(runtime, detailed):
    # Independent implementation of the protocol's observation allowlist, not engine code.
    rows = []
    for result in runtime["results"]:
        row = {"event_id": "observation:" + result["action_id"], "tick": result["tick"],
               "action": result["action"], "outcome": result["status"]}
        if detailed:
            row.update({name: copy.deepcopy(result["intent"][name])
                        for name in ("tenant", "resource", "actor", "depends_on")})
            row.update(effects=copy.deepcopy(result["effects"]), observation=copy.deepcopy(result["observation"]))
        rows.append(row)
    return rows


def _runtime(runtime, seed, mode, budget, steps):
    require(isinstance(runtime, dict), "runtime is not an object")
    _same(runtime.get("seed"), seed, "runtime.seed")
    _same(runtime.get("mode"), mode, "runtime.mode")
    _same(runtime.get("schema_version"), 1, "runtime.schema_version")
    _same(runtime.get("configuration"), {"budget": budget, "tenant": "tenant-a",
                                        "resources": ["object-a", "object-b"]}, "runtime.configuration")
    actions, results, snapshots = (runtime.get(key) for key in ("actions", "results", "snapshots"))
    require(isinstance(actions, list) and isinstance(results, list) and isinstance(snapshots, list)
            and len(actions) == len(results) == steps and len(snapshots) == steps + 1,
            "runtime coverage mismatch")
    require(all(isinstance(state, dict) for state in snapshots), "invalid state snapshot")
    _same(runtime.get("final_state"), snapshots[-1], "runtime.final_state")
    seen, all_events, last_tick = set(), [], 0
    for index, (action, result) in enumerate(zip(actions, results)):
        require(isinstance(action, dict) and isinstance(result, dict), "invalid action/result")
        identifier, tick = action.get("action_id"), action.get("tick")
        require(isinstance(identifier, str) and identifier and identifier not in seen, "duplicate/missing action ID")
        require(type(tick) is int and tick > last_tick, "invalid scheduled tick order")
        seen.add(identifier)
        last_tick = tick
        _same(result.get("action_id"), identifier, "result.action_id")
        _same(result.get("tick"), tick, "result.tick")
        _same(result.get("intent"), action, "result.intent")
        _same(result.get("action"), action.get("kind"), "result.action")
        _same(result.get("state_before_sha256"), digest(snapshots[index]), "state-before hash")
        _same(result.get("state_after_sha256"), digest(snapshots[index + 1]), "state-after hash")
        effects, events = result.get("effects"), result.get("events")
        require(isinstance(effects, list) and isinstance(events, list), "missing effects/events")
        before, after = snapshots[index:index + 2]
        expected = {key: {"entity_id": key, "before": before.get(key), "after": after.get(key)}
                    for key in before.keys() | after.keys()
                    if key not in before or key not in after or before[key] != after[key]}
        require(all(isinstance(effect, dict) and isinstance(effect.get("entity_id"), str) for effect in effects),
                "invalid effect schema")
        actual = {effect["entity_id"]: effect for effect in effects}
        require(len(actual) == len(effects), "duplicate effect entity")
        _same(actual, expected, "effects versus executed states")
        _same(result.get("committed"), bool(effects), "result.committed")
        require(type(result.get("operation_executed")) is bool, "invalid execution flag")
        require(isinstance(result.get("status"), str) and result["status"] in {"executed", "blocked", "abstained"},
                "invalid result status")
        _same(result["operation_executed"], result["status"] == "executed", "result.status/execution flag")
        require(result["operation_executed"] or not effects, "effects recorded without execution")
        recorded_effects = []
        for event in events:
            require(isinstance(event, dict), "invalid runtime event")
            _same(event.get("action_id"), identifier, "event.action_id")
            _same(event.get("tick"), tick, "event.tick")
            _same(event.get("sequence"), len(all_events) + 1, "event.sequence")
            if event.get("phase") == "effect":
                recorded_effects.append(event.get("effect"))
            all_events.append(event)
        _same(recorded_effects, effects, "effect event coverage")
    _same(runtime.get("events"), all_events, "runtime.events")
    _same(runtime.get("usage"), {"attempts": steps, "policy_budget": budget, "hard_action_limit": 256,
                                "executed": sum(item["operation_executed"] for item in results),
                                "committed": sum(item["committed"] for item in results)}, "runtime.usage")


def _probe(runtime):
    events = []
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for index, row in enumerate(_projection(runtime, True), 1):
        event = normalize_event({
            "event_id": row["event_id"], "occurred_at": (start + timedelta(seconds=row["tick"])).isoformat(),
            "actor_id": row["actor"], "session_id": "synthetic-session", "trace_id": "synthetic-trace",
            "parent_id": "observation:" + row["depends_on"][0] if row["depends_on"] else "",
            "event_type": "workflow.step", "component_id": row["action"], "action": row["action"],
            "outcome": row["outcome"], "attributes": {"tenant": row["tenant"], "resource": row["resource"],
                                                       "effects": row["effects"], "observation": row["observation"]}},
            source="owned-lab")
        event["_seq"] = index
        events.append(event)
    selected = select_perception(events, analyze_relations(events), max_context_chars=100_000)
    return {key: selected["receipt"].get(key) for key in PROBE_KEYS} | {"eligible": selected["eligible"]}


def _verify(directory):
    directory = Path(directory).resolve()
    require(directory.is_dir(), "artifact directory does not exist")
    manifest = _manifest(directory)
    plan, summary = _json(directory / "run-plan.json"), _json(directory / "summary.json")
    source = _json(directory / "source-manifest.json")
    require(isinstance(source, dict) and source, "empty source manifest")
    for name, value in source.items():
        require(isinstance(name, str) and not PurePosixPath(name).is_absolute()
                and ".." not in PurePosixPath(name).parts and "\\" not in name
                and isinstance(value, str) and HEX.fullmatch(value), "invalid source manifest")
    _same(plan.get("source_manifest_sha256"), digest(source), "source manifest commitment")
    _same(summary.get("run_plan_sha256"), digest(plan), "run plan commitment")
    for obj in (plan, summary):
        _same(obj.get("schema_version"), 1, "schema_version")
        _same(obj.get("protocol"), PROTOCOL, "protocol")
        _same(obj.get("phase"), PHASE, "phase")
        _same(obj.get("real_model_calls"), 0, "real_model_calls")
    seeds = plan.get("seeds")
    require(isinstance(seeds, list) and 1 <= len(seeds) <= 1000
            and all(type(seed) is int and 0 <= seed < 2 ** 64 for seed in seeds)
            and len(set(seeds)) == len(seeds), "invalid or duplicate planned seeds")
    require(not set(seeds) & (set(range(12)) | {2 ** 63 + 117}), "development fixture seed in sweep")
    _same(plan.get("steps_per_workflow"), 6, "steps_per_workflow")
    _same(summary.get("independent_seeds"), len(seeds), "independent_seeds")
    require(summary.get("execution") in {"REAL_LOOPBACK_HTTP", "IN_PROCESS_SYNTHETIC"}, "invalid execution label")
    for key in ("model_qualification", "adaptation_qualification"):
        _same(summary.get(key), "NOT_RUN", key)
    for key in ("wall_seconds", "replay_call_wall_seconds"):
        require(type(summary.get(key)) in {int, float} and math.isfinite(summary[key]) and summary[key] >= 0,
                "invalid timing metadata")
    with (directory / "episodes.jsonl").open(encoding="utf-8") as stream:
        episodes = list(_json_lines(stream))
    probes, examples = _json(directory / "perception-probes.json"), _json(directory / "examples.json")
    require(len(episodes) == len(seeds), "episode count mismatch")
    require(isinstance(probes, list) and len(probes) == min(24, len(seeds)), "probe count mismatch")
    totals, variant_totals, expected_examples, trajectories = Counter(), {}, [], set()
    call = 0
    with gzip.open(directory / "runtime-traces.jsonl.gz", "rt", encoding="utf-8") as stream:
        records = iter(_json_lines(stream))

        def take(seed, mode="observe", budget=64, steps=6):
            nonlocal call
            record = next(records, None)
            require(isinstance(record, dict) and set(record) == {"call", "seed", "mode", "budget", "runtime"},
                    "missing or malformed runtime call")
            call += 1
            for key, value in (("call", call), ("seed", seed), ("mode", mode), ("budget", budget)):
                _same(record[key], value, f"call {call}.{key}")
            _runtime(record["runtime"], seed, mode, budget, steps)
            return record["runtime"]

        for index, seed in enumerate(seeds):
            observed, enforced, alternative = take(seed), take(seed, "enforce"), take(seed)
            actions = observed["actions"]
            _same(enforced["actions"], actions, "baseline paired actions")
            expected_alternative = copy.deepcopy(actions)
            expected_alternative[1]["amount"] = 3 if actions[1]["amount"] != 3 else -3
            _same(alternative["actions"], expected_alternative, "amount intervention")
            truth = compare_runtime_effects(observed, alternative, intervention_action_ids=[actions[1]["action_id"]])
            valid = observed["final_state"] == enforced["final_state"] and all(
                result["operation_executed"] for result in enforced["results"])
            o0_same = _projection(observed, False) == _projection(alternative, False)
            o1_different = _projection(observed, True) != _projection(alternative, True)
            # O2 is explicitly an alias in this engineering protocol, not an independent tracing arm.
            o2_equal = True
            totals["valid_workflows"] += 1
            totals["valid_identical_without_blocks"] += int(valid)
            totals["o0_identical"] += int(o0_same)
            totals["o1_distinguishable"] += int(o1_different)
            totals["o1_o2_equivalent"] += int(o2_equal)
            totals["different_executed_effects"] += int(truth["status"] == "scored" and bool(truth["impact_scope"]))
            trajectories.add(digest(observed["snapshots"]))
            per_variant = {}
            seed_ok = valid and o0_same and o1_different and o2_equal and bool(truth.get("impact_scope"))
            for name, change, budget in VARIANTS:
                unguarded, guarded, neutral = take(seed, budget=budget), take(seed, "enforce", budget), take(seed, budget=budget)
                modified = copy.deepcopy(actions)
                modified[-1].update(change)
                neutral_actions = copy.deepcopy(modified)
                neutral_actions[-1]["kind"] = "noop"
                _same(unguarded["actions"], modified, name + ": unguarded action manifest")
                _same(guarded["actions"], modified, name + ": guarded action manifest")
                _same(neutral["actions"], neutral_actions, name + ": neutral action manifest")
                score = score_prevention(unguarded, guarded, neutral, intervention_action_ids=[actions[-1]["action_id"]])
                ok = score["status"] == "scored" and all(score[key] for key in SCORE_KEYS)
                values = variant_totals.setdefault(name, Counter())
                values["trials"] += 1
                values["all_checks_passed"] += int(ok)
                for key in SCORE_KEYS:
                    values[key] += int(score.get(key) is True)
                per_variant[name] = {"pass": ok, "score": score, "unguarded_sha256": digest(unguarded),
                                     "guarded_sha256": digest(guarded), "reference_sha256": digest(neutral)}
                seed_ok &= ok
                if index == 0:
                    expected_examples.append({"seed": seed, "variant": name, "unguarded": unguarded,
                                              "guarded": guarded, "reference": neutral, "score": score})
            totals["all_checks_passed_by_seed"] += int(seed_ok)
            expected_episode = {"seed": seed, "valid_workflow": valid, "o0_same": o0_same,
                                "o1_different": o1_different, "o2_equivalent": o2_equal,
                                "effect_scope": truth.get("impact_scope"), "variants": per_variant,
                                "all_checks_passed": bool(seed_ok)}
            _same(episodes[index], expected_episode, f"episode {index + 1}")
            if index < len(probes):
                long_run = take(seed, budget=128, steps=96)
                probe = probes[index]
                require(isinstance(probe, dict), "invalid perception probe")
                _same(probe.get("seed"), seed, "probe.seed")
                expected_probe = _probe(long_run)
                require(set(probe) == set(expected_probe) | {"seed", "guard_wall_ms"}, "probe fields mismatch")
                for key, value in expected_probe.items():
                    _same(probe[key], value, "perception probe." + key)
                require(type(probe["guard_wall_ms"]) in {int, float} and math.isfinite(probe["guard_wall_ms"])
                        and probe["guard_wall_ms"] >= 0, "invalid probe timing metadata")
        require(next(records, None) is None, "extra runtime calls after planned sweep")
    _same(examples, expected_examples, "examples")
    integrity = all(probe["eligible"] and probe["certified"] and probe["input_reconstruction_equal"]
                    and probe["model_projection_reconstruction_equal"] for probe in probes)
    expected_summary = {
        "checks": dict(totals), "policy_variants": {name: dict(value) for name, value in variant_totals.items()},
        "actual_replay_calls": call, "distinct_observed_domain_trajectories": len(trajectories),
        "base_generator_domain_support_upper_bound": 30,
        "whole_seed_failure_bound": one_sided_binomial_bounds(len(seeds) - totals["all_checks_passed_by_seed"], len(seeds)),
        "perception_probe_cases": len(probes), "perception_integrity_status": "PASS" if integrity else "FAIL",
        "perception_probe_full_bytes": sum(probe["full_context_bytes"] for probe in probes),
        "perception_probe_selected_bytes": sum(probe["context_bytes"] for probe in probes),
        "perception_probe_predicted_events": sum(probe["predictor"]["predictions"] for probe in probes),
        "perception_probe_omitted_events": sum(probe["omitted_event_count"] for probe in probes),
        "status": "PASS" if totals["all_checks_passed_by_seed"] == len(seeds) and integrity else "FAIL",
    }
    for key, value in expected_summary.items():
        _same(summary.get(key), value, "summary." + key)
    _same(call, len(seeds) * 24 + min(24, len(seeds)), "planned call count")
    outside_scope = sorted(path.name for path in directory.iterdir()
                           if path.name not in manifest and path.name != "manifest.json")
    return {"status": "PASS", "recorded_experiment_status": summary["status"], "seeds_verified": len(seeds),
            "runtime_calls_verified": call, "manifest_files_verified": len(manifest),
            "perception_probes_recomputed": len(probes), "outside_manifest_scope": outside_scope,
            "scope": "artifact consistency and recomputation; no engine replay, transport or host attestation"}


def verify_artifacts(directory):
    try:
        return _verify(directory)
    except (OSError, EOFError, ValueError, TypeError, KeyError, IndexError, AttributeError,
            RecursionError, OverflowError, zlib.error) as error:
        return {"status": "FAIL", "error": str(error)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifacts", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.output is not None and args.output.resolve().is_relative_to(args.artifacts.resolve()):
        result = {"status": "FAIL", "error": "verification output must be outside the artifact directory"}
    else:
        result = verify_artifacts(args.artifacts)
        if args.output is not None:
            try:
                with args.output.open("x", encoding="utf-8") as stream:
                    json.dump(result, stream, sort_keys=True)
                    stream.write("\n")
            except OSError as error:
                result = {"status": "FAIL", "error": "cannot create verification output: " + str(error)}
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
