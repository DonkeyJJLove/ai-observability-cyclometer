"""Small evidence-integrity fixtures; no model calls or confirmatory sample."""

from __future__ import annotations

from contextlib import redirect_stdout
import copy
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from labs.adaptive_observability.benchmark import run_sweep
from labs.adaptive_observability.scoring import one_sided_binomial_bounds, score_prevention
from labs.adaptive_observability.verify import digest, main, verify_artifacts


def write_json(path, value):
    path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")


def reseal(directory):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    for name in manifest:
        data = (directory / name).read_bytes()
        manifest[name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    write_json(directory / "manifest.json", manifest)


def records(directory):
    with gzip.open(directory / "runtime-traces.jsonl.gz", "rt", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def write_records(directory, values):
    with gzip.open(directory / "runtime-traces.jsonl.gz", "wt", encoding="utf-8") as stream:
        for value in values:
            stream.write(json.dumps(value, sort_keys=True) + "\n")


class AdaptiveLabVerifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture_temp = None
        fixture = os.environ.get("AIOC_VERIFIER_TEST_FIXTURE")
        if fixture:
            cls.fixture = Path(fixture)
        else:
            cls.fixture_temp = tempfile.TemporaryDirectory(prefix="aioc-verifier-fixture-")
            cls.fixture = Path(cls.fixture_temp.name) / "run"
            with redirect_stdout(io.StringIO()):
                run_sweep(cls.fixture, count=2, master_seed=12346)
        plan = json.loads((cls.fixture / "run-plan.json").read_text(encoding="utf-8"))
        if len(plan["seeds"]) != 2:
            raise RuntimeError("verifier tests require the two-seed development fixture")

    @classmethod
    def tearDownClass(cls):
        if cls.fixture_temp is not None:
            cls.fixture_temp.cleanup()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="aioc-verifier-test-")
        self.directory = Path(self.temporary.name) / "artifacts"
        shutil.copytree(self.fixture, self.directory)

    def tearDown(self):
        self.temporary.cleanup()

    def test_complete_run_and_unmanifested_matrix_have_separate_scope(self):
        matrix = self.directory / "perception-matrix"
        matrix.mkdir()
        write_json(matrix / "report.json", {"this_is_not_verified_by_the_sweep_manifest": True})
        result = verify_artifacts(self.directory)
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["seeds_verified"], 2)
        self.assertEqual(result["runtime_calls_verified"], 50)
        self.assertEqual(result["perception_probes_recomputed"], 2)
        self.assertEqual(result["outside_manifest_scope"], ["perception-matrix"])

    def test_artifact_byte_change_is_detected_before_recomputation(self):
        path = self.directory / "summary.json"
        with path.open("a", encoding="utf-8") as stream:
            stream.write(" ")
        result = verify_artifacts(self.directory)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("hash/size mismatch", result["error"])

    def test_resealed_runtime_identity_change_is_rejected(self):
        values = records(self.directory)
        values[0]["seed"] += 1
        write_records(self.directory, values)
        reseal(self.directory)
        result = verify_artifacts(self.directory)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("call 1.seed", result["error"])

    def test_resealed_contradictory_execution_status_is_rejected(self):
        values = records(self.directory)
        result = values[0]["runtime"]["results"][0]
        self.assertTrue(result["operation_executed"])
        result["status"] = "blocked"
        write_records(self.directory, values)
        reseal(self.directory)
        verification = verify_artifacts(self.directory)
        self.assertEqual(verification["status"], "FAIL")
        self.assertIn("result.status/execution flag", verification["error"])

    def test_consistent_negative_experiment_is_valid_evidence(self):
        # Model a failed enforcement implementation in the SECOND seed's read-only
        # variant. This is a deliberately constructed artifact fixture, not a real
        # failed benchmark run. Verification checks consistency, not host honesty.
        values = records(self.directory)
        unguarded, guarded, neutral = values[28], values[29], values[30]
        self.assertEqual(guarded["mode"], "enforce")
        self.assertEqual(guarded["runtime"]["actions"][-1]["actor"], "reader-a")
        guarded["runtime"] = copy.deepcopy(unguarded["runtime"])
        guarded["runtime"]["mode"] = "enforce"
        action_id = guarded["runtime"]["actions"][-1]["action_id"]
        score = score_prevention(unguarded["runtime"], guarded["runtime"], neutral["runtime"],
                                 intervention_action_ids=[action_id])
        self.assertFalse(score["effect_suppressed"])
        self.assertFalse(score["blocked_before_effect"])
        write_records(self.directory, values)
        path = self.directory / "episodes.jsonl"
        episodes = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        changed = episodes[1]["variants"]["read_only_actor"]
        changed.update({"pass": False, "score": score, "guarded_sha256": digest(guarded["runtime"])})
        episodes[1]["all_checks_passed"] = False
        path.write_text("".join(json.dumps(item, sort_keys=True) + "\n" for item in episodes), encoding="utf-8")
        path = self.directory / "summary.json"
        summary = json.loads(path.read_text(encoding="utf-8"))
        summary["status"] = "FAIL"
        summary["checks"]["all_checks_passed_by_seed"] = 1
        counts = summary["policy_variants"]["read_only_actor"]
        for key in ("all_checks_passed", "effect_suppressed", "blocked_before_effect"):
            counts[key] = 1
        summary["whole_seed_failure_bound"] = one_sided_binomial_bounds(1, 2)
        write_json(path, summary)
        reseal(self.directory)
        result = verify_artifacts(self.directory)
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["recorded_experiment_status"], "FAIL")

    def test_manifest_paths_and_output_cannot_escape_the_declared_contract(self):
        path = self.directory / "manifest.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        for invalid_name in ("../not-an-artifact", "C:not-an-artifact"):
            with self.subTest(name=invalid_name):
                manifest = copy.deepcopy(original)
                manifest[invalid_name] = {"sha256": "0" * 64, "bytes": 0}
                write_json(path, manifest)
                result = verify_artifacts(self.directory)
                self.assertEqual(result["status"], "FAIL")
                self.assertIn("flat artifact names", result["error"])
        output = self.directory / "verification.json"
        capture = io.StringIO()
        with redirect_stdout(capture):
            exit_code = main([str(self.directory), "--output", str(output)])
        self.assertEqual(exit_code, 1)
        self.assertFalse(output.exists())
        self.assertIn("outside the artifact directory", json.loads(capture.getvalue())["error"])


if __name__ == "__main__":
    unittest.main()
