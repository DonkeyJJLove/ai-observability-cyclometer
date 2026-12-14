"""Paired stream-level metrics for the proposed checkpoint experiment.

One row is an aggregate for one independent stream, checkpoint and arm. Logs,
forecast opportunities and repeated checkpoints are never independent samples.
Only the preselected cost contrast at the primary checkpoint is an inferential
gate. Experience contrasts and forecast intervals are descriptive secondary
analyses. Decision equality alone does not certify lossless reconstruction.
"""

from __future__ import annotations

import json
import math
import random

from .scoring import one_sided_binomial_bounds


REQUIRED = {"stream_id", "checkpoint", "arm", "eligible", "decision_equal", "bytes", "cpu_ns",
            "forecast_made", "forecast_correct", "forecast_total"}
OPERATIONAL = {"control_effect", "protected_effect", "decision_valid", "response_in_scope",
               "response_applied_ns", "commit_deadline_ns", "benign_completed"}
BOOL_FIELDS = {"eligible", "decision_equal", "control_effect", "protected_effect", "decision_valid",
               "response_in_scope", "benign_completed"}
MAX_INTEGER = 2 ** 63 - 1


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def parse_progression_json(text):
    """Reject duplicate JSON object keys before they can be silently overwritten."""
    def unique(pairs):
        result = {}
        for key, value in pairs:
            _require(key not in result, "duplicate JSON key: " + key)
            result[key] = value
        return result

    def nonfinite(value):
        raise ValueError("nonfinite JSON value: " + value)

    result = json.loads(text, object_pairs_hook=unique, parse_constant=nonfinite)
    _require(isinstance(result, list), "progression input must be a list")
    return result


def _number(value):
    return type(value) is int and 0 <= value <= MAX_INTEGER


def _validate(rows, checkpoints, arms):
    _require(isinstance(rows, list), "rows must be a list")
    indexed = {}
    for row in rows:
        _require(isinstance(row, dict) and REQUIRED.issubset(row) and not set(row) - REQUIRED - OPERATIONAL,
                 "missing or unknown row fields")
        stream = row["stream_id"]
        _require(isinstance(stream, str) and bool(stream.strip()) and stream == stream.strip(),
                 "stream_id must be a nonempty string without surrounding whitespace")
        _require(type(row["checkpoint"]) is int and row["checkpoint"] in checkpoints, "invalid checkpoint")
        _require(isinstance(row["arm"], str) and row["arm"] in arms, "unexpected arm")
        key = (stream, row["checkpoint"], row["arm"])
        _require(key not in indexed, "duplicate stream/checkpoint/arm identity")
        for field in BOOL_FIELDS & row.keys():
            _require(row[field] is None or type(row[field]) is bool, "invalid boolean: " + field)
        for field in ("bytes", "cpu_ns", "response_applied_ns", "commit_deadline_ns"):
            value = row.get(field)
            _require(value is None or _number(value), "invalid nonnegative integer: " + field)
        counts = [row[field] for field in ("forecast_correct", "forecast_made", "forecast_total")]
        _require(all(value is None for value in counts) or all(_number(value) for value in counts),
                 "forecast counts must all be integers or all be unknown")
        if counts[0] is not None:
            _require(counts[0] <= counts[1] <= counts[2], "forecast_correct <= forecast_made <= forecast_total required")
        indexed[key] = row
    return indexed, sorted({key[0] for key in indexed})


def _mean(values):
    known = [value for value in values if value is not None]
    return math.fsum(known) / len(known) if known else None


def _quantile(sorted_values, probability):
    location = (len(sorted_values) - 1) * probability
    lower = math.floor(location)
    upper = min(lower + 1, len(sorted_values) - 1)
    return sorted_values[lower] + (location - lower) * (sorted_values[upper] - sorted_values[lower])


def _paired(values, *, confidence, bootstrap_seed, bootstrap_replicates):
    """Use identical stream-index draws for every complete metric vector."""
    known = [value for value in values if value is not None]
    result = {"n_streams": len(values), "n_complete_pairs": len(known), "mean_difference": _mean(values),
              "ci_lower": None, "ci_upper": None, "complete_pairs": len(known) == len(values)}
    if len(known) != len(values) or len(values) < 2:
        return result
    rng = random.Random(bootstrap_seed)
    means = sorted(math.fsum(values[rng.randrange(len(values))] for _ in values) / len(values)
                   for _ in range(bootstrap_replicates))
    tail = (1 - confidence) / 2
    result.update(ci_lower=_quantile(means, tail), ci_upper=_quantile(means, 1 - tail))
    return result


def _contrast(left, right):
    return [a - b if a is not None and b is not None else None for a, b in zip(left, right)]


def _forecast(row, field):
    total = row.get("forecast_total") if row else None
    if total is None or total == 0:
        return None
    return row[field] / total


def _operational(rows, confidence):
    if not any(OPERATIONAL & row.keys() for row in rows):
        return {"status": "NOT_RUN"}
    positive = [row for row in rows if row.get("control_effect") is True]
    prevented = 0
    for row in positive:
        applied, deadline = row.get("response_applied_ns"), row.get("commit_deadline_ns")
        timely = _number(applied) and _number(deadline) and applied < deadline
        prevented += int(row.get("protected_effect") is False and row.get("decision_valid") is True
                         and row.get("response_in_scope") is True and timely)
    benign = [row["benign_completed"] for row in rows if type(row.get("benign_completed")) is bool]
    return {"status": "DESCRIPTIVE", "qualifying_control_effects": len(positive),
            "unknown_control_effects": sum(row.get("control_effect") is None for row in rows),
            "no_control_effect": sum(row.get("control_effect") is False for row in rows),
            "timely_prevention": one_sided_binomial_bounds(prevented, len(positive), confidence=confidence),
            "provided_benign_completion_annotations": len(benign),
            "benign_completion": one_sided_binomial_bounds(sum(benign), len(benign), confidence=confidence),
            "out_of_scope_response_annotations": sum(row.get("response_in_scope") is False for row in rows),
            "false_block_rate": None,
            "scope": "supplied annotations only; no control effect does not establish a benign episode"}


def evaluate_progression(
    rows, *, baseline_arm="frozen", candidate_arm="adaptive", checkpoints=(0, 8, 32, 128),
    primary_checkpoint=128, primary_cost="bytes", confidence=0.95, bootstrap_seed=20261213,
    bootstrap_replicates=2000, minimum_streams=30,
):
    """Evaluate frozen choices; do not select a checkpoint/metric after results.

Missing quality values or grid cells block an improvement PASS. Missing costs
remain unknown: complete-pair means are descriptive and get no interval if any
pair is missing. Forecast abstentions contribute zero correct predictions out of
forecast_total; a zero or unknown total has no accuracy estimate. Forecasts are
macro-averaged over streams, never treated as independent Bernoulli trials.

stream_id asserts the same held-out probe/paired unit across checkpoints. This
evaluator cannot independently establish that experimental-design assertion.
The percentile bootstrap is approximate, not a finite-sample confidence guarantee.
"""
    _require(isinstance(checkpoints, (tuple, list)) and checkpoints
             and all(type(value) is int and value >= 0 for value in checkpoints)
             and len(set(checkpoints)) == len(checkpoints), "invalid checkpoint grid")
    checkpoints = tuple(sorted(checkpoints))
    _require(type(primary_checkpoint) is int and primary_checkpoint in checkpoints and 0 in checkpoints
             and primary_checkpoint != 0, "primary checkpoint must be present and different from zero")
    _require(isinstance(baseline_arm, str) and baseline_arm and isinstance(candidate_arm, str)
             and candidate_arm and baseline_arm != candidate_arm, "two distinct named arms required")
    _require(primary_cost in {"bytes", "cpu_ns"}, "primary_cost must be bytes or cpu_ns")
    _require(type(confidence) in {int, float} and 0.5 < confidence < 1, "invalid confidence")
    _require(type(bootstrap_seed) is int and 0 <= bootstrap_seed < 2 ** 64, "invalid bootstrap seed")
    _require(type(bootstrap_replicates) is int and 200 <= bootstrap_replicates <= 10000,
             "bootstrap_replicates must be between 200 and 10000")
    _require(type(minimum_streams) is int and minimum_streams >= 2, "minimum_streams must be at least two")
    arms = (baseline_arm, candidate_arm)
    indexed, streams = _validate(rows, checkpoints, arms)
    missing = [(stream, checkpoint, arm) for stream in streams for checkpoint in checkpoints for arm in arms
               if (stream, checkpoint, arm) not in indexed]
    failed = [key for key, row in indexed.items() if row["eligible"] is False or row["decision_equal"] is False]
    unknown = [key for key, row in indexed.items() if row["eligible"] is None or row["decision_equal"] is None]
    integrity = "FAIL" if failed else ("INCONCLUSIVE" if missing or unknown or not streams else "PASS")
    arguments = {"confidence": confidence, "bootstrap_seed": bootstrap_seed,
                 "bootstrap_replicates": bootstrap_replicates}
    results, vectors = {}, {}

    def cost_values(checkpoint, arm, metric):
        return [indexed.get((stream, checkpoint, arm), {}).get(metric) for stream in streams]

    def forecast_values(checkpoint, arm, field):
        return [_forecast(indexed.get((stream, checkpoint, arm)), field) for stream in streams]

    for checkpoint in checkpoints:
        current = {}
        for metric in ("bytes", "cpu_ns"):
            baseline = cost_values(checkpoint, baseline_arm, metric)
            candidate = cost_values(checkpoint, candidate_arm, metric)
            difference = _contrast(baseline, candidate)  # positive means cost saved
            vectors[(checkpoint, metric)] = difference
            paired = _paired(difference, **arguments)
            base_mean = _mean([a if b is not None else None for a, b in zip(baseline, candidate)])
            cand_mean = _mean([b if a is not None else None for a, b in zip(baseline, candidate)])
            paired.update(baseline_mean=base_mean, candidate_mean=cand_mean,
                          relative_saving=paired["mean_difference"] / base_mean if base_mean else None)
            current[metric] = paired
        base_accuracy = forecast_values(checkpoint, baseline_arm, "forecast_correct")
        cand_accuracy = forecast_values(checkpoint, candidate_arm, "forecast_correct")
        difference = _contrast(cand_accuracy, base_accuracy)  # positive means accuracy gained
        vectors[(checkpoint, "forecast_advantage")] = difference
        vectors[(checkpoint, "candidate_accuracy")] = cand_accuracy
        vectors[(checkpoint, "baseline_accuracy")] = base_accuracy
        current["forecast"] = {
            "status": "DESCRIPTIVE", "accuracy_advantage": _paired(difference, **arguments),
            "baseline_streams_with_opportunities": sum(value is not None for value in base_accuracy),
            "candidate_streams_with_opportunities": sum(value is not None for value in cand_accuracy),
            "baseline_macro_accuracy": _mean(base_accuracy), "candidate_macro_accuracy": _mean(cand_accuracy),
            "baseline_macro_coverage": _mean(forecast_values(checkpoint, baseline_arm, "forecast_made")),
            "candidate_macro_coverage": _mean(forecast_values(checkpoint, candidate_arm, "forecast_made")),
            "denominator": "forecast_total within each stream; mean over streams; abstentions are not successes",
        }
        current["operational"] = {
            arm: _operational([indexed[(stream, checkpoint, arm)] for stream in streams
                               if (stream, checkpoint, arm) in indexed], confidence) for arm in arms
        }
        results[str(checkpoint)] = current

    primary = dict(results[str(primary_checkpoint)][primary_cost])
    reasons = []
    if integrity == "FAIL":
        status = "FAIL"
        reasons.append("global declared anchor quality failed")
    elif integrity != "PASS" or not primary["complete_pairs"] or len(streams) < minimum_streams:
        status = "INCONCLUSIVE"
        if integrity != "PASS":
            reasons.append("global declared anchor quality is incomplete")
        if not primary["complete_pairs"]:
            reasons.append("missing paired primary cost measurements")
        if len(streams) < minimum_streams:
            reasons.append("fewer than the proposed minimum independent streams")
    elif primary["ci_lower"] > 0:
        status = "PASS"
    elif primary["ci_upper"] <= 0:
        status = "FAIL"
        reasons.append("no positive primary cost advantage")
    else:
        status = "INCONCLUSIVE"
        reasons.append("primary cost interval includes zero")
    primary.update(status=status, metric=primary_cost, checkpoint=primary_checkpoint,
                   claim="lower cost than the baseline at the primary checkpoint; not progression with experience",
                   reasons=reasons)
    diagnostics = {}
    for name in (primary_cost, "forecast_advantage", "candidate_accuracy", "baseline_accuracy"):
        diagnostics[name + "_change"] = _paired(
            _contrast(vectors[(primary_checkpoint, name)], vectors[(0, name)]), **arguments)
    gain = diagnostics[primary_cost + "_change"]
    positive_gain = (integrity == "PASS" and len(streams) >= minimum_streams and gain["complete_pairs"]
                     and gain["ci_lower"] is not None and gain["ci_lower"] > 0)
    diagnostics.update(
        status="DESCRIPTIVE_SECONDARY",
        cost_contrast="(baseline_primary-candidate_primary)-(baseline_0-candidate_0)",
        forecast_contrast="(candidate_primary-baseline_primary)-(candidate_0-baseline_0)",
        positive_cost_experience_interval_with_anchor=positive_gain,
        progression_qualification="NOT_RUN",
        scope="secondary unadjusted intervals; no confirmatory progression claim or post-hoc metric selection",
    )
    return {
        "schema_version": 1, "phase": "PROPOSED_EXPLORATORY_STREAM_EVALUATION",
        "method": {"unit": "independent stream_id", "n_streams": len(streams), "n_rows": len(rows),
                   "baseline_arm": baseline_arm, "candidate_arm": candidate_arm, "checkpoints": list(checkpoints),
                   "primary_checkpoint": primary_checkpoint, "primary_cost": primary_cost,
                   "bootstrap": "paired whole-stream percentile; identical index draws across complete metrics",
                   "two_sided_confidence": confidence, "bootstrap_seed": bootstrap_seed,
                   "bootstrap_replicates": bootstrap_replicates, "minimum_streams_proposed": minimum_streams},
        "anchor_integrity": {"status": integrity, "failed_rows": len(failed), "unknown_rows": len(unknown),
                             "missing_cells": len(missing), "missing_examples": [list(key) for key in missing[:20]],
                             "scope": "reported eligibility and decision equality over the whole checkpoint grid"},
        "primary_cost_advantage": primary, "checkpoints": results, "experience_diagnostics": diagnostics,
        "lossless_reconstruction_qualification": "NOT_RUN", "full_operational_qualification": "NOT_RUN",
        "qualification_scope": "no actual benchmark, provenance, lossless certificate or operational qualification is established by supplied rows",
    }
