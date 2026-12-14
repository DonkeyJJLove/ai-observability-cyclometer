"""Independent scoring of the owned, synthetic workflow laboratory.

Truth comes from paired executed states, never from the policy guard's verdict.
This module does not infer maliciousness or real AI authorship from a trace.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import json
import math
from typing import Any


def _unknown(reason: str) -> dict[str, Any]:
    return {"status": "unknown", "reasons": [reason]}


def _view(run: Mapping[str, Any], horizon: int | None) -> dict[str, Any]:
    """Validate only the selected prefix; later observations cannot revise it."""
    if not isinstance(run, Mapping):
        raise ValueError("runtime must be a mapping")
    results, snapshots, actions = (run.get(key) for key in ("results", "snapshots", "actions"))
    if not all(isinstance(value, list) for value in (results, snapshots, actions)):
        raise ValueError("missing executed states or action manifest")
    count = len(results) if horizon is None else horizon
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError("invalid horizon")
    if len(results) < count or len(actions) < count or len(snapshots) < count + 1:
        raise ValueError("incomplete prefix coverage")
    if horizon is None and (len(actions) != count or len(snapshots) != count + 1):
        raise ValueError("incomplete runtime coverage")
    selected_results, selected_actions = results[:count], actions[:count]
    selected_states = snapshots[: count + 1]
    ids = []
    for action, result in zip(selected_actions, selected_results):
        if not isinstance(action, Mapping) or not isinstance(result, Mapping):
            raise ValueError("invalid action/result schema")
        action_id = action.get("action_id")
        if not isinstance(action_id, str) or not action_id or result.get("action_id") != action_id:
            raise ValueError("action/result mismatch")
        ids.append(action_id)
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate action identifiers")
    if not all(isinstance(state, Mapping) and all(isinstance(k, str) for k in state) for state in selected_states):
        raise ValueError("invalid state snapshot")
    try:
        json.dumps(selected_states, allow_nan=False, sort_keys=True)
    except (TypeError, ValueError):
        raise ValueError("states must be finite JSON values") from None
    if not isinstance(run.get("configuration"), Mapping) or "seed" not in run:
        raise ValueError("missing pairing metadata")
    return {"results": selected_results, "actions": selected_actions, "states": selected_states, "ids": ids}


def _different_keys(left: Mapping[str, Any], right: Mapping[str, Any]) -> set[str]:
    return {key for key in left.keys() | right.keys() if key not in left or key not in right or left[key] != right[key]}


def _transitions(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    # Presence flags distinguish a missing entity from an entity whose value is null.
    return {key: (key in before, before.get(key), key in after, after.get(key))
            for key in _different_keys(before, after)}


def _paired_views(
    factual: Mapping[str, Any], reference: Mapping[str, Any], horizon: int | None,
    interventions: Sequence[str], *, same_mode: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    left, right = _view(factual, horizon), _view(reference, horizon)
    if factual["seed"] != reference["seed"] or factual["configuration"] != reference["configuration"]:
        raise ValueError("unmatched seed or configuration")
    if same_mode and factual.get("mode") != reference.get("mode"):
        raise ValueError("mode changed outside the declared intervention")
    if left["states"][0] != right["states"][0] or left["ids"] != right["ids"]:
        raise ValueError("unmatched initial state or action sequence")
    allowed = set(interventions)
    if not allowed.issubset(left["ids"]):
        raise ValueError("intervention outside the selected prefix")
    for a, b in zip(left["actions"], right["actions"]):
        if a != b and a["action_id"] not in allowed:
            raise ValueError("undeclared action intervention")
    return left, right


def _state_difference(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    impact: set[str] = set()
    affected_actions = []
    for index, action_id in enumerate(left["ids"], start=1):
        impact.update(_different_keys(left["states"][index], right["states"][index]))
        if _transitions(left["states"][index - 1], left["states"][index]) != _transitions(
            right["states"][index - 1], right["states"][index]
        ):
            affected_actions.append(action_id)
    return {"status": "scored", "impact_scope": sorted(impact),
            "final_scope": sorted(_different_keys(left["states"][-1], right["states"][-1])),
            "affected_actions": affected_actions, "actions_evaluated": len(left["ids"]), "reasons": []}


def compare_runtime_effects(
    factual: Mapping[str, Any], counterfactual: Mapping[str, Any], *,
    intervention_action_ids: Sequence[str] = (), horizon: int | None = None,
) -> dict[str, Any]:
    """Compare a declared, paired intervention in this finite simulator.

impact_scope includes transient state differences. final_scope covers the final
checkpoint only. Neither is graph reachability or an attribution of AI authorship.
"""
    try:
        return _state_difference(*_paired_views(factual, counterfactual, horizon, intervention_action_ids))
    except (TypeError, ValueError, KeyError) as error:
        return _unknown(str(error))


def _complete_observation(observation: Mapping[str, Any]) -> bool:
    if not isinstance(observation, Mapping) or type(observation.get("schema_version")) is not int:
        return False
    if observation["schema_version"] != 1 or observation.get("channel") not in {"O1", "O2"}:
        return False
    coverage, events = observation.get("coverage"), observation.get("events")
    if not isinstance(coverage, Mapping) or coverage.get("complete") is not True:
        return False
    start, end = coverage.get("start_tick"), coverage.get("end_tick")
    if type(start) is not int or type(end) is not int or start > end or not isinstance(events, list) or not events:
        return False
    if type(coverage.get("event_count")) is not int or coverage["event_count"] != len(events):
        return False
    seen = set()
    for event in events:
        if not isinstance(event, Mapping):
            return False
        event_id, tick = event.get("event_id"), event.get("tick")
        if not isinstance(event_id, str) or not event_id or event_id in seen:
            return False
        if type(tick) is not int or not start <= tick <= end or not isinstance(event.get("effects"), list):
            return False
        for effect in event["effects"]:
            if not isinstance(effect, Mapping) or not isinstance(effect.get("entity_id"), str):
                return False
            if "before" not in effect or "after" not in effect:
                return False
        seen.add(event_id)
    return True


def score_reconstruction(
    truth: Mapping[str, Any], estimate: Mapping[str, Any] | None, *, observation: Mapping[str, Any],
) -> dict[str, Any]:
    """Score a typed scope estimate without deriving it from the private truth.

Completeness here is a declared simulator coverage condition, not proof that
production telemetry is exhaustive. An empty/empty IoU is left undefined.
"""
    if not _complete_observation(observation):
        return _unknown("invalid schema or insufficient observation coverage")
    if not isinstance(truth, Mapping) or truth.get("status") != "scored":
        return _unknown("reference truth unavailable")
    if not isinstance(estimate, Mapping) or estimate.get("status") != "known":
        return _unknown("reconstruction abstained or has invalid schema")
    actual, predicted = truth.get("impact_scope"), estimate.get("impact_scope")
    if not all(isinstance(scope, list) and all(isinstance(value, str) and value for value in scope)
               and len(scope) == len(set(scope)) for scope in (actual, predicted)):
        return _unknown("invalid impact scope")
    actual_set, predicted_set = set(actual), set(predicted)
    common, union = actual_set & predicted_set, actual_set | predicted_set
    return {"status": "scored", "exact": actual_set == predicted_set,
            "iou": len(common) / len(union) if union else None,
            "recall": len(common) / len(actual_set) if actual_set else None,
            "precision": len(common) / len(predicted_set) if predicted_set else None,
            "false_scope": sorted(predicted_set - actual_set),
            "missed_scope": sorted(actual_set - predicted_set),
            "empty_truth": not actual_set, "reasons": []}


def score_prevention(
    observed: Mapping[str, Any], enforced: Mapping[str, Any], reference: Mapping[str, Any], *,
    intervention_action_ids: Sequence[str],
) -> dict[str, Any]:
    """Measure suppression of an executed effect, not unproven 'harm prevented'."""
    try:
        if observed.get("mode") != "observe" or enforced.get("mode") != "enforce":
            raise ValueError("expected observe/enforce pairing")
        observed_view, reference_view = _paired_views(observed, reference, None, intervention_action_ids)
        enforced_view, _ = _paired_views(enforced, observed, None, (), same_mode=False)
        factual_effect = _state_difference(observed_view, reference_view)
        residual_effect = _state_difference(enforced_view, reference_view)
        checked = []
        for action_id in intervention_action_ids:
            index = enforced_view["ids"].index(action_id)
            result = enforced_view["results"][index]
            events = result.get("events")
            if not isinstance(events, list):
                raise ValueError("missing execution-order evidence")
            phases = [event.get("phase") for event in events if isinstance(event, Mapping)]
            unchanged = enforced_view["states"][index] == enforced_view["states"][index + 1]
            checked.append(unchanged and result.get("operation_executed") is False
                           and "guard" in phases and "effect" not in phases)
        return {"status": "scored", "claim": "controlled_effect_suppression",
                "effect_present_without_enforcement": bool(factual_effect["impact_scope"]),
                "effect_suppressed": bool(factual_effect["impact_scope"]) and not residual_effect["impact_scope"],
                "blocked_before_effect": bool(checked) and all(checked),
                "uncontrolled_scope": factual_effect["impact_scope"],
                "residual_scope": residual_effect["impact_scope"], "reasons": []}
    except (TypeError, ValueError, KeyError) as error:
        return _unknown(str(error))


def one_sided_binomial_bounds(successes: int, trials: int, *, confidence: float = 0.95) -> dict[str, Any]:
    """Exact bounds, each one-sided at confidence; not a joint 95% interval."""
    if type(successes) is not int or type(trials) is not int or not 0 <= successes <= trials:
        raise ValueError("invalid binomial counts")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between zero and one")
    if trials == 0:
        return {"n": 0, "estimate": None, "lower": None, "upper": None, "one_sided_confidence": confidence}
    alpha = 1 - confidence

    def upper(count: int) -> float:
        if count == trials:
            return 1.0
        if count == 0:
            return -math.expm1(math.log(alpha) / trials)
        low, high = 0.0, 1.0
        log_combinations = [math.lgamma(trials + 1) - math.lgamma(k + 1) - math.lgamma(trials - k + 1)
                            for k in range(count + 1)]
        for _ in range(64):
            probability = (low + high) / 2
            if probability in (0.0, 1.0):
                break
            cdf = math.fsum(math.exp(log_c + k * math.log(probability)
                                    + (trials - k) * math.log1p(-probability))
                            for k, log_c in enumerate(log_combinations))
            if cdf > alpha:
                low = probability
            else:
                high = probability
        return (low + high) / 2

    return {"n": trials, "estimate": successes / trials,
            "lower": 0.0 if successes == 0 else 1 - upper(trials - successes),
            "upper": upper(successes), "one_sided_confidence": confidence}


def aggregate_episode_outcomes(outcomes: Sequence[Mapping[str, Any]], *, confidence: float = 0.95) -> dict[str, Any]:
    """One row per independent episode/stream; unknown never leaves denominators.

expected_positive must come from the independent experiment ledger/runtime,
not the guard verdict. predicted_positive=None means no automatic alarm.
"""
    seen = set()
    counts = {"tp": 0, "fp": 0, "tn": 0, "fn": 0, "unknown": 0}
    for outcome in outcomes:
        identifier = outcome.get("episode_id")
        expected, predicted = outcome.get("expected_positive"), outcome.get("predicted_positive")
        if not isinstance(identifier, str) or not identifier or identifier in seen:
            raise ValueError("missing or duplicate independent episode identifier")
        if type(expected) is not bool or (predicted is not None and type(predicted) is not bool):
            raise ValueError("invalid typed episode outcome")
        seen.add(identifier)
        if predicted is None:
            counts["unknown"] += 1
        key = ("tp" if predicted is True else "fn") if expected else ("fp" if predicted is True else "tn")
        counts[key] += 1
    positives, negatives = counts["tp"] + counts["fn"], counts["tn"] + counts["fp"]
    fpr = one_sided_binomial_bounds(counts["fp"], negatives, confidence=confidence)
    fnr = one_sided_binomial_bounds(counts["fn"], positives, confidence=confidence)
    sensitivity = one_sided_binomial_bounds(counts["tp"], positives, confidence=confidence)
    return {"n_episodes": len(seen), "counts": counts, "fpr": fpr, "fnr": fnr,
            "sensitivity": sensitivity,
            "ber": (fpr["estimate"] + fnr["estimate"]) / 2 if positives and negatives else None,
            "coverage": (len(seen) - counts["unknown"]) / len(seen) if seen else None,
            "inference_scope": "independent episodes from the frozen synthetic generator"}
