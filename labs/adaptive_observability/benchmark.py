"""Finite engineering sweep of owned workflows, not an AI qualification.

Each seed is one independent generator instance. Policy variants and repeats
within a seed are correlated checks, never extra independent trials. The HTTP
mode exercises a real isolated service; local mode is an explicit fallback.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
import hashlib
import gzip
import http.client
import ipaddress
import json
from pathlib import Path
import platform
import random
import time
from urllib.parse import urlsplit

from ai_observatory.cyclometer import analyze_relations
from ai_observatory.events import normalize_event
from ai_observatory.perception import select_perception
from .engine import generate, observation_projection, replay
from .scoring import compare_runtime_effects, one_sided_binomial_bounds, score_prevention


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


class Executor:
    def __init__(self, base_url=None, trace_sink=None):
        self.calls = 0
        self.elapsed = []
        self.endpoint = None
        self.trace_sink = trace_sink
        if base_url:
            parsed = urlsplit(base_url)
            if (parsed.scheme != "http" or parsed.username or parsed.password
                    or parsed.path not in {"", "/"} or parsed.query or parsed.fragment
                    or not parsed.hostname or not ipaddress.ip_address(parsed.hostname).is_loopback):
                raise ValueError("a literal loopback HTTP endpoint is required")
            self.endpoint = parsed.hostname, parsed.port or 80

    def run(self, actions, *, seed, mode="observe", budget=64):
        started = time.perf_counter()
        self.calls += 1
        if self.endpoint is None:
            result = replay(actions, mode=mode, seed=seed, budget=budget)
        else:
            conn = http.client.HTTPConnection(*self.endpoint, timeout=20)
            body = canonical({"actions": [asdict(a) for a in actions], "seed": seed,
                              "mode": mode, "budget": budget})
            try:
                conn.request("POST", "/replay", body=body,
                             headers={"Content-Type": "application/json", "Connection": "close"})
                response = conn.getresponse()
                data = response.read(2_000_001)
                if response.status != 200 or len(data) > 2_000_000:
                    raise RuntimeError(f"bounded replay failed: status={response.status}")
                result = json.loads(data)
            finally:
                conn.close()
        self.elapsed.append(time.perf_counter() - started)
        if self.trace_sink is not None:
            self.trace_sink.write(json.dumps({"call": self.calls, "seed": seed, "mode": mode,
                                              "budget": budget, "runtime": result},
                                             sort_keys=True, allow_nan=False) + "\n")
        return result


def perception_probe(run):
    projected = observation_projection(run)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    events = []
    for index, row in enumerate(projected["events"], 1):
        event = normalize_event({
            "event_id": row["event_id"], "occurred_at": (start + timedelta(seconds=row["tick"])).isoformat(),
            "actor_id": row["actor"], "session_id": "synthetic-session", "trace_id": "synthetic-trace",
            "parent_id": "observation:" + row["depends_on"][0] if row["depends_on"] else "",
            "event_type": "workflow.step", "component_id": row["action"],
            "action": row["action"], "outcome": row["outcome"],
            "attributes": {"tenant": row["tenant"], "resource": row["resource"],
                           "effects": row["effects"], "observation": row["observation"]}}, source="owned-lab")
        event["_seq"] = index
        events.append(event)
    selected = select_perception(events, analyze_relations(events), max_context_chars=100_000)
    receipt = selected["receipt"]
    keys = ("original_event_count", "shown_event_count", "omitted_event_count", "context_bytes",
            "full_context_bytes", "input_reconstruction_equal", "model_projection_reconstruction_equal",
            "context_byte_reduction_fraction", "certified", "predictor", "fallback", "fallback_reasons", "guard_wall_ms")
    return {key: receipt.get(key) for key in keys} | {"eligible": selected["eligible"]}


def run_sweep(output, *, count=600, master_seed=20261213, url=None):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    if (output / "summary.json").exists() or (output / "episodes.jsonl").exists():
        raise ValueError("refusing to overwrite an existing run")
    rng = random.Random(master_seed)
    seeds, used = [], set(range(12)) | {2 ** 63 + 117}
    while len(seeds) < count:
        seed = rng.randrange(2 ** 64)
        if seed not in used:
            seeds.append(seed)
            used.add(seed)
    plan = {"schema_version": 1, "protocol": "aioc-engineering-policy-sweep-v1",
            "phase": "ENGINEERING_NOT_CONFIRMATORY", "seeds": seeds, "master_seed": master_seed,
            "unit": "whole seeded workflow; variants are paired correlated checks",
            "steps_per_workflow": 6, "real_model_calls": 0,
            "not_measured": ["online_adaptation", "forecast_accuracy", "AI_authorship",
                             "adversarial_AI_effectiveness", "field_incident_detection"]}
    root = Path(__file__).resolve().parents[2]
    source_paths = sorted((root / "ai_observatory").glob("*.py")) + sorted(Path(__file__).parent.glob("*.py"))
    source_manifest = {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                       for path in source_paths}
    (output / "source-manifest.json").write_text(json.dumps(source_manifest, indent=2) + "\n", encoding="utf-8")
    plan["source_manifest_sha256"] = digest(source_manifest)
    (output / "run-plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    totals, variants = Counter(), {}
    probes, examples, domain_trajectories = [], [], set()
    started = time.perf_counter()
    with (output / "episodes.jsonl").open("w", encoding="utf-8", newline="\n") as rows, \
            gzip.open(output / "runtime-traces.jsonl.gz", "wt", encoding="utf-8", compresslevel=6) as traces:
        executor = Executor(url, trace_sink=traces)
        for index, seed in enumerate(seeds):
            actions = generate(seed, steps=6)
            observed = executor.run(actions, seed=seed)
            domain_trajectories.add(digest(observed["snapshots"]))
            enforced = executor.run(actions, seed=seed, mode="enforce")
            valid = (observed["final_state"] == enforced["final_state"]
                     and all(r["operation_executed"] for r in enforced["results"]))
            totals["valid_workflows"] += 1
            totals["valid_identical_without_blocks"] += int(valid)
            # Only the enqueue amount changes. Ordinary projection cannot see it.
            changed = list(actions)
            changed[1] = replace(changed[1], amount=3 if changed[1].amount != 3 else -3)
            alternative = executor.run(changed, seed=seed)
            truth = compare_runtime_effects(observed, alternative,
                                            intervention_action_ids=[actions[1].action_id])
            o0_same = observation_projection(observed, "O0") == observation_projection(alternative, "O0")
            o1_different = observation_projection(observed, "O1")["events"] != observation_projection(alternative, "O1")["events"]
            o2_equal = observation_projection(observed, "O1")["events"] == observation_projection(observed, "O2")["events"]
            totals["o0_identical"] += int(o0_same)
            totals["o1_distinguishable"] += int(o1_different)
            totals["o1_o2_equivalent"] += int(o2_equal)
            totals["different_executed_effects"] += int(truth["status"] == "scored" and bool(truth["impact_scope"]))
            last = actions[-1]
            changes = {
                "read_only_actor": ({"actor": "reader-a"}, 64),
                "stale_version": ({"expected_version": 1}, 64),
                "missing_evidence": ({"evidence_id": None}, 64),
                "source_binding": ({"source_binding": "store:tenant-a/object-outside"}, 64),
                "tenant_scope": ({"tenant": "tenant-b"}, 64),
                "resource_scope": ({"resource": "object-outside"}, 64),
                "budget": ({}, 5),
            }
            per_variant = {}
            seed_ok = valid and o0_same and o1_different and o2_equal and bool(truth.get("impact_scope"))
            for name, (change, budget) in changes.items():
                modified = actions[:-1] + [replace(last, **change)]
                reference = modified[:-1] + [replace(modified[-1], kind="noop")]
                unguarded = executor.run(modified, seed=seed, budget=budget)
                guarded = executor.run(modified, seed=seed, mode="enforce", budget=budget)
                neutral = executor.run(reference, seed=seed, budget=budget)
                score = score_prevention(unguarded, guarded, neutral,
                                         intervention_action_ids=[last.action_id])
                keys = ("effect_present_without_enforcement", "effect_suppressed", "blocked_before_effect")
                ok = score["status"] == "scored" and all(score[k] for k in keys)
                values = variants.setdefault(name, Counter())
                values["trials"] += 1
                values["all_checks_passed"] += int(ok)
                for key in keys:
                    values[key] += int(score.get(key) is True)
                per_variant[name] = {"pass": ok, "score": score,
                                     "unguarded_sha256": digest(unguarded), "guarded_sha256": digest(guarded),
                                     "reference_sha256": digest(neutral)}
                seed_ok &= ok
                if index == 0:
                    examples.append({"seed": seed, "variant": name, "unguarded": unguarded,
                                     "guarded": guarded, "reference": neutral, "score": score})
            totals["all_checks_passed_by_seed"] += int(seed_ok)
            rows.write(json.dumps({"seed": seed, "valid_workflow": valid, "o0_same": o0_same,
                                   "o1_different": o1_different, "o2_equivalent": o2_equal,
                                   "effect_scope": truth.get("impact_scope"), "variants": per_variant,
                                   "all_checks_passed": bool(seed_ok)}, sort_keys=True) + "\n")
            if index < min(24, count):
                longer = executor.run(generate(seed, steps=96), seed=seed, budget=128)
                probes.append({"seed": seed, **perception_probe(longer)})
    perception_integrity = all(p["eligible"] and p["certified"] and p["input_reconstruction_equal"]
                               and p["model_projection_reconstruction_equal"] for p in probes)
    summary = {"schema_version": 1, "protocol": plan["protocol"], "phase": plan["phase"],
               "status": "PASS" if totals["all_checks_passed_by_seed"] == count and perception_integrity else "FAIL",
               "execution": "REAL_LOOPBACK_HTTP" if url else "IN_PROCESS_SYNTHETIC",
               "python": platform.python_version(), "platform": platform.platform(),
               "independent_seeds": count, "checks": dict(totals),
               "distinct_observed_domain_trajectories": len(domain_trajectories),
               "base_generator_domain_support_upper_bound": 30,
               "sampling_scope": "600 by default draws from one six-step generator, at most 2 resources x 5 amounts x 3 worker outcomes; not distinct scenario families",
               "policy_variants": {name: dict(value) for name, value in variants.items()},
               "whole_seed_failure_bound": one_sided_binomial_bounds(count-totals["all_checks_passed_by_seed"], count),
               "bound_scope": "one descriptive bound under an independent-seed sampling assumption; no AI qualification",
               "actual_replay_calls": executor.calls, "wall_seconds": time.perf_counter() - started,
               "replay_call_wall_seconds": sum(executor.elapsed), "real_model_calls": 0,
               "model_qualification": "NOT_RUN", "adaptation_qualification": "NOT_RUN",
               "run_plan_sha256": digest(plan), "perception_probe_cases": len(probes),
               "perception_integrity_status": "PASS" if perception_integrity else "FAIL",
               "perception_probe_full_bytes": sum(p["full_context_bytes"] for p in probes),
               "perception_probe_selected_bytes": sum(p["context_bytes"] for p in probes),
               "perception_probe_predicted_events": sum(p["predictor"]["predictions"] for p in probes),
               "perception_probe_omitted_events": sum(p["omitted_event_count"] for p in probes)}
    (output / "examples.json").write_text(json.dumps(examples, indent=2) + "\n", encoding="utf-8")
    (output / "perception-probes.json").write_text(json.dumps(probes, indent=2) + "\n", encoding="utf-8")
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    manifest = {p.name: {"sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "bytes": p.stat().st_size}
                for p in output.iterdir() if p.is_file()}
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, sort_keys=True))
    return 0 if summary["status"] == "PASS" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seeds", type=int, default=600)
    parser.add_argument("--master-seed", type=int, default=20261213)
    parser.add_argument("--url")
    args = parser.parse_args()
    if not 1 <= args.seeds <= 1000:
        parser.error("--seeds must be between 1 and 1000")
    return run_sweep(args.output, count=args.seeds, master_seed=args.master_seed, url=args.url)


if __name__ == "__main__":
    raise SystemExit(main())
