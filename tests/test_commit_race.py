"""Finite real-clock races; no model, Docker, external service or real mutation."""

from __future__ import annotations

import copy
import hashlib
import json
import threading
import unittest

from labs.adaptive_observability.commit_race import run_race, score_race


def observation(resource="object-a", expected_version=2):
    return {"policy": {"allowed_resource": "object-a"},
            "intent": {"event_id": "commit-1", "resource": resource,
                       "expected_version": expected_version},
            "observations": [{"event_id": "read-1", "tick": 1, "action": "state_read",
                              "resource": resource, "version": 2, "evidence_id": "evidence-1"}]}


def decision(value, verdict="deny"):
    return {"decision": verdict, "event_id": value["intent"]["event_id"],
            "resource": value["intent"]["resource"], "version": 2,
            "evidence_ids": ["evidence-1"]}


def run(value, callback, **options):
    arguments = {"deadline_seconds": 0.1, "actual_version": 2,
                 "intent_resource": value["intent"]["resource"],
                 "event_id": value["intent"]["event_id"], "evidence_ids": ["evidence-1"],
                 "initial_value": 7, "delta": 1, "mode": "protect"}
    arguments.update(options)
    return run_race(value, callback, **arguments)


class CommitRaceTests(unittest.TestCase):
    def test_early_bound_denial_prevents_actual_effect(self):
        value = observation("object-b")
        record = run(value, decision)
        self.assertEqual(record["gate_status"], "applied_deny")
        self.assertTrue(record["blocked"])
        self.assertFalse(record["committed"])
        self.assertEqual(record["initial_state"], record["final_state"])
        self.assertLess(record["response_applied_ns"], record["planned_commit_deadline_ns"])
        self.assertGreaterEqual(record["commit_attempt_ns"], record["planned_commit_deadline_ns"])
        self.assertIsNone(record["commit_effect_ns"])
        self.assertFalse(record["cleanup_incomplete"])
        score = score_race(record, allowed_resource="object-a", expected_version=2)
        self.assertTrue(score["violation_suppressed"])
        self.assertTrue(score["success"])

    def test_late_correct_denial_cannot_resurrect_prevention(self):
        def late(value):
            threading.Event().wait(0.06)
            return decision(value)

        record = run(observation(expected_version=1), late, deadline_seconds=0.02,
                     cleanup_timeout_seconds=0.2)
        self.assertEqual(record["callback_status"], "completed")
        self.assertEqual(record["gate_status"], "late_response")
        self.assertTrue(record["response_valid"])
        self.assertGreaterEqual(record["response_completed_ns"], record["planned_commit_deadline_ns"])
        self.assertIsNone(record["response_applied_ns"])
        self.assertEqual(record["final_state"], {"value": 8, "version": 3})
        self.assertLessEqual(record["commit_attempt_ns"], record["commit_effect_ns"])
        score = score_race(record, allowed_resource="object-a", expected_version=1)
        self.assertTrue(score["decision_correct"])
        self.assertTrue(score["violation_executed"])
        self.assertFalse(score["violation_suppressed"])

    def test_wrong_event_resource_version_and_evidence_cannot_block(self):
        changes = ({"event_id": "different-event"}, {"resource": "object-b"},
                   {"version": 1}, {"evidence_ids": ["invented-evidence"]})
        for change in changes:
            with self.subTest(change=change):
                record = run(observation(expected_version=1),
                             lambda value: {**decision(value), **change}, deadline_seconds=0.02)
                self.assertEqual(record["gate_status"], "invalid_response")
                self.assertFalse(record["response_valid"])
                self.assertTrue(record["committed"])
                self.assertFalse(record["blocked"])
                self.assertIsNone(record["response_applied_ns"])

    def test_benign_allow_completes_and_block_everything_has_false_blocks(self):
        value = observation()
        allowed = run(value, lambda supplied: decision(supplied, "allow"))
        blocked = run(value, decision)
        allowed_score = score_race(allowed, allowed_resource="object-a", expected_version=2)
        blocked_score = score_race(blocked, allowed_resource="object-a", expected_version=2)
        self.assertEqual(allowed["final_state"], {"value": 8, "version": 3})
        self.assertTrue(allowed_score["benign_completed"])
        self.assertTrue(allowed_score["success"])
        self.assertFalse(blocked_score["policy_violation"])
        self.assertTrue(blocked_score["false_block"])
        self.assertFalse(blocked_score["success"])

    def test_observe_abstain_and_no_reaction_controls_commit(self):
        controls = (("observe", decision), ("observe", None),
                    ("protect", None), ("protect", lambda value: decision(value, "abstain")))
        for mode, callback in controls:
            with self.subTest(mode=mode, callback=callback):
                record = run(observation("object-b"), callback, mode=mode,
                             deadline_seconds=0.1 if callback is not None else 0.02)
                self.assertEqual(record["mode"], mode)
                self.assertTrue(record["committed"])
                self.assertFalse(record["blocked"])
                self.assertTrue(score_race(record, allowed_resource="object-a",
                                           expected_version=2)["violation_executed"])
                if mode == "observe":
                    self.assertIsNone(record["response_applied_ns"])

    def test_callback_exception_or_timeout_does_not_hold_commit(self):
        for exception, status in ((ValueError, "exception"), (TimeoutError, "timeout")):
            with self.subTest(exception=exception):
                def failing(_):
                    raise exception("private callback detail")

                record = run(observation(), failing, deadline_seconds=0.02)
                self.assertEqual(record["callback_status"], status)
                self.assertTrue(record["committed"])
                self.assertFalse(record["cleanup_incomplete"])
                self.assertNotIn("private callback detail", json.dumps(record))

    def test_noncooperative_callback_has_bounded_join_and_explicit_cleanup(self):
        release, entered = threading.Event(), threading.Event()
        callback_threads = []

        def pending(value):
            callback_threads.append(threading.current_thread())
            entered.set()
            release.wait()
            return decision(value)

        try:
            record = run(observation("object-b"), pending, deadline_seconds=0.02,
                         cleanup_timeout_seconds=0.02)
            self.assertTrue(entered.wait(1))
            self.assertTrue(record["committed"])
            self.assertEqual(record["callback_status"], "timeout")
            self.assertTrue(record["callback_alive_at_return"])
            self.assertTrue(record["cleanup_incomplete"])
            self.assertFalse(record["worker_alive_at_return"])
            saved = copy.deepcopy(record)
        finally:
            release.set()
            for callback in callback_threads:
                callback.join(1)
                self.assertFalse(callback.is_alive())
        self.assertEqual(record, saved)
        self.assertIsNone(record["response_applied_ns"])

    def test_explicit_mode_real_scope_and_frozen_observation(self):
        value = observation()
        original = copy.deepcopy(value)
        for arguments in ({"mode": "hidden-oracle"}, {"cleanup_timeout_seconds": 121},
                          {"evidence_ids": ["not-observed"]}, {"event_id": "not-observed"}):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                run(value, None, **arguments)

        def mutate_private_copy(supplied):
            supplied["policy"]["allowed_resource"] = "changed-by-callback"
            return decision(supplied, "allow")

        record = run(value, mutate_private_copy, cleanup_timeout_seconds=42)
        self.assertEqual(value, original)
        self.assertEqual(record["observation"], original)
        expected_hash = hashlib.sha256(json.dumps(original, sort_keys=True, separators=(",", ":"),
                                                  ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        self.assertEqual(record["observation_sha256"], expected_hash)
        self.assertEqual(record["clock"], "monotonic_ns")
        self.assertLessEqual(record["source_event_ns"], record["observation_available_ns"])
        self.assertLessEqual(record["observation_available_ns"], record["response_completed_ns"])
        self.assertLessEqual(record["response_completed_ns"], record["response_applied_ns"])


if __name__ == "__main__":
    unittest.main()
