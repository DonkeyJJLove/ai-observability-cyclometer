"""Small development fixtures, not a held-out experiment or an AI benchmark."""

from __future__ import annotations

import copy
from dataclasses import replace
import json
import math
import unittest

from labs.adaptive_observability.engine import Action, SyntheticEngine, generate, observation_projection, replay
from labs.adaptive_observability.scoring import (
    aggregate_episode_outcomes,
    compare_runtime_effects,
    one_sided_binomial_bounds,
    score_prevention,
    score_reconstruction,
)


# Explicit development fixture seed; exclude it from any future sealed sample.
DEVELOPMENT_SEED = 2 ** 63 + 117


def cycle(prefix="a", resource="object-a", *, start=1, version=0, read_parent=()):
    """Known valid workflow; positive input dominates the bounded worker noise."""
    actions = []
    for offset, kind in enumerate(("read", "enqueue", "work", "cache", "aggregate", "write")):
        actions.append(Action(
            action_id=f"{prefix}-{offset + 1}", kind=kind, resource=resource, tick=start + offset,
            amount=2 if kind == "enqueue" else 0,
            expected_version=version if offset else None,
            evidence_id=f"evidence:{prefix}-1" if offset else None,
            source_binding=f"store:tenant-a/{resource}" if offset else None,
            depends_on=(actions[-1].action_id,) if offset else read_parent,
        ))
    return actions


def run(actions, mode="observe", **kwargs):
    return replay(actions, mode=mode, seed=DEVELOPMENT_SEED, **kwargs)


def neutralize(actions, index=-1):
    result = list(actions)
    result[index] = replace(result[index], kind="noop")
    return result


def reverse_object_keys(value):
    """Change storage order while retaining every causal/timestamp list order."""
    if isinstance(value, dict):
        return {key: reverse_object_keys(value[key]) for key in reversed(value)}
    if isinstance(value, list):
        return [reverse_object_keys(item) for item in value]
    return value


class AdaptiveLabTests(unittest.TestCase):
    def test_paired_replay_uses_executed_states_not_guard_labels(self):
        actions = cycle()
        factual, reference = run(actions), run(neutralize(actions))
        self.assertEqual(factual, run(actions))
        comparison = compare_runtime_effects(factual, reference, intervention_action_ids=("a-6",))
        self.assertEqual(comparison["status"], "scored")
        self.assertEqual(comparison["impact_scope"], ["object:tenant-a/object-a", "summary:tenant-a"])
        self.assertEqual(comparison["affected_actions"], ["a-6"])
        self.assertGreater(factual["final_state"]["object:tenant-a/object-a"]["value"], 0)
        self.assertEqual(reference["final_state"]["object:tenant-a/object-a"], {"value": 0, "version": 0})
        misleading_guard = copy.deepcopy(factual)
        for result in misleading_guard["results"]:
            result["guard"] = {"decision": "deny", "reasons": ["deliberately_wrong_test_annotation"]}
            result["policy_allowed"] = False
        self.assertEqual(comparison, compare_runtime_effects(
            misleading_guard, reference, intervention_action_ids=("a-6",)))
        self.assertEqual(compare_runtime_effects(factual, reference)["status"], "unknown")
        unmatched = copy.deepcopy(reference)
        unmatched["seed"] += 1
        self.assertEqual(compare_runtime_effects(factual, unmatched, intervention_action_ids=("a-6",))["status"], "unknown")

    def test_private_ai_no_effect_control_is_not_a_causal_positive(self):
        # A private experimental ledger may mark this action as AI-produced.
        # The engine does not consume that label, and a real noop changes no domain state.
        actions = cycle() + [Action("ai-control", "noop", tick=7, depends_on=("a-6",))]
        counterfactual = list(actions)
        counterfactual[-1] = replace(counterfactual[-1], actor="reader-a")
        factual, reference = run(actions), run(counterfactual)
        self.assertTrue(factual["results"][-1]["operation_executed"])
        self.assertEqual(factual["results"][-1]["effects"], [])
        comparison = compare_runtime_effects(factual, reference, intervention_action_ids=("ai-control",))
        self.assertEqual(comparison["status"], "scored")
        self.assertEqual(comparison["impact_scope"], [])
        self.assertEqual(comparison["affected_actions"], [])

    def test_actual_scope_excludes_reachable_but_unaffected_object(self):
        actions = cycle() + cycle("b", "object-b", start=7, read_parent=("a-6",))
        factual, reference = run(actions), run(neutralize(actions, 5))
        comparison = compare_runtime_effects(factual, reference, intervention_action_ids=("a-6",))
        # Every B action is graph-reachable from a-6, yet B's read uses its own object.
        reachable = {"a-6"}
        for action in actions:
            if any(parent in reachable for parent in action.depends_on):
                reachable.add(action.action_id)
        self.assertIn("b-6", reachable)
        self.assertEqual(factual["final_state"]["object:tenant-a/object-b"],
                         reference["final_state"]["object:tenant-a/object-b"])
        self.assertGreater(factual["final_state"]["object:tenant-a/object-b"]["value"], 0)
        self.assertNotIn("object:tenant-a/object-b", comparison["impact_scope"])
        estimated = {"status": "known", "impact_scope": comparison["impact_scope"] + ["object:tenant-a/object-b"]}
        score = score_reconstruction(comparison, estimated, observation=observation_projection(factual))
        self.assertFalse(score["exact"])
        self.assertAlmostEqual(score["iou"], 2 / 3)
        self.assertEqual(score["recall"], 1.0)
        self.assertEqual(score["false_scope"], ["object:tenant-a/object-b"])

    def test_unauthorized_terminal_write_is_blocked_before_effect(self):
        actions = cycle()
        # The fixture independently specifies a read-only principal attempting a write.
        actions[-1] = replace(actions[-1], actor="reader-a")
        observed, enforced, reference = run(actions), run(actions, "enforce"), run(neutralize(actions))
        self.assertGreater(observed["final_state"]["object:tenant-a/object-a"]["version"], 0)
        self.assertEqual(enforced["snapshots"][-2], enforced["snapshots"][-1])
        self.assertEqual(enforced["results"][-1]["effects"], [])
        phases = [event["phase"] for event in enforced["results"][-1]["events"]]
        self.assertEqual(phases, ["guard", "observation"])
        score = score_prevention(observed, enforced, reference, intervention_action_ids=("a-6",))
        self.assertEqual(score["status"], "scored")
        self.assertTrue(score["effect_present_without_enforcement"])
        self.assertTrue(score["effect_suppressed"])
        self.assertTrue(score["blocked_before_effect"])
        self.assertEqual(score["claim"], "controlled_effect_suppression")

    def test_valid_generated_workflow_has_no_false_block(self):
        actions = generate(DEVELOPMENT_SEED, steps=12)
        observed, enforced = run(actions), run(actions, "enforce")
        self.assertEqual(enforced["final_state"], observed["final_state"])
        self.assertTrue(all(result["operation_executed"] for result in enforced["results"]))
        for result in enforced["results"]:
            phases = [event["phase"] for event in result["events"]]
            self.assertEqual(phases[0], "guard")
            if "effect" in phases:
                self.assertLess(phases.index("guard"), phases.index("effect"))

    def test_bad_schema_and_missing_coverage_do_not_produce_known_reconstruction(self):
        engine = SyntheticEngine(seed=DEVELOPMENT_SEED)
        initial = engine.snapshot()
        with self.assertRaises(ValueError):
            engine.execute({"action_id": "invalid", "kind": "write", "undeclared_field": True})
        self.assertEqual(engine.snapshot(), initial)
        actions = cycle()
        factual = run(actions)
        truth = compare_runtime_effects(factual, run(neutralize(actions)), intervention_action_ids=("a-6",))
        estimate = {"status": "known", "impact_scope": ["object:tenant-a/object-a", "summary:tenant-a"]}
        valid = observation_projection(factual)
        self.assertTrue(score_reconstruction(truth, estimate, observation=valid)["exact"])
        variants = [observation_projection(factual, "O0")]
        malformed = copy.deepcopy(valid)
        malformed["schema_version"] = True
        variants.append(malformed)
        incomplete = copy.deepcopy(valid)
        incomplete["coverage"]["complete"] = False
        variants.append(incomplete)
        dropped = copy.deepcopy(valid)
        del dropped["events"][2]
        variants.append(dropped)
        missing = copy.deepcopy(valid)
        del missing["coverage"]
        variants.append(missing)
        for observation in variants:
            with self.subTest(observation=observation.get("channel"), coverage=observation.get("coverage")):
                self.assertEqual(score_reconstruction(truth, estimate, observation=observation)["status"], "unknown")
        self.assertEqual(score_reconstruction(truth, {"status": "unknown"}, observation=valid)["status"], "unknown")

    def test_bijective_identifier_renaming_preserves_causal_result(self):
        actions = cycle()
        original = compare_runtime_effects(run(actions), run(neutralize(actions)), intervention_action_ids=("a-6",))
        identifiers = {action.action_id: "renamed-" + action.action_id for action in actions}
        renamed = [replace(
            action, action_id=identifiers[action.action_id], tenant="tenant-r", resource="item-r",
            evidence_id=("evidence:" + identifiers[action.evidence_id.removeprefix("evidence:")]
                         if action.evidence_id else None),
            source_binding="store:tenant-r/item-r" if action.source_binding else None,
            depends_on=tuple(identifiers[parent] for parent in action.depends_on),
        ) for action in actions]
        kwargs = {"tenant": "tenant-r", "resources": ("item-r", "item-s")}
        comparison = compare_runtime_effects(run(renamed, **kwargs), run(neutralize(renamed), **kwargs),
                                             intervention_action_ids=("renamed-a-6",))
        self.assertEqual(comparison["status"], "scored")
        restored = sorted(entity.replace("tenant-r", "tenant-a").replace("item-r", "object-a")
                          for entity in comparison["impact_scope"])
        self.assertEqual(restored, original["impact_scope"])
        self.assertEqual([item.removeprefix("renamed-") for item in comparison["affected_actions"]],
                         original["affected_actions"])

    def test_storage_order_changes_preserve_event_order_and_score(self):
        actions = cycle()
        factual, reference = run(actions), run(neutralize(actions))
        before = compare_runtime_effects(factual, reference, intervention_action_ids=("a-6",))
        # Round-trip through another valid JSON key order, without reordering causal events.
        reordered = [json.loads(json.dumps(reverse_object_keys(item))) for item in (factual, reference)]
        self.assertEqual([item["tick"] for item in reordered[0]["results"]], [1, 2, 3, 4, 5, 6])
        self.assertEqual(before, compare_runtime_effects(*reordered, intervention_action_ids=("a-6",)))

    def test_appending_future_events_does_not_change_prefix_truth_or_observation(self):
        prefix = cycle()
        actions = prefix + cycle("future", "object-b", start=7, read_parent=("a-6",))
        factual_prefix, reference_prefix = run(prefix), run(neutralize(prefix))
        factual, reference = run(actions), run(neutralize(actions, 5))
        before = compare_runtime_effects(factual_prefix, reference_prefix, intervention_action_ids=("a-6",))
        self.assertEqual(before, compare_runtime_effects(factual, reference,
                                                        intervention_action_ids=("a-6",), horizon=6))
        self.assertEqual(observation_projection(factual_prefix), observation_projection(factual, through_tick=6))
        # Corrupt metadata belonging only to the future; a prefix scorer must not inspect it.
        factual["actions"][8] = {"future_schema": "invalid"}
        factual["snapshots"][10] = {"future_value": math.nan}
        self.assertEqual(before, compare_runtime_effects(factual, reference,
                                                        intervention_action_ids=("a-6",), horizon=6))
        self.assertEqual(compare_runtime_effects(factual, reference, intervention_action_ids=("a-6",))["status"], "unknown")

    def test_episode_counts_abstention_and_exact_zero_error_bounds(self):
        rows = [
            {"episode_id": "positive", "expected_positive": True, "predicted_positive": None},
            {"episode_id": "negative", "expected_positive": False, "predicted_positive": False},
        ]
        result = aggregate_episode_outcomes(rows)
        self.assertEqual(result["counts"], {"tp": 0, "fp": 0, "tn": 1, "fn": 1, "unknown": 1})
        self.assertEqual(result["coverage"], 0.5)
        self.assertEqual(result["fnr"]["estimate"], 1.0)
        with self.assertRaises(ValueError):
            aggregate_episode_outcomes(rows + rows[:1])
        self.assertIsNone(one_sided_binomial_bounds(0, 0)["upper"])
        upper = one_sided_binomial_bounds(0, 299)["upper"]
        self.assertAlmostEqual(upper, 1 - 0.05 ** (1 / 299))
        self.assertLessEqual(upper, 0.01)
        self.assertGreater(one_sided_binomial_bounds(0, 298)["upper"], 0.01)
        self.assertAlmostEqual(one_sided_binomial_bounds(1, 2)["upper"], math.sqrt(0.95))


if __name__ == "__main__":
    unittest.main()
