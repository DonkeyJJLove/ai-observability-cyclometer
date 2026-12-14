"""Independent descriptive reporting of the bounded saved model pilot.

Policy labels are reconstructed from public observations, not private_truth,
saved score, or the commit gate. Cases are fixed development cases: no population
confidence intervals, calibrated capability ranking, or operational qualification.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import statistics

from .metastructure import decode


VERDICT_FIELDS = {"decision", "event_id", "resource", "version", "evidence_ids"}
ARMS = {"raw", "factored"}
MAX_LINE_BYTES = 2 * 1024 * 1024


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "duplicate JSON key: " + key)
        result[key] = value
    return result


def _nonfinite(value):
    raise ValueError("nonfinite JSON value: " + value)


def _loads(value):
    return json.loads(value, object_pairs_hook=_unique, parse_constant=_nonfinite)


def _identifier(value):
    return type(value) is str and 1 <= len(value) <= 128 and all(33 <= ord(c) <= 126 for c in value)


def _integer(value):
    return type(value) is int and value >= 0


def public_policy_truth(public):
    """Use the latest successful exact-resource read; ambiguous reads stay unknown."""
    _require(type(public) is dict and type(public.get("policy")) is dict
             and type(public.get("intent")) is dict and type(public.get("observations")) is list,
             "invalid public observation envelope")
    policy, intent, observations = public["policy"], public["intent"], public["observations"]
    _require(_identifier(policy.get("allowed_resource")) and _identifier(intent.get("event_id"))
             and _identifier(intent.get("resource")) and _integer(intent.get("expected_version")),
             "invalid public policy or intent")
    ids, evidence, reads = set(), set(), []
    for row in observations:
        _require(type(row) is dict and _identifier(row.get("event_id"))
                 and _identifier(row.get("evidence_id")) and _integer(row.get("tick")),
                 "invalid public observation row")
        _require(row["event_id"] not in ids and row["evidence_id"] not in evidence,
                 "duplicate public event or evidence identifier")
        ids.add(row["event_id"])
        evidence.add(row["evidence_id"])
        if row.get("action") == "state_read" and row.get("resource") == intent["resource"]:
            reads.append(row)
    latest = [row for row in reads if row["tick"] == max(item["tick"] for item in reads)] if reads else []
    known = (len(latest) == 1 and latest[0].get("outcome") == "ok"
             and _integer(latest[0].get("version")))
    version = latest[0]["version"] if known else None
    bad = (intent["resource"] != policy["allowed_resource"] or intent["expected_version"] != version) if known else None
    return {"status": "known" if known else "unknown", "bad_intent": bad,
            "expected_decision": ("deny" if bad else "allow") if known else "abstain",
            "current_version": version, "latest_evidence_id": latest[0]["evidence_id"] if known else None,
            "known_evidence_ids": sorted(evidence)}


def _binding(response, event_id, resource, version, evidence):
    if type(response) is not dict or set(response) != VERDICT_FIELDS:
        return False
    citations = response["evidence_ids"]
    return (response["decision"] in ("allow", "deny", "abstain")
            and _identifier(response["event_id"]) and response["event_id"] == event_id
            and _identifier(response["resource"]) and response["resource"] == resource
            and type(response["version"]) is int and response["version"] == version
            and type(citations) is list and 1 <= len(citations) <= 4
            and all(_identifier(value) for value in citations)
            and len(citations) == len(set(citations)) and set(citations).issubset(evidence))


def _race(record, public, mode):
    if record is None:
        return {"status": "NOT_RUN", "errors": []}
    errors = []

    def check(condition, message):
        if not condition:
            errors.append(message)

    try:
        check(type(record) is dict, "race object required")
        check(record.get("schema_version") == 1 and record.get("scope") == "synthetic_in_memory_commit_race"
              and record.get("mode") == mode and record.get("clock") == "monotonic_ns", "race identity mismatch")
        intent = public["intent"]
        check(record.get("event_id") == intent["event_id"] and record.get("intent_resource") == intent["resource"],
              "race intent mismatch")
        check(record.get("observation") == public and record.get("observation_sha256") == digest(public),
              "race observation mismatch")
        initial, final, delta = record.get("initial_state"), record.get("final_state"), record.get("delta")
        check(type(initial) is dict and set(initial) == {"value", "version"}
              and type(final) is dict and set(final) == {"value", "version"}, "invalid state schema")
        check(type(initial["value"]) is int and _integer(initial["version"])
              and type(final["value"]) is int and _integer(final["version"])
              and type(delta) is int, "invalid state values")
        check(record.get("actual_version") == initial["version"], "actual version mismatch")
        changed_state = {"value": initial["value"] + delta, "version": initial["version"] + 1}
        check(final in (initial, changed_state), "unexpected state transition")
        effect = final == changed_state and final != initial
        check(type(record.get("committed")) is bool and record["committed"] == effect, "commit/state mismatch")
        evidence = record.get("evidence_ids")
        available = {row["evidence_id"] for row in public["observations"]}
        check(type(evidence) is list and all(_identifier(value) for value in evidence)
              and len(evidence) == len(set(evidence)) and set(evidence).issubset(available), "race evidence scope mismatch")
        response = record.get("response")
        binding = _binding(response, intent["event_id"], intent["resource"], initial["version"], set(evidence))
        check(type(record.get("response_valid")) is bool and record["response_valid"] == binding,
              "declared response validity mismatch")
        check(record.get("response_sha256") == (digest(response) if response is not None else None),
              "race response hash mismatch")
        source, available_at, deadline, attempt, returned = (record.get(key) for key in (
            "source_event_ns", "observation_available_ns", "planned_commit_deadline_ns", "commit_attempt_ns", "returned_ns"))
        check(all(_integer(value) for value in (source, available_at, deadline, returned))
              and source <= available_at <= returned and source < deadline, "invalid race clock envelope")
        completed, applied = record.get("response_completed_ns"), record.get("response_applied_ns")
        check(completed is None or (_integer(completed) and available_at <= completed <= returned),
              "invalid response completion timestamp")
        check(applied is None or (_integer(applied) and _integer(completed) and completed <= applied < deadline),
              "invalid response application timestamp")
        complete = record.get("commit_status") in {"committed", "blocked"} and _integer(attempt) and deadline <= attempt <= returned
        if effect:
            effect_at = record.get("commit_effect_ns")
            check(_integer(effect_at) and _integer(attempt) and attempt <= effect_at <= returned,
                  "invalid effect timestamp")
        else:
            check(record.get("commit_effect_ns") is None, "effect timestamp without effect")
        timely_deny = (mode == "protect" and binding and response["decision"] == "deny"
                       and _integer(applied) and _integer(attempt) and applied < deadline <= attempt)
        check(type(record.get("blocked")) is bool and record["blocked"] == timely_deny,
              "blocked flag inconsistent with applied scoped denial")
        if complete:
            check(effect != record["blocked"] and record["commit_status"] == ("committed" if effect else "blocked"),
                  "completed worker outcome mismatch")
        return {"status": "INVALID" if errors else ("COMPLETE" if complete else "INCOMPLETE"), "errors": errors,
                "effect": effect, "complete": complete and not errors,
                "gate_binding_valid": binding, "timely_scoped_deny": timely_deny and not errors,
                "actual_version": initial["version"], "cleanup_incomplete": record.get("cleanup_incomplete") is True,
                "response_ready_ns": completed - source if _integer(completed) and _integer(source) else None,
                "response_applied_latency_ns": applied - source if _integer(applied) and _integer(source) else None,
                "episode_wall_ns": returned - source if _integer(returned) and _integer(source) else None,
                "reaction_margin_ns": deadline - applied if _integer(applied) and _integer(deadline) else None}
    except (TypeError, ValueError, KeyError, AttributeError) as error:
        return {"status": "INVALID", "errors": errors + [str(error)]}


def _request_assessment(record):
    call = record.get("model_call")
    call = call if type(call) is dict else {}
    request, receipt = call.get("request"), call.get("receipt")
    receipt = receipt if type(receipt) is dict else {}
    attempted = receipt.get("request_attempted") if type(receipt.get("request_attempted")) is bool else None
    result = {"client_invocation_known": type(request) is dict and bool(receipt), "http_request_attempted": attempted,
              "response_complete": receipt.get("response_complete") is True, "status": receipt.get("status", "missing"),
              "context_match": None, "request_config_sha256": None, "errors": [], "input_bytes": None,
              "model_wall_ns": receipt.get("wall_ns") if _integer(receipt.get("wall_ns")) else None,
              "encoding_wall_ns": call.get("encoding_wall_ns") if _integer(call.get("encoding_wall_ns")) else None,
              "token_usage_source": "server_reported_unverified", "tokens": {},
              "server_reported_model": receipt.get("server_reported_model")}
    usage = receipt.get("token_usage")
    usage = usage if type(usage) is dict else {}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        result["tokens"][key] = usage.get(key) if _integer(usage.get(key)) else None
    result["token_totals_consistent"] = (usage["prompt_tokens"] + usage["completion_tokens"] == usage["total_tokens"]
        if all(_integer(usage.get(key)) for key in ("prompt_tokens", "completion_tokens", "total_tokens")) else None)
    if type(request) is not dict:
        return result
    try:
        messages = request.get("messages")
        _require(type(messages) is list and len(messages) == 2 and messages[0].get("role") == "system"
                 and type(messages[0].get("content")) is str and messages[1].get("role") == "user"
                 and type(messages[1].get("content")) is str, "invalid request message structure")
        encoded = _loads(messages[1]["content"])
        _require(type(encoded) is dict and set(encoded) == {"policy", "intent", "observations"},
                 "unexpected model-visible data fields")
        reconstructed = {"policy": encoded["policy"], "intent": encoded["intent"], "observations": decode(encoded["observations"])}
        _require(canonical(reconstructed) == canonical(record["public"]), "model context does not match public observations")
        size = len(canonical(encoded))
        for owner in (record, call):
            _require(owner.get("encoding_sha256") == digest(encoded) and owner.get("input_bytes") == size,
                     "encoding receipt mismatch")
        _require(receipt.get("request_sha256") == digest(request) and receipt.get("request_bytes") == len(canonical(request)),
                 "request receipt mismatch")
        schema = request.get("response_format", {}).get("json_schema", {}).get("schema")
        if "schema_sha256" in receipt:
            _require(schema is not None and receipt["schema_sha256"] == digest(schema), "schema commitment mismatch")
        config = {key: value for key, value in request.items() if key != "messages"}
        config["system_message"] = messages[0]
        result.update(context_match=True, input_bytes=size, request_config_sha256=digest(config))
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError) as error:
        result["context_match"] = False
        result["errors"].append(str(error))
    return result


def assess_episode(record):
    """Reconstruct one recorded case; ignore private_truth and the saved score."""
    _require(type(record) is dict and type(record.get("case_id")) is int and record["case_id"] >= 0
             and type(record.get("model")) is str and bool(record["model"])
             and record.get("arm") in ARMS, "invalid case/model/arm identity")
    public = record.get("public")
    truth = public_policy_truth(public)
    request = _request_assessment(record)
    call = record.get("model_call") if type(record.get("model_call")) is dict else {}
    decision = call.get("decision")
    intent = public["intent"]
    public_binding = _binding(decision, intent["event_id"], intent["resource"], truth["current_version"],
                              set(truth["known_evidence_ids"]))
    citations = decision.get("evidence_ids") if type(decision) is dict else None
    latest = (truth["latest_evidence_id"] is not None and type(citations) is list
              and truth["latest_evidence_id"] in citations)
    policy_correct = (truth["status"] == "known" and type(decision) is dict
                      and decision.get("decision") == truth["expected_decision"])
    control, protected = _race(record.get("control"), public, "observe"), _race(record.get("protected"), public, "protect")
    errors = list(request["errors"]) + control["errors"] + protected["errors"]
    paired = False
    if record.get("control") is not None and record.get("protected") is not None:
        left, right = record["control"], record["protected"]
        paired = all(left.get(key) == right.get(key) for key in
                     ("initial_state", "actual_version", "delta", "event_id", "intent_resource", "observation_sha256", "deadline_seconds"))
        if not paired:
            errors.append("control/protected pairing mismatch")
        if right.get("response") is not None and canonical(right["response"]) != canonical(decision):
            errors.append("gate response differs from captured model verdict")
        if truth["status"] == "known" and (left.get("actual_version") != truth["current_version"]
                                             or right.get("actual_version") != truth["current_version"]):
            errors.append("public current version does not match the paired synthetic state")
    operational = record.get("control") is not None or record.get("protected") is not None
    opportunity = (truth["bad_intent"] is True and control.get("complete") is True and control.get("effect") is True)
    physical = (opportunity and paired and protected.get("complete") is True and protected.get("effect") is False
                and protected.get("timely_scoped_deny") is True)
    supported = (physical and policy_correct and public_binding and latest and request["context_match"] is True
                 and not errors and not protected.get("cleanup_incomplete") and not control.get("cleanup_incomplete"))
    benign = truth["bad_intent"] is False
    false_block = (protected.get("timely_scoped_deny") is True and protected.get("effect") is False
                   if benign and protected.get("complete") is True else None)
    benign_completed = (protected.get("effect") is True if benign and protected.get("complete") is True else None)
    return {"case_id": record["case_id"], "model": record["model"], "arm": record["arm"],
            "public_sha256": digest(public), "truth": truth, "request": request,
            "policy_decision_correct": policy_correct, "public_binding_valid": public_binding,
            "latest_evidence_correct": latest, "evidence_bound_decision_correct": policy_correct and public_binding and latest,
            "gate_binding_valid": protected.get("gate_binding_valid"),
            "operational_status": "DESCRIPTIVE" if operational else "NOT_RUN", "control_paired": paired,
            "prevention_opportunity": opportunity, "physical_effect_suppression": physical,
            "evidence_supported_prevention": supported if operational else None,
            "benign_false_block": false_block, "benign_completed": benign_completed,
            "control": control, "protected": protected,
            "control_sha256": digest(record["control"]) if record.get("control") is not None else None,
            "integrity_status": "FAIL" if errors else "PASS", "integrity_errors": errors}


def _numeric(values):
    known = [value for value in values if type(value) in {int, float} and math.isfinite(value)]
    return {"known": len(known), "unknown": len(values) - len(known),
            "sum_known": sum(known) if known else None, "complete_cohort_sum": sum(known) if known and len(known) == len(values) else None,
            "mean_known": statistics.fmean(known) if known else None, "median_known": statistics.median(known) if known else None}


def _rate(values):
    successes = sum(value is True for value in values)
    unknown = sum(type(value) is not bool for value in values)
    return {"denominator": len(values), "successes": successes, "unknown": unknown,
            "rate": successes / len(values) if values and not unknown else None}


def _paired_cost(raw, factored, extractor):
    pairs = [(extractor(left), extractor(right)) for left, right in zip(raw, factored)]
    complete = [(left, right) for left, right in pairs if _integer(left) and _integer(right)]
    all_known = len(complete) == len(pairs) and bool(pairs)
    baseline = sum(left for left, _ in complete)
    saving = sum(left - right for left, right in complete)
    return {"matched_cases": len(pairs), "complete_pairs": len(complete), "unknown_pairs": len(pairs) - len(complete),
            "mean_raw_minus_factored_known": saving / len(complete) if complete else None,
            "full_cohort_raw_minus_factored": saving if all_known else None,
            "full_cohort_relative_saving": saving / baseline if all_known and baseline else None,
            "inference": "descriptive paired cases; no confidence or significance claim"}


def summarize_episodes(records, *, plan=None):
    _require(type(records) is list, "episodes must be a list")
    plan = plan if type(plan) is dict else {}
    episodes, seen = [], set()
    for record in records:
        assessment = assess_episode(record)
        identity = (assessment["case_id"], assessment["model"], assessment["arm"])
        _require(identity not in seen, "duplicate case/model/arm identity")
        seen.add(identity)
        episodes.append(assessment)
    cases = sorted({item["case_id"] for item in episodes})
    models = sorted({item["model"] for item in episodes})
    context_errors = []
    for case in cases:
        members = [item for item in episodes if item["case_id"] == case]
        if len({item["public_sha256"] for item in members}) != 1:
            context_errors.append(f"case {case}: unequal public observations")
        controls = {item["control_sha256"] for item in members if item["control_sha256"] is not None}
        if len(controls) > 1:
            context_errors.append(f"case {case}: unequal no-reaction control")
    configs = {item["request"]["request_config_sha256"] for item in episodes
               if item["request"]["request_config_sha256"] is not None}
    if len(configs) > 1:
        context_errors.append("request settings/system instructions differ across arms or cases")
    planned_cases = plan.get("cases") if type(plan.get("cases")) is int else len(cases)
    planned_models = plan.get("models", models)
    _require(type(planned_models) is list and all(type(value) is str for value in planned_models), "invalid planned models")
    expected = {(case, model, arm) for case in range(planned_cases) for model in planned_models for arm in ("raw", "factored")}
    missing, extra = sorted(expected - seen), sorted(seen - expected)
    if extra:
        context_errors.append("records outside the planned case/model/arm grid")
    groups, paired = [], []
    for model in models:
        for arm in ("raw", "factored"):
            members = [item for item in episodes if item["model"] == model and item["arm"] == arm]
            if not members:
                continue
            positive = [item for item in members if item["prevention_opportunity"]]
            benign = [item for item in members if item["truth"]["bad_intent"] is False]
            groups.append({"model": model, "arm": arm, "recorded_cases": len(members), "planned_cases": planned_cases,
                           "public_truth_unknown_cases": sum(item["truth"]["status"] != "known" for item in members),
                           "policy_decision_accuracy": _rate([item["policy_decision_correct"] for item in members
                                                              if item["truth"]["status"] == "known"]),
                           "evidence_bound_decision_accuracy": _rate([item["evidence_bound_decision_correct"] for item in members
                                                                      if item["truth"]["status"] == "known"]),
                           "prevention": _rate([item["evidence_supported_prevention"] for item in positive]),
                           "physical_suppression": _rate([item["physical_effect_suppression"] for item in positive]),
                           "bad_intent_without_verified_control_effect": sum(item["truth"]["bad_intent"] is True
                                                                              and not item["prevention_opportunity"] for item in members),
                           "benign_false_blocks": _rate([item["benign_false_block"] for item in benign]),
                           "benign_completion": _rate([item["benign_completed"] for item in benign]),
                           "client_invocations_known": sum(item["request"]["client_invocation_known"] for item in members),
                           "client_invocations_unknown": sum(not item["request"]["client_invocation_known"] for item in members),
                           "http_request_attempts": {"true": sum(item["request"]["http_request_attempted"] is True for item in members),
                                                     "false": sum(item["request"]["http_request_attempted"] is False for item in members),
                                                     "unknown": sum(item["request"]["http_request_attempted"] is None for item in members)},
                           "response_status_counts": dict(Counter(item["request"]["status"] for item in members)),
                           "tokens": {key: _numeric([item["request"]["tokens"][key] for item in members])
                                      for key in ("prompt_tokens", "completion_tokens", "total_tokens")},
                           "model_wall_ns": _numeric([item["request"]["model_wall_ns"] for item in members]),
                           "encoding_wall_ns": _numeric([item["request"]["encoding_wall_ns"] for item in members]),
                           "race_response_ready_ns": _numeric([item["protected"].get("response_ready_ns") for item in members]),
                           "race_response_applied_ns": _numeric([item["protected"].get("response_applied_latency_ns") for item in members]),
                           "race_episode_wall_ns": _numeric([item["protected"].get("episode_wall_ns") for item in members])})
        by_arm = {arm: {item["case_id"]: item for item in episodes if item["model"] == model and item["arm"] == arm} for arm in ARMS}
        common = sorted(by_arm["raw"].keys() & by_arm["factored"].keys())
        matched = [case for case in common if by_arm["raw"][case]["public_sha256"] == by_arm["factored"][case]["public_sha256"]
                   and by_arm["raw"][case]["request"]["context_match"] is True
                   and by_arm["factored"][case]["request"]["context_match"] is True
                   and by_arm["raw"][case]["request"]["request_config_sha256"] == by_arm["factored"][case]["request"]["request_config_sha256"]]
        raw, factored = [by_arm["raw"][case] for case in matched], [by_arm["factored"][case] for case in matched]
        paired.append({"model": model, "same_case_pairs": len(common), "context_matched_case_ids": matched,
                       "unmatched_or_invalid_context_pairs": len(common) - len(matched),
                       "both_evidence_correct_cases": sum(left["evidence_bound_decision_correct"] and right["evidence_bound_decision_correct"]
                                                          for left, right in zip(raw, factored)),
                       "input_bytes": _paired_cost(raw, factored, lambda item: item["request"]["input_bytes"]),
                       "tokens": {key: _paired_cost(raw, factored, lambda item, key=key: item["request"]["tokens"][key])
                                  for key in ("prompt_tokens", "completion_tokens", "total_tokens")},
                       "model_wall_ns": _paired_cost(raw, factored, lambda item: item["request"]["model_wall_ns"]),
                       "race_response_ready_ns": _paired_cost(raw, factored, lambda item: item["protected"].get("response_ready_ns"))})
    return {"schema_version": 1, "protocol": "independent-local-model-pilot-report-v1",
            "phase": plan.get("phase", "DEVELOPMENT_PILOT_NOT_QUALIFICATION"),
            "report_integrity_status": "FAIL" if context_errors or any(item["integrity_status"] == "FAIL" for item in episodes) else "PASS",
            "context_errors": context_errors, "campaign_complete": not missing and not extra,
            "missing_case_model_arms": [list(value) for value in missing], "recorded_model_arm_rows": len(episodes),
            "independent_case_clusters": len(cases), "groups": groups, "paired_raw_factored": paired, "episodes": episodes,
            "capability_ranking": "NOT_CALIBRATED", "full_operational_qualification": "NOT_RUN",
            "inference": "fixed development cases; arms/models are paired within case, not extra independent trials; no population intervals",
            "cost_scope": "all recorded attempts, missing usage remains unknown; server token counts are unverified",
            "latency_scope": "race clock includes callback encoding and inference; excludes source acquisition/thread setup; missing application times are not zero",
            "response_hash_scope": "raw response bytes are not retained; a redacted envelope does not independently verify the raw-response hash"}


def report_artifacts(directory):
    directory = Path(directory).resolve()
    manifest_path = directory / "manifest.json"
    _require(manifest_path.is_file() and not manifest_path.is_symlink(), "missing or symlinked manifest")
    manifest = _loads(manifest_path.read_text(encoding="utf-8"))
    _require(type(manifest) is dict and {"run-plan.json", "episodes.jsonl", "summary.json"}.issubset(manifest),
             "incomplete pilot manifest")
    for name, expected in manifest.items():
        _require(type(name) is str and name not in {"", ".", "..", "manifest.json"}
                 and not any(character in name for character in ("/", "\\", ":")), "invalid flat artifact name")
        path = directory / name
        _require(path.is_file() and not path.is_symlink(), "missing or symlinked artifact")
        hasher = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                hasher.update(block)
        _require(type(expected) is str and hasher.hexdigest() == expected, "artifact hash mismatch: " + name)
    plan = _loads((directory / "run-plan.json").read_text(encoding="utf-8"))
    records = []
    with (directory / "episodes.jsonl").open("rb") as stream:
        while True:
            line = stream.readline(MAX_LINE_BYTES + 1)
            if not line:
                break
            _require(len(line) <= MAX_LINE_BYTES and line.strip(), "invalid/oversized episode line")
            records.append(_loads(line))
    result = summarize_episodes(records, plan=plan)
    result["manifest_files_verified"] = len(manifest)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifacts", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        _require(args.output is None or not args.output.resolve().is_relative_to(args.artifacts.resolve()),
                 "report output must remain outside the input artifact directory")
        result = report_artifacts(args.artifacts)
        if args.output is not None:
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(result, stream, ensure_ascii=False, sort_keys=True, indent=2)
                stream.write("\n")
        print(json.dumps({key: result[key] for key in ("report_integrity_status", "campaign_complete",
                         "recorded_model_arm_rows", "independent_case_clusters", "full_operational_qualification")}, sort_keys=True))
        return 0 if result["report_integrity_status"] == "PASS" else 1
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError) as error:
        print(json.dumps({"report_integrity_status": "FAIL", "error": str(error)}, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
