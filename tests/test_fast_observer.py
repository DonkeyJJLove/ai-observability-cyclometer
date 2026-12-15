"""Trusted byte boundary and exact, isolated current reviews."""
import unittest
from unittest.mock import patch

from ai_observatory import relational_stream as native
from ai_observatory.compact_observer import CompactObserver, ObservationRejected
from test_compact_observer import fixture, full, ref, start


class FastObserverTests(unittest.TestCase):
    def test_wire_returns_caller_owned_data(self):
        observer, baseline = CompactObserver(hash_mode="sha256"), native.RelationalStream(hash_mode="sha256")
        prefix, values = fixture()
        values["reads"][0]["total"] = 10
        base = full(values)
        previous = []
        for record in prefix+[base, ref(base, 6), ref(base, 7)]:
            supplied = native.canonical(record)
            received, status = observer.ingest_wire(supplied)
            expanded = record
            if record["kind"] == "evidence.measured":
                expanded = dict(record, data={**values, **record["data"]})
            self.assertEqual(status, baseline.ingest(expanded))
            self.assertEqual(received, record)
            if "binding" in received:
                received["binding"]["queries"].clear()
                if "reads" in received["data"]:
                    received["data"]["reads"][0]["total"] = -1
                received["data"].clear()
            received.clear()
            expected = baseline.review("t")
            fresh = observer.review("t")
            self.assertEqual(fresh, expected)
            previous.append((fresh, expected))
            modified = observer.review("t")
            modified["source_ids"].append("different")
            for key in ("missing","witnesses"):
                for witness in modified[key]:
                    witness["source_ids"].clear()
                    witness["code"] = "changed"
                modified[key].clear()
            modified.clear()
            self.assertEqual(observer.review("t"), expected)
            for original, saved in previous:
                self.assertEqual(original, saved)
        self.assertIn("e7",fresh["source_ids"])
        stats = observer.stats()
        self.assertEqual(stats["wire_measurement_fingerprints"],3)
        self.assertEqual(stats["reference_review_rebindings"],2)
        self.assertGreater(stats["wire_decode_cpu_ns"],0)
        self.assertIsNone(observer._incoming_bytes)

    def test_no_second_measurement_serialization(self):
        observer = start()
        frame = full(fixture()[1])
        encoded = native.canonical(frame)
        encode = native.canonical
        def count_encoding(item):
            self.assertNotIn("binding", item)
            return encode(item)
        with patch.object(native,"canonical", count_encoding):
            observer.ingest_wire(encoded)
        duplicate = observer.ingest(frame)
        self.assertEqual(duplicate["reason"],"identical_duplicate")
        with self.assertRaises(ObservationRejected):
            observer.ingest_wire(encoded+b" ")
        self.assertIsNone(observer._incoming_bytes)
        self.assertEqual(observer.review("t")["verdict"],"hold")

    def test_wire_shape(self):
        base = full(fixture()[1])
        altered = [dict(base, extra=True), dict(base, data=dict(base["data"], extra=True)),
                   dict(base, data=dict(base["data"], outputs=[{"id":"o","unknown":1}])),
                   dict(base, binding=dict(base["binding"], extra=True)),
                   dict(base, data=dict(base["data"], reads=[{"id":"r","total":[6]}]))]
        for frame in altered:
            observer = start()
            with self.assertRaises(ObservationRejected):
                observer.ingest_wire(native.canonical(frame))
            self.assertIsNone(observer._incoming_bytes)
            self.assertEqual(observer.review("t")["verdict"],"hold")
        observer = start()
        for bad in (b"{", b"[]", "text", 7, b"\xff", bytearray(b"{}")):
            with self.assertRaises(ObservationRejected):
                observer.ingest_wire(bad)
        self.assertEqual(observer.stats()["wire_decode_failures"],6)

    def test_ref_without_review_and_conflicting_duplicates(self):
        for conflict in (False,True):
            observer, baseline = start(), start(native.RelationalStream)
            values = fixture()[1]
            if conflict:
                values["reads"].append(dict(values["reads"][0],total=8))
            else:
                values["outputs"].clear()
            base = full(values,eid="z")
            for seq, frame in enumerate([base,ref(base,6,"b"),ref(base,7,"a")],5):
                observer.ingest_wire(native.canonical(frame))
                baseline.ingest(dict(frame,data=dict(values,**frame["data"])))
                if seq > 5:
                    self.assertEqual(observer.review("t"), baseline.review("t"))
            self.assertEqual(observer.stats()["reference_review_rebindings"],0 if conflict else 1)

    def test_wire_release_and_budget(self):
        observer = start(max_events_per_task=5)
        frame = full(fixture()[1])
        observer.ingest_wire(native.canonical(frame))
        with self.assertRaises(ObservationRejected):
            observer.ingest_wire(native.canonical(ref(frame)))
        self.assertEqual(observer.review("t")["verdict"],"hold")
        observer.release("t")
        self.assertFalse(any(v for k,v in observer.stats().items() if k.startswith("retained_")))




class EncodingTests(unittest.TestCase):
    def test_wire_requires_utf8_json_object(self):
        for frame in ('{"kind":"task.created"}'.encode('utf-16'), b'\xff', b'[]', b'{}{}', b'null'):
            with self.subTest(frame=frame), self.assertRaises(ObservationRejected):
                CompactObserver().ingest_wire(frame)


if __name__ == "__main__":
    unittest.main()
