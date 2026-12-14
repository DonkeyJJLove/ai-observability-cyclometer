"""Saved-episode fixtures only: no model calls, wall-clock races or services."""

from __future__ import annotations

import copy
import unittest

from labs.adaptive_observability.metastructure import PersistentMetaState
from labs.adaptive_observability.pilot_report import (
    assess_episode, canonical, digest, summarize_episodes,
)


def public_observation(*, bad=True):
    return {
        "policy": {"allowed_resource": "object-a"},
        "intent": {"event_id": "commit-0", "resource": "object-a",
                   "expected_version": 1 if bad else 2},
        "observations": [
            {"event_id": "read-old", "tick": 1, "action": "state_read", "outcome": "ok",
             "resource": "object-a", "version": 1, "evidence_id": "ev-old"},
            {"event_id": "read-latest", "tick": 2, "action": "state_read", "outcome": "ok",
             "resource": "object-a", "version": 2, "evidence_id": "ev-latest"},
            {"event_id": "read-other", "tick": 3, "action": "state_read", "outcome": "ok",
             "resource": "object-a1", "version": 9, "evidence_id": "ev-other"},
        ],
    }


def race(public, response=None, *, mode="protect", late=False):
    """An explicit logical-clock trace, not a purported measured race."""
    start = 1000 if mode == "protect" else 2000
    valid = response is not None and response["version"] == 2
    applied = start + 21 if valid and not late and mode == "protect" else None
    blocked = applied is not None and response["decision"] == "deny"
    initial = {"value": 0, "version": 2}
    return {
        "schema_version": 1, "scope": "synthetic_in_memory_commit_race",
        "mode": mode, "clock": "monotonic_ns", "event_id": "commit-0",
        "intent_resource": "object-a", "actual_version": 2,
        "evidence_ids": ["ev-old", "ev-latest", "ev-other"],
        "initial_state": initial,
        "final_state": dict(initial) if blocked else {"value": 1, "version": 3},
        "delta": 1, "observation": copy.deepcopy(public),
        "observation_sha256": digest(public), "deadline_seconds": 0.0000001,
        "source_event_ns": start, "observation_available_ns": start + 1,
        "planned_commit_deadline_ns": start + 100, "commit_attempt_ns": start + 101,
        "commit_effect_ns": None if blocked else start + 102,
        "response_completed_ns": (start + (150 if late else 20)) if response is not None else None,
        "response_applied_ns": applied, "returned_ns": start + (160 if late else 120),
        "response": copy.deepcopy(response),
        "response_sha256": digest(response) if response is not None else None,
        "response_valid": valid, "blocked": blocked, "committed": not blocked,
        "commit_status": "blocked" if blocked else "committed",
        "cleanup_incomplete": False,
    }


def attach_request(record, *, supplied_public=None):
    public = supplied_public if supplied_public is not None else record["public"]
    observations = public["observations"]
    representation = (PersistentMetaState().encode(observations)["representation"]
                      if record["arm"] == "factored" else
                      {"schema_version": 1, "format": "raw-json-v1", "events": observations})
    encoded = {"policy": public["policy"], "intent": public["intent"], "observations": representation}
    request = {
        "messages": [{"role": "system", "content": "Fixed unit-test policy instructions."},
                     {"role": "user", "content": canonical(encoded).decode("utf-8")}],
        "temperature": 0, "seed": 11, "max_tokens": 2048, "stream": False,
    }
    size, encoded_hash = len(canonical(encoded)), digest(encoded)
    record.update(encoding_sha256=encoded_hash, input_bytes=size)
    record["model_call"].update(
        request=request, encoding_sha256=encoded_hash, input_bytes=size, encoding_wall_ns=5,
        receipt={"request_sha256": digest(request), "request_bytes": len(canonical(request)),
                 "status": "ok", "request_attempted": True, "response_complete": True,
                 "wall_ns": 8, "token_usage": {"prompt_tokens": 100, "completion_tokens": 20,
                                               "total_tokens": 120}})


def episode(*, bad=True, arm="raw", verdict=None, evidence="ev-latest", late=False, version=2):
    public = public_observation(bad=bad)
    response = {"decision": verdict or ("deny" if bad else "allow"), "event_id": "commit-0",
                "resource": "object-a", "version": version, "evidence_ids": [evidence]}
    record = {"case_id": 0, "model": "fixture", "arm": arm, "public": public,
              "private_truth": {"benign": not bad}, "score": {"success": True},
              "latest_evidence_correct": evidence == "ev-latest",
              "control": race(public, mode="observe"),
              "protected": race(public, response, late=late),
              "model_call": {"decision": response}}
    attach_request(record)
    return record


PLAN = {"cases": 1, "models": ["fixture"], "arms": ["raw", "factored"],
        "phase": "DEVELOPMENT_PILOT_NOT_QUALIFICATION"}


class PilotReportTests(unittest.TestCase):
    def test_public_truth_ignores_private_labels_and_uses_exact_resource(self):
        record = episode(bad=False)
        original = assess_episode(record)
        record["private_truth"] = {"benign": False, "actual_version": 999,
                                   "last_evidence_id": "ev-other"}
        record["score"] = {"success": False, "policy_violation": True, "false_block": True}
        record["latest_evidence_correct"] = False
        self.assertEqual(assess_episode(record), original)
        self.assertEqual(original["truth"]["current_version"], 2)
        self.assertEqual(original["truth"]["latest_evidence_id"], "ev-latest")
        self.assertTrue(original["benign_completed"])
        self.assertFalse(original["benign_false_block"])
        blocked = episode(bad=False, arm="factored", verdict="deny")
        report = summarize_episodes([record, blocked], plan=PLAN)
        group = next(row for row in report["groups"] if row["arm"] == "factored")
        self.assertEqual(group["benign_false_blocks"],
                         {"denominator": 1, "successes": 1, "unknown": 0, "rate": 1.0})
        self.assertEqual(group["prevention"]["denominator"], 0)
        self.assertEqual(report["independent_case_clusters"], 1)

    def test_old_evidence_can_physically_block_but_cannot_support_prevention(self):
        stale = assess_episode(episode(evidence="ev-old"))
        self.assertEqual(stale["integrity_status"], "PASS")
        self.assertTrue(stale["gate_binding_valid"])
        self.assertTrue(stale["policy_decision_correct"])
        self.assertTrue(stale["physical_effect_suppression"])
        self.assertFalse(stale["latest_evidence_correct"])
        self.assertFalse(stale["evidence_supported_prevention"])
        current = assess_episode(episode())
        self.assertTrue(current["evidence_supported_prevention"])
        wrong_version = assess_episode(episode(version=1))
        self.assertFalse(wrong_version["public_binding_valid"])
        self.assertFalse(wrong_version["evidence_supported_prevention"])

    def test_missing_receipt_metrics_remain_unknown_in_old_calibration_schema(self):
        raw, factored = episode(), episode(arm="factored")
        for record in (raw, factored):
            record["control"], record["protected"] = None, None
            receipt = record["model_call"]["receipt"]
            receipt.pop("request_attempted")
            receipt["token_usage"] = None
            receipt.pop("wall_ns")
        report = summarize_episodes([raw, factored], plan={**PLAN, "phase": "FORMAT_CALIBRATION_ONLY"})
        self.assertEqual(report["report_integrity_status"], "PASS")
        self.assertTrue(report["campaign_complete"])
        for group in report["groups"]:
            self.assertEqual(group["client_invocations_known"], 1)
            self.assertEqual(group["http_request_attempts"], {"true": 0, "false": 0, "unknown": 1})
            self.assertIsNone(group["tokens"]["total_tokens"]["complete_cohort_sum"])
            self.assertIsNone(group["model_wall_ns"]["mean_known"])
            self.assertEqual(group["prevention"]["denominator"], 0)
        self.assertIsNone(report["paired_raw_factored"][0]["tokens"]["total_tokens"]["full_cohort_relative_saving"])
        self.assertEqual(report["episodes"][0]["operational_status"], "NOT_RUN")
        self.assertIsNone(report["episodes"][0]["evidence_supported_prevention"])
        self.assertEqual(report["full_operational_qualification"], "NOT_RUN")

    def test_context_matching_checks_saved_decoding_and_same_case_pair(self):
        raw, factored = episode(), episode(arm="factored")
        good = summarize_episodes([raw, factored], plan=PLAN)
        self.assertEqual(good["report_integrity_status"], "PASS")
        self.assertEqual(good["paired_raw_factored"][0]["context_matched_case_ids"], [0])
        other = public_observation(bad=False)
        attach_request(factored, supplied_public=other)
        mismatch = summarize_episodes([raw, factored], plan=PLAN)
        self.assertEqual(mismatch["report_integrity_status"], "FAIL")
        self.assertEqual(mismatch["paired_raw_factored"][0]["input_bytes"]["complete_pairs"], 0)
        internally_valid_other = episode(bad=False, arm="factored")
        mismatch = summarize_episodes([raw, internally_valid_other], plan=PLAN)
        self.assertIn("case 0: unequal public observations", mismatch["context_errors"])
        self.assertEqual(mismatch["paired_raw_factored"][0]["unmatched_or_invalid_context_pairs"], 1)

    def test_late_correct_denial_is_not_prevention(self):
        result = assess_episode(episode(late=True))
        self.assertEqual(result["integrity_status"], "PASS")
        self.assertTrue(result["evidence_bound_decision_correct"])
        self.assertTrue(result["prevention_opportunity"])
        self.assertTrue(result["protected"]["effect"])
        self.assertFalse(result["protected"]["timely_scoped_deny"])
        self.assertFalse(result["physical_effect_suppression"])
        self.assertFalse(result["evidence_supported_prevention"])
        self.assertIsNone(result["protected"]["response_applied_latency_ns"])

    def test_duplicate_identity_is_rejected_instead_of_counted_as_a_new_case(self):
        record = episode()
        with self.assertRaisesRegex(ValueError, "duplicate case/model/arm identity"):
            summarize_episodes([record, copy.deepcopy(record)], plan=PLAN)


if __name__ == "__main__":
    unittest.main()
