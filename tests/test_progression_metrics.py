"""Synthetic numeric fixtures for the evaluator, not a progression experiment."""

from __future__ import annotations

import copy
import json
import unittest

from labs.adaptive_observability.progression_metrics import evaluate_progression, parse_progression_json


CHECKPOINTS = (0, 8, 32, 128)


def fixture(streams=30, savings=None):
    savings = savings if savings is not None else {checkpoint: 100 for checkpoint in CHECKPOINTS}
    rows = []
    for index in range(streams):
        for checkpoint in CHECKPOINTS:
            for arm in ("frozen", "adaptive"):
                candidate = arm == "adaptive"
                rows.append({"stream_id": f"fixture-{index:03d}", "checkpoint": checkpoint, "arm": arm,
                             "eligible": True, "decision_equal": True,
                             "bytes": 1000 + index - (savings[checkpoint] if candidate else 0),
                             "cpu_ns": 100000 + index + (10 if candidate else 0),
                             "forecast_made": 10, "forecast_correct": 6 if candidate else 5,
                             "forecast_total": 10})
    return rows


def evaluate(rows, **kwargs):
    return evaluate_progression(rows, bootstrap_replicates=200, **kwargs)


def find(rows, stream=0, checkpoint=128, arm="adaptive"):
    return next(row for row in rows if row["stream_id"] == f"fixture-{stream:03d}"
                and row["checkpoint"] == checkpoint and row["arm"] == arm)


class ProgressionMetricsTests(unittest.TestCase):
    def test_lower_endpoint_cost_is_not_progress_with_experience(self):
        result = evaluate(fixture())
        self.assertEqual(result["anchor_integrity"]["status"], "PASS")
        self.assertEqual(result["primary_cost_advantage"]["status"], "PASS")
        self.assertEqual(result["primary_cost_advantage"]["mean_difference"], 100)
        self.assertEqual(result["experience_diagnostics"]["bytes_change"]["mean_difference"], 0)
        self.assertFalse(result["experience_diagnostics"]["positive_cost_experience_interval_with_anchor"])
        self.assertEqual(result["experience_diagnostics"]["progression_qualification"], "NOT_RUN")
        self.assertEqual(result["lossless_reconstruction_qualification"], "NOT_RUN")
        self.assertEqual(result["full_operational_qualification"], "NOT_RUN")
        self.assertEqual(evaluate(fixture(), primary_cost="cpu_ns")["primary_cost_advantage"]["status"], "FAIL")

    def test_difference_in_differences_and_forecast_change_are_stream_paired(self):
        rows = fixture(savings={0: 0, 8: 8, 32: 32, 128: 128})
        for row in rows:
            if row["arm"] == "adaptive":
                row["forecast_correct"] = {0: 5, 8: 6, 32: 7, 128: 8}[row["checkpoint"]]
        result = evaluate(rows)
        gain = result["experience_diagnostics"]
        self.assertEqual(gain["bytes_change"]["mean_difference"], 128)
        self.assertGreater(gain["bytes_change"]["ci_lower"], 0)
        self.assertTrue(gain["positive_cost_experience_interval_with_anchor"])
        self.assertAlmostEqual(gain["candidate_accuracy_change"]["mean_difference"], 0.3)
        self.assertAlmostEqual(gain["forecast_advantage_change"]["mean_difference"], 0.3)
        self.assertEqual(gain["baseline_accuracy_change"]["mean_difference"], 0)
        self.assertEqual(gain["status"], "DESCRIPTIVE_SECONDARY")
        self.assertEqual(gain["progression_qualification"], "NOT_RUN")

    def test_one_failed_anchor_or_missing_cell_prevents_a_cost_pass(self):
        rows = fixture()
        find(rows, checkpoint=8)["decision_equal"] = False
        failed = evaluate(rows)
        self.assertGreater(failed["primary_cost_advantage"]["ci_lower"], 0)
        self.assertEqual(failed["primary_cost_advantage"]["status"], "FAIL")
        self.assertFalse(failed["experience_diagnostics"]["positive_cost_experience_interval_with_anchor"])
        rows = fixture()
        rows.remove(find(rows, checkpoint=32))
        incomplete = evaluate(rows)
        self.assertEqual(incomplete["anchor_integrity"]["missing_cells"], 1)
        self.assertEqual(incomplete["primary_cost_advantage"]["status"], "INCONCLUSIVE")
        rows = fixture()
        find(rows)["bytes"] = None
        missing_cost = evaluate(rows)["primary_cost_advantage"]
        self.assertEqual(missing_cost["n_complete_pairs"], 29)
        self.assertIsNone(missing_cost["ci_lower"])
        self.assertEqual(missing_cost["status"], "INCONCLUSIVE")

    def test_abstention_and_unequal_forecast_counts_do_not_change_the_sampling_unit(self):
        rows = fixture(streams=2)
        for row in rows:
            first = row["stream_id"] == "fixture-000"
            row.update(forecast_total=1000 if first else 1,
                       forecast_made=0 if first else 1, forecast_correct=0 if first else 1)
        result = evaluate(rows)
        forecast = result["checkpoints"]["128"]["forecast"]
        self.assertEqual(result["method"]["n_streams"], 2)
        self.assertEqual(forecast["candidate_macro_accuracy"], 0.5)
        self.assertEqual(forecast["candidate_macro_coverage"], 0.5)
        self.assertEqual(forecast["accuracy_advantage"]["n_streams"], 2)
        self.assertEqual(result["primary_cost_advantage"]["status"], "INCONCLUSIVE")
        find(rows).update(forecast_made=0, forecast_correct=0, forecast_total=0)
        forecast = evaluate(rows)["checkpoints"]["128"]["forecast"]
        self.assertEqual(forecast["candidate_streams_with_opportunities"], 1)
        self.assertIsNone(forecast["accuracy_advantage"]["ci_lower"])

    def test_bootstrap_is_reproducible_after_input_reordering_without_mutation(self):
        rows = fixture()
        for index in range(30):
            find(rows, index)["bytes"] += index * 2
        original = copy.deepcopy(rows)
        first = evaluate(rows)
        self.assertEqual(first, evaluate(list(reversed(rows))))
        self.assertEqual(rows, original)
        interval = first["primary_cost_advantage"]
        self.assertLess(interval["ci_lower"], interval["ci_upper"])
        self.assertLess(interval["ci_lower"], interval["mean_difference"])
        self.assertGreater(interval["ci_upper"], interval["mean_difference"])

    def test_identity_schema_and_raw_json_duplicates_are_rejected(self):
        rows = fixture(streams=2)
        with self.assertRaisesRegex(ValueError, "duplicate stream"):
            evaluate(rows + [copy.deepcopy(rows[0])])
        for field, value in (("checkpoint", True), ("bytes", True), ("stream_id", 7),
                             ("forecast_correct", 11), ("forecast_made", None), ("eligible", "yes")):
            altered = copy.deepcopy(rows)
            altered[0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                evaluate(altered)
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            parse_progression_json('[{"stream_id":"one","stream_id":"two"}]')
        with self.assertRaisesRegex(ValueError, "nonfinite"):
            parse_progression_json('[{"bytes":NaN}]')
        self.assertEqual(parse_progression_json(json.dumps(rows)), rows)

    def test_operational_annotations_require_actual_timely_valid_response(self):
        rows = fixture(streams=5)
        for index, applied in enumerate((99, 100, None)):
            find(rows, index).update(control_effect=True, protected_effect=False, decision_valid=True,
                                     response_in_scope=True, response_applied_ns=applied, commit_deadline_ns=100)
        find(rows, 3).update(control_effect=False, benign_completed=False)
        find(rows, 4).update(control_effect=None, response_in_scope=False)
        result = evaluate(rows)
        operation = result["checkpoints"]["128"]["operational"]["adaptive"]
        self.assertEqual(operation["qualifying_control_effects"], 3)
        self.assertAlmostEqual(operation["timely_prevention"]["estimate"], 1 / 3)
        self.assertEqual(operation["unknown_control_effects"], 1)
        self.assertEqual(operation["no_control_effect"], 1)
        self.assertEqual(operation["provided_benign_completion_annotations"], 1)
        self.assertEqual(operation["out_of_scope_response_annotations"], 1)
        self.assertIsNone(operation["false_block_rate"])
        self.assertEqual(operation["status"], "DESCRIPTIVE")
        self.assertEqual(result["full_operational_qualification"], "NOT_RUN")

    def test_empty_input_is_inconclusive_and_does_not_invent_zero_cost(self):
        result = evaluate([])
        self.assertEqual(result["anchor_integrity"]["status"], "INCONCLUSIVE")
        self.assertEqual(result["primary_cost_advantage"]["status"], "INCONCLUSIVE")
        self.assertIsNone(result["primary_cost_advantage"]["mean_difference"])
        self.assertIsNone(result["primary_cost_advantage"]["ci_lower"])


if __name__ == "__main__":
    unittest.main()
