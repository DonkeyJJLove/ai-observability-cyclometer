"""Small development fixtures for exact representation, not a held-out study."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from labs.adaptive_observability.engine import generate, observation_projection, replay
from labs.adaptive_observability.metastructure import PersistentMetaState, decode, stateless_encode


def encoded(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def observations(count=24):
    return [{
        "event_id": f"new-observation-{index}", "action": "write", "depends_on": [f"source-{index}"],
        "tenant": "tenant-development", "resource": f"versioned-object-{index}", "version": index,
        "provenance": {"verified": index % 2 == 0, "actor_kind": "automation" if index % 2 == 0 else "unknown",
                       "producer": f"observed-source-{index}"},
        "aliases": {"a.b": index, "a": {"b": index + 1}, "0": "string-key", "": [None, False, 0, 1.0, -0.0, [], {}],
                    "slash/key": "literal/slash", "unicode": "Zażółć 🐴 \ud800"},
        "measurements": {"large_integer": 2 ** 80 + index, "floating_value": 0.125 + index,
                         "false_value": False, "nullable_value": None},
    } for index in range(count)]


def kinds(sequence):
    return [{"action": value, "depends_on": []} for value in sequence]


class MetastructureTests(unittest.TestCase):
    def test_exact_factored_roundtrip_preserves_types_keys_identity_and_provenance(self):
        events = observations()
        original = copy.deepcopy(events)
        state = PersistentMetaState()
        result = state.encode(events)
        self.assertEqual(result["representation"]["format"], "typed-json-frames-v1")
        restored = decode(json.loads(encoded(result["representation"])))
        # Typed canonical JSON catches bool/int, float/int and signed-zero changes
        # that ordinary Python equality could otherwise miss.
        self.assertEqual(encoded(restored), encoded(events))
        self.assertEqual(events, original)
        self.assertEqual([row["event_id"] for row in restored], [row["event_id"] for row in events])
        self.assertEqual([row["version"] for row in restored], list(range(len(events))))
        self.assertEqual(restored[4]["aliases"]["a.b"], 4)
        self.assertEqual(restored[4]["aliases"]["a"]["b"], 5)
        self.assertIs(type(restored[0]["aliases"][""][1]), bool)
        self.assertIs(type(restored[0]["aliases"][""][2]), int)
        self.assertIs(type(restored[0]["aliases"][""][3]), float)
        self.assertFalse(restored[1]["provenance"]["verified"])
        self.assertEqual(result["receipt"]["source_sha256"], hashlib.sha256(encoded(events)).hexdigest())
        self.assertEqual(result["receipt"]["full_source_rows_read"], len(events))
        self.assertEqual(result["receipt"]["source_reads_skipped"], 0)
        self.assertIsNone(result["receipt"]["llm_tokens"])

    def test_scalar_hashes_distinguish_json_numeric_types_and_signed_zero(self):
        values = (True, 1, 1.0, 0.0, -0.0, None)
        hashes = [stateless_encode([{"value": value}])["receipt"]["source_sha256"] for value in values]
        self.assertEqual(len(set(hashes)), len(values))
        for value in values:
            restored = decode(stateless_encode([value])["representation"])
            self.assertEqual(encoded(restored), encoded([value]))

    def test_warm_cache_cannot_hide_dictionary_cost_from_the_baseline(self):
        events = observations()
        state = PersistentMetaState()
        cold = state.encode(events)
        state.update(events)
        checkpoint = state.snapshot()
        warm = state.encode(events)
        baseline = stateless_encode(events)
        self.assertEqual(cold["representation"], warm["representation"])
        self.assertEqual(warm["representation"], baseline["representation"])
        self.assertEqual(state.snapshot(), checkpoint)
        receipt = warm["receipt"]
        self.assertGreater(receipt["dictionary_bytes"], 0)
        self.assertEqual(receipt["representation_bytes"], len(encoded(warm["representation"])))
        self.assertEqual(receipt["representation_bytes"], receipt["dictionary_bytes"]
                         + receipt["occurrences_bytes"] + receipt["envelope_bytes"])
        self.assertFalse(receipt["state_updated"])
        self.assertEqual(receipt["prediction_mode"], "start_checkpoint_then_prefix_learning")
        self.assertGreaterEqual(receipt["cpu_process_ns"], 0)
        self.assertGreaterEqual(receipt["wall_ms"], 0)

    def test_checkpoint_restart_restore_and_atomic_failed_replacement(self):
        state = PersistentMetaState(max_patterns=8)
        state.update(kinds("ABABA"))
        checkpoint = state.snapshot()
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "checkpoint.json"
            receipt = state.checkpoint(path)
            self.assertEqual(receipt["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            restarted = PersistentMetaState.load(path)
            self.assertEqual(restarted.snapshot(), checkpoint)
            expected, actual = state.encode(kinds("BAB")), restarted.encode(kinds("BAB"))
            self.assertEqual(expected["representation"], actual["representation"])
            self.assertEqual(expected["receipt"]["prediction_records"], actual["receipt"]["prediction_records"])
            state.update(kinds("CCCC"))
            before_failure = path.read_bytes()
            with mock.patch("labs.adaptive_observability.metastructure.os.replace", side_effect=OSError("test failure")):
                with self.assertRaises(OSError):
                    state.checkpoint(path)
            self.assertEqual(path.read_bytes(), before_failure)
            self.assertEqual(list(Path(temporary).glob(".meta-*.json.tmp")), [])
            state.restore(checkpoint)
            self.assertEqual(state.snapshot(), checkpoint)
            invalid = copy.deepcopy(checkpoint)
            invalid["schema_version"] = True
            with self.assertRaises(ValueError):
                state.restore(invalid)
            self.assertEqual(state.snapshot(), checkpoint)

    def test_prediction_precedes_current_motif_and_future_suffix(self):
        state = PersistentMetaState()
        prefix = kinds("ABABA")
        records = state.update(prefix)["prediction_records"]
        self.assertTrue(all(row["abstained"] for row in records))
        checkpoint = state.snapshot()
        matching = state.encode(kinds("B"))["receipt"]["prediction_records"][0]
        surprising = state.encode(kinds("C"))["receipt"]["prediction_records"][0]
        self.assertEqual(matching["predicted_motif"], ["B", 0])
        self.assertEqual(surprising["predicted_motif"], matching["predicted_motif"])
        self.assertEqual(matching["past_support"], 2)
        self.assertTrue(matching["prediction_correct"])
        self.assertFalse(surprising["prediction_correct"])
        self.assertTrue(surprising["shape_or_motif_surprise"])
        self.assertEqual(state.snapshot(), checkpoint)
        short = state.encode(kinds("BAB"))["receipt"]["prediction_records"]
        extended = state.encode(kinds("BABZZZ"))["receipt"]["prediction_records"]
        self.assertEqual(short, extended[:len(short)])
        novel = state.encode([{"action": "B", "depends_on": [], "new_field": 1}])["receipt"]["prediction_records"][0]
        self.assertTrue(novel["structural_novelty"])
        self.assertTrue(novel["shape_or_motif_surprise"])

    def test_fixed_checkpoint_and_within_batch_adaptation_are_distinct(self):
        state = PersistentMetaState()
        events = kinds("ABABABAB")
        fixed = state.encode(events, adapt_within_batch=False)
        adapted = state.encode(events)
        self.assertTrue(all(row["abstained"] for row in fixed["receipt"]["prediction_records"]))
        self.assertTrue(any(not row["abstained"] for row in adapted["receipt"]["prediction_records"]))
        self.assertEqual(fixed["representation"], adapted["representation"])
        self.assertEqual(state.snapshot()["seen_events"], 0)
        state.update(kinds("ABABA"))
        checkpoint = state.snapshot()
        fixed = state.encode(kinds("BAB"), adapt_within_batch=False)
        self.assertEqual([row["predicted_motif"][0] for row in fixed["receipt"]["prediction_records"]], list("BAB"))
        self.assertEqual(state.snapshot(), checkpoint)
        with self.assertRaises(ValueError):
            state.encode(events, update=True, adapt_within_batch=False)

    def test_state_eviction_preserves_all_occurrences_and_raw_fallback(self):
        events = observations(12)
        state = PersistentMetaState(max_patterns=1, max_state_bytes=512)
        result = state.encode(events, update=True)
        self.assertGreater(result["receipt"]["evicted_patterns"], 0)
        self.assertLessEqual(len(encoded(state.snapshot())), 512)
        self.assertEqual(encoded(decode(result["representation"])), encoded(events))
        self.assertEqual(PersistentMetaState.from_snapshot(state.snapshot()).snapshot(), state.snapshot())
        tiny = state.encode([{"x": 1}])
        self.assertTrue(tiny["receipt"]["fallback"])
        self.assertEqual(tiny["receipt"]["fallback_reason"], "factoring_not_smaller")
        self.assertEqual(decode(tiny["representation"]), [{"x": 1}])
        disabled = PersistentMetaState(max_patterns=0, max_state_bytes=512)
        disabled.update(events)
        self.assertEqual(disabled.snapshot()["patterns"], [])
        self.assertEqual(disabled.snapshot()["transitions"], [])
        self.assertIsNone(disabled.snapshot()["previous"])

    def test_malformed_representations_and_non_json_input_fail_closed(self):
        valid = {"schema_version": 1, "format": "typed-json-frames-v1", "dictionary": ["i"], "rows": [[0, [1]]]}
        invalid = []
        for residual in ([True], [1.0], [], [1, 2]):
            changed = copy.deepcopy(valid)
            changed["rows"][0][1] = residual
            invalid.append(changed)
        changed = copy.deepcopy(valid)
        changed["rows"][0][0] = True
        invalid.append(changed)
        changed = copy.deepcopy(valid)
        changed["dictionary"] = [["o", [["same", "i"], ["same", "i"]]]]
        changed["rows"] = [[0, [1, 2]]]
        invalid.append(changed)
        for representation in invalid:
            with self.subTest(representation=representation), self.assertRaises(ValueError):
                decode(representation)
        state = PersistentMetaState()
        before = state.snapshot()
        for events in ([{"x": float("nan")}], [{1: "numeric-key"}], [object()], [{"x": (1, 2)}], [{}] * 513):
            with self.subTest(input_type=type(events[0]).__name__), self.assertRaises(ValueError):
                state.encode(events, update=True)
            self.assertEqual(state.snapshot(), before)

    def test_existing_engine_projection_roundtrips_without_private_runtime(self):
        # Seed 0 is an already declared development fixture, not a new trial.
        projection = observation_projection(replay(generate(0, steps=12), seed=0))
        events = projection["events"]
        state = PersistentMetaState()
        result = state.encode(events, update=True)
        self.assertEqual(encoded(decode(result["representation"])), encoded(events))
        self.assertEqual(result["receipt"]["model_calls"], 0)
        self.assertEqual(result["receipt"]["events"], 12)


if __name__ == "__main__":
    unittest.main()
