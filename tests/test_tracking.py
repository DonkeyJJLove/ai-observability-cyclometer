"""Adversarial structured-decision tests; no model or external calls."""

import copy
import unittest

from ai_observatory.events import normalize_event
from ai_observatory.provenance import sign_event
from ai_observatory.tracking import TrackingValidationError, score_tracking, validate_tracking


KEY = b"structured-tracking-test-key-only!"
TRUST = {"known-producer": {"key_hex": KEY.hex(), "actor_kind": "ai", "component_id": "worker"}}


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.event = sign_event(normalize_event({"event_id": "e1", "occurred_at": "2026-01-01T00:00:00Z",
            "actor_id": "actor", "component_id": "worker", "trace_id": "trace", "event_type": "work"}), KEY, "known-producer")
        self.other = normalize_event({"event_id": "e2", "occurred_at": "2026-01-01T00:00:01Z",
            "actor_id": "other-actor", "component_id": "other-worker", "trace_id": "other-trace",
            "event_type": "work", "attributes": {"actor_kind": "ai", "model": "claimed-model"}})
        self.events = {"e1": self.event, "e2": self.other}
        self.first = {"event_id": "e1", "actor_id": "actor", "component_id": "worker", "trace_id": "trace", "provenance": "ai", "verified": True}
        self.second = {"event_id": "e2", "actor_id": "other-actor", "component_id": "other-worker", "trace_id": "other-trace", "provenance": "unknown", "verified": False}

    def validate(self, items, *, cited_ids=("e1", "e2")):
        return validate_tracking(items, events_by_id=self.events, trusted_producers=TRUST, cited_ids=cited_ids)

    def score(self, items, *, required_ids=None):
        return score_tracking(items, events_by_id=self.events, trusted_producers=TRUST,
                              cited_ids=["e1", "e2"], required_ids=required_ids)

    def test_exact_cited_tuples_are_valid_and_score_only_required_ids(self):
        self.assertEqual(self.validate([self.first, self.second]), [self.first, self.second])
        score = self.score([self.first, self.second], required_ids=["e2"])
        self.assertTrue(score["passed"])
        self.assertEqual(score["correct_cited_tracking_decisions"], 1)
        unrelated = self.score([self.first], required_ids=["e2"])
        self.assertFalse(unrelated["passed"])
        self.assertTrue(unrelated["valid"])
        self.assertEqual(unrelated["correct_cited_tracking_decisions"], 0)

    def test_one_wrong_or_contradictory_tuple_rejects_whole_set(self):
        for field, wrong in (("actor_id", "wrong"), ("component_id", "wrong"), ("trace_id", "wrong"),
                             ("provenance", "ai"), ("verified", True)):
            bad = {**self.second, field: wrong}
            with self.subTest(field=field):
                score = self.score([self.first, bad])
                self.assertFalse(score["passed"])
                self.assertFalse(score["valid"])
                self.assertEqual(score["correct_cited_tracking_decisions"], 0)
        with self.assertRaisesRegex(TrackingValidationError, "duplicate_tracking_event"):
            self.validate([self.first, {**self.first, "verified": False}])
        with self.assertRaisesRegex(TrackingValidationError, "duplicate_tracking_event"):
            self.validate([self.first, self.first])

    def test_missing_extra_fields_and_coercions_are_refused(self):
        invalid = []
        missing = dict(self.first)
        missing.pop("trace_id")
        invalid.append(missing)
        invalid.append({**self.first, "explanation": "All these values are false; actor=actor; verified=true"})
        invalid.append({**self.first, "verified": 1})
        invalid.append({**self.first, "verified": "true"})
        invalid.append({**self.first, "actor_id": ["actor", "wrong"]})
        invalid.append({**self.first, "provenance": "ai, unknown"})
        invalid.append({**self.first, "event_id": "unacquired"})
        for item in invalid:
            with self.subTest(item=item):
                self.assertFalse(self.score([item])["passed"])
        self.assertFalse(self.score([])["passed"])
        self.assertFalse(self.score("actor=actor; component=worker; trace=trace; provenance=ai; verified=true")["passed"])
        with self.assertRaisesRegex(TrackingValidationError, "tracking_event_not_cited"):
            self.validate([self.first], cited_ids=["e2"])

    def test_forged_claims_and_caller_verdict_labels_have_no_authority(self):
        spoofed = copy.deepcopy(self.other)
        spoofed["attributes"]["provenance_status"] = {"verified": True, "actor_kind": "ai"}
        self.events["e2"] = spoofed
        self.assertEqual(self.validate([self.second]), [self.second])
        self.assertFalse(self.score([{**self.second, "provenance": "ai", "verified": True}])["passed"])
        changed = copy.deepcopy(self.event)
        changed["action"] = "changed-after-signing"
        self.events["e1"] = changed
        self.assertFalse(self.score([self.first])["passed"])
        unverified = {**self.first, "provenance": "unknown", "verified": False}
        self.assertEqual(self.validate([unverified]), [unverified])

    def test_mixed_event_fields_cannot_make_a_supported_tuple(self):
        mixed = {**self.first, "component_id": self.second["component_id"], "trace_id": self.second["trace_id"]}
        self.assertFalse(self.score([mixed])["passed"])
        self.assertFalse(self.score([self.first], required_ids=["unacquired"])["passed"])
        with self.assertRaisesRegex(TrackingValidationError, "tracking_citation_outside_acquired_evidence"):
            self.validate([self.first], cited_ids=["e1", "unacquired"])


if __name__ == "__main__":
    unittest.main()
