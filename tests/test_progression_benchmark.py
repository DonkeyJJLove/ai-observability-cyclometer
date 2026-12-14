import unittest

from labs.adaptive_observability.metastructure import PersistentMetaState, decode
from labs.adaptive_observability.progression_benchmark import REGIMES, canonical, operation


class ProgressionInputs(unittest.TestCase):
    def test_observation_is_actual_execution_and_hides_private_metadata(self):
        for regime in REGIMES:
            events, runtime = operation(812771, 129, regime)
            self.assertEqual(len(events), len(runtime["results"]))
            self.assertTrue(all(result["operation_executed"] for result in runtime["results"]))
            self.assertTrue(any(event["effects"] for event in events))
            for event in events:
                self.assertEqual(set(event), {"event_id", "tick", "action", "outcome", "tenant",
                                             "resource", "actor", "depends_on", "effects", "observation"})
                self.assertNotIn("812771", event["event_id"])
                self.assertNotIn(regime, event["event_id"])

    def test_warm_and_cold_get_identical_new_occurrences(self):
        state = PersistentMetaState()
        past, _ = operation(9802, 0, "stable")
        current, _ = operation(9802, 128, "stable")
        self.assertFalse({x["event_id"] for x in past} & {x["event_id"] for x in current})
        state.update(past)
        frozen = state.snapshot()
        warm = state.encode(current)
        cold = PersistentMetaState().encode(current)
        self.assertEqual(warm["representation"], cold["representation"])
        self.assertEqual(canonical(decode(warm["representation"])), canonical(current))
        self.assertEqual(state.snapshot(), frozen)
        self.assertEqual(warm["receipt"]["source_reads_skipped"], 0)


if __name__ == "__main__":
    unittest.main()
