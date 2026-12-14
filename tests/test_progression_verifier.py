"""Tiny explicit fixtures for an offline verifier; no campaign or model calls."""

from __future__ import annotations

import copy
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest import mock

from labs.adaptive_observability.engine import Action, observation_projection, replay
from labs.adaptive_observability.metastructure import PersistentMetaState, decode
from labs.adaptive_observability.progression_metrics import evaluate_progression
from labs.adaptive_observability.verify_progression import independent_decode, verify_artifacts


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def write(path, value):
    path.write_bytes(canonical(value) + b"\n")


def manifest(directory):
    write(directory / "manifest.json", {path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
          for path in sorted(directory.rglob("*")) if path.is_file() and path.name != "manifest.json"})


def fixture(directory):
    """One stream of real no-op transitions; 128 is a checkpoint format requirement."""
    (directory / "checkpoints").mkdir()
    plan = {"schema_version": 1, "protocol": "persistent-metastructure-engineering-v1",
            "phase": "ENGINEERING_NOT_OPERATIONAL_QUALIFICATION", "checkpoints": [0, 8, 32, 128],
            "evaluation_operations": [128, 129, 130, 131], "same_evaluation_events_for_all_checkpoints": True,
            "streams": [{"stream_id": "0", "seed": 0, "regime": "stable"}],
            "primary_checkpoint": 128, "primary_cost": "bytes", "confidence": 0.95,
            "bootstrap_seed": 0, "bootstrap_replicates": 200}
    sources = {"explicit-test-fixture": "0" * 64}
    plan["source_manifest_sha256"] = digest(sources)
    write(directory / "source-manifest.json", sources)
    write(directory / "run-plan.json", plan)
    state, records, metrics, details, learning = PersistentMetaState(), [], [], [], []
    checkpoints, cumulative_cpu, cumulative_wall = {0: state.snapshot()}, 0, 0
    evaluation = []
    for index in range(132):
        # This is deliberately not the benchmark generator or a statistical trial.
        runtime = replay([Action(f"fixture-{index}", "noop", tick=1)], seed=0)
        events = observation_projection(runtime)["events"]
        row = {"kind": "development" if index < 128 else "evaluation_source",
               "stream_id": "0", "operation": index, "runtime": runtime, "observation": events}
        if index < 128:
            cpu, wall = time.process_time_ns(), time.perf_counter_ns()
            row["receipt"] = state.update(events)
            cumulative_cpu += time.process_time_ns() - cpu
            cumulative_wall += time.perf_counter_ns() - wall
            row["state_sha256"] = digest(state.snapshot())
            if index + 1 in (8, 32, 128):
                checkpoints[index + 1] = state.snapshot()
                learning.append({"stream_id": "0", "checkpoint": index + 1, "events": index + 1,
                                 "state_bytes": len(canonical(state.snapshot())), "cpu_ns": cumulative_cpu,
                                 "wall_ns": cumulative_wall})
        else:
            evaluation.extend(events)
        records.append(row)
    for checkpoint in (0, 8, 32, 128):
        candidate = PersistentMetaState.from_snapshot(checkpoints[checkpoint])
        disk = candidate.checkpoint(directory / "checkpoints" / f"0-{checkpoint}.json")
        for arm in ("frozen", "adaptive"):
            use = candidate if arm == "adaptive" else PersistentMetaState()
            cpu, wall = time.process_time_ns(), time.perf_counter_ns()
            encoded = use.encode(evaluation)
            reconstructed = decode(encoded["representation"])
            equal = canonical(evaluation) == canonical(reconstructed)
            cpu, wall = time.process_time_ns() - cpu, time.perf_counter_ns() - wall
            forecasts = encoded["receipt"]["prediction_records"]
            metric = {"stream_id": "0", "checkpoint": checkpoint, "arm": arm, "eligible": equal,
                      "decision_equal": equal, "bytes": len(canonical(encoded["representation"])), "cpu_ns": cpu,
                      "forecast_made": sum(not row["abstained"] for row in forecasts),
                      "forecast_correct": sum(row["prediction_correct"] is True for row in forecasts),
                      "forecast_total": len(evaluation)}
            detail = {"wall_ns": wall, "exact_typed_roundtrip": equal, "checkpoint_unchanged": True,
                      "receipt": encoded["receipt"], "representation": encoded["representation"],
                      "global_source_sha256": digest(evaluation), "decision_signature_sha256": digest(evaluation)}
            records.append({"kind": "assessment", **metric, "details": detail})
            metrics.append(metric)
            details.append({"stream_id": "0", "checkpoint": checkpoint, "arm": arm, "roundtrip": equal,
                            "raw_bytes": len(canonical(evaluation)), "wall_ns": wall,
                            "checkpoint_file_receipt": disk if arm == "adaptive" else None})
    with gzip.open(directory / "observations-and-encodings.jsonl.gz", "wt", encoding="utf-8") as handle:
        for row in records:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
    summary = evaluate_progression(metrics, bootstrap_seed=0, bootstrap_replicates=200)
    summary.update(phase=plan["phase"], lossless_roundtrip_status="PASS", source_reads_skipped=0, real_model_calls=0)
    for name, value in (("metrics.json", metrics), ("detail-index.json", details), ("learning-cost.json", learning),
                        ("summary.json", summary)):
        write(directory / name, value)
    manifest(directory)


class ProgressionVerifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.TemporaryDirectory()
        fixture(Path(cls.base.name))

    @classmethod
    def tearDownClass(cls):
        cls.base.cleanup()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name) / "run"
        shutil.copytree(self.base.name, self.directory)

    def rewrite_trace(self, alter):
        path = self.directory / "observations-and-encodings.jsonl.gz"
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle]
        alter(rows)
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
        manifest(self.directory)

    def test_closed_trace_passes_without_executing_encoder_or_engine(self):
        with mock.patch("labs.adaptive_observability.metastructure.PersistentMetaState.encode", side_effect=AssertionError), \
                mock.patch("labs.adaptive_observability.metastructure.decode", side_effect=AssertionError), \
                mock.patch("labs.adaptive_observability.engine.replay", side_effect=AssertionError):
            result = verify_artifacts(self.directory)
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["verified_trace_records"], 140)
        self.assertEqual(result["experiment_primary_cost_status"], "INCONCLUSIVE")
        self.assertEqual(result["temporal_precommitment"], "NOT_ESTABLISHED")
        self.assertEqual(result["actual_execution_authentication"], "NOT_ESTABLISHED")

    def test_typed_decoder_rejects_bool_integer_alias_and_duplicate_keys(self):
        valid = {"schema_version": 1, "format": "typed-json-frames-v1", "dictionary": ["i"], "rows": [[0, [1]]]}
        self.assertEqual(independent_decode(valid), [1])
        wrong = copy.deepcopy(valid)
        wrong["rows"][0][1] = [True]
        with self.assertRaises(ValueError):
            independent_decode(wrong)
        wrong["dictionary"] = [["o", [["x", "i"], ["x", "i"]]]]
        wrong["rows"] = [[0, [1, 2]]]
        with self.assertRaises(ValueError):
            independent_decode(wrong)

    def test_current_observation_cannot_replace_the_prior_prediction(self):
        def alter(rows):
            row = next(row for row in rows if row["kind"] == "assessment")
            forecast = row["details"]["receipt"]["prediction_records"][0]
            forecast.update(predicted_motif=forecast["observed_motif"], abstained=False,
                            prediction_correct=True, past_support=128, abstain_reason=None)
        self.rewrite_trace(alter)
        result = verify_artifacts(self.directory)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("forecast", result["errors"][0])

    def test_rehashed_representation_corruption_is_detected(self):
        def alter(rows):
            row = next(row for row in rows if row["kind"] == "assessment")
            rep = row["details"]["representation"]
            if rep["format"] == "typed-json-frames-v1":
                rep["rows"][0][1][0] = "different-event"
            else:
                rep["events"][0]["event_id"] = "different-event"
        self.rewrite_trace(alter)
        self.assertEqual(verify_artifacts(self.directory)["status"], "FAIL")

    def test_rehashed_missing_cell_and_bad_archive_fail_structurally(self):
        metrics = json.loads((self.directory / "metrics.json").read_text())
        write(self.directory / "metrics.json", metrics[:-1])
        manifest(self.directory)
        self.assertEqual(verify_artifacts(self.directory)["status"], "FAIL")
        (self.directory / "observations-and-encodings.jsonl.gz").write_bytes(b"not a gzip archive")
        manifest(self.directory)
        result = verify_artifacts(self.directory)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(result["errors"])

    def test_manifest_cannot_escape_the_owned_directory(self):
        path = self.directory / "manifest.json"
        value = json.loads(path.read_text())
        value["checkpoints/../summary.json"] = value["summary.json"]
        write(path, value)
        self.assertEqual(verify_artifacts(self.directory)["status"], "FAIL")

    def test_present_regime_summary_is_recomputed_and_missing_regimes_are_not_zero(self):
        path = self.directory / "summary.json"
        summary = json.loads(path.read_text())
        metrics = json.loads((self.directory / "metrics.json").read_text())
        expected = {}
        for regime in ("stable", "late_change", "returning", "stochastic"):
            cells = {}
            for cp in (0, 8, 32, 128):
                cells[str(cp)] = {}
                for arm in ("frozen", "adaptive"):
                    row = next(row for row in metrics if row["checkpoint"] == cp and row["arm"] == arm)
                    cells[str(cp)][arm] = {"macro_accuracy": row["forecast_correct"] / row["forecast_total"]
                                           if regime == "stable" else None, "streams": int(regime == "stable")}
            expected[regime] = {"streams": int(regime == "stable"), "checkpoints": cells}
        summary["forecast_by_regime_descriptive"] = expected
        write(path, summary)
        manifest(self.directory)
        valid = verify_artifacts(self.directory)
        self.assertEqual(valid["status"], "PASS", valid)
        self.assertTrue(valid["forecast_by_regime_verified"])
        summary["forecast_by_regime_descriptive"]["returning"]["checkpoints"]["128"]["adaptive"]["macro_accuracy"] = 0.0
        write(path, summary)
        manifest(self.directory)
        invalid = verify_artifacts(self.directory)
        self.assertEqual(invalid["status"], "FAIL")
        self.assertIn("regime", invalid["errors"][0])


if __name__ == "__main__":
    unittest.main()
