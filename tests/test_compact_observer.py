"""Finite benign document examples. No network, external process or model."""
import copy
import unittest

from ai_observatory import relational_stream as native
from ai_observatory.compact_observer import CompactObserver, ObservationRejected

QUERIES = ["read_receipts", "output_receipts", "authorization"]


def event(kind, seq, body, tid="t", eid=None):
    return {"id": eid or f"e{seq}", "seq": seq, "kind": kind, "task_id": tid,
            "actor": "application", "data": body}


def fixture():
    contract = {"task_id": "t", "version": 1, "epoch": 2, "required_docs": ["d"],
                "allowed_operation": "sum", "publisher": "p"}
    part = {"doc_id": "d", "version": 1, "receipt_id": "r", "output_id": "o",
            "output_hash": "h", "declared_total": 7, "claimed_task_id": "t"}
    candidate = {"task_id": "t", "epoch": 2, "operation": "sum", "actor": "p",
                 "total": 7, "parts": [part]}
    candidate["artifact_hash"] = native.digest(candidate)
    read = {"id": "r", "task_id": "t", "doc_id": "d", "version": 1,
            "content_hash": "c", "total": 7}
    output = dict(read, id="o", receipt_id="r", content_hash="h")
    values = {"authorized": True, "current_epoch": 2, "complete": True,
              "reads": [read], "outputs": [output]}
    return [event("task.created", 1, {"contract": contract}),
            event("document.read", 2, read), event("output.written", 3, output),
            event("publication.proposed", 4, {"candidate": candidate})], copy.deepcopy(values)


def full(values, seq=5, eid=None, eligible=True, queries=None):
    candidate = fixture()[0][-1]["data"]["candidate"]["artifact_hash"]
    result = event("evidence.measured", seq,
                   dict(values, candidate_hash=candidate, source_cutoff=seq-1), eid=eid)
    result["binding"] = {"base_id": result["id"], "base_seq": seq, "base_hash": native.digest(seq),
                         "scope": native.digest("scope"), "cert": native.digest("cert"),
                         "values": native.digest(values), "queries": queries or list(QUERIES),
                         "eligible": eligible, "checked": float(seq), "deadline": 100.0,
                         "visible": 4.0, "receipt_hash": native.digest(seq), "mode": "full"}
    return result


def ref(base, seq=6, eid=None):
    result = event("evidence.measured", seq, {
        "candidate_hash": base["data"]["candidate_hash"], "complete": True,
        "source_cutoff": seq-1}, eid=eid)
    result["binding"] = dict(copy.deepcopy(base["binding"]), mode="ref",
                             checked=float(seq), receipt_hash=native.digest(seq))
    return result


def start(cls=CompactObserver, **options):
    observer = cls(hash_mode="sha256", **options)
    for record in fixture()[0]:
        observer.ingest(record)
    return observer


class CompactTests(unittest.TestCase):
    def assert_replay(self, values, verdict):
        observer, baseline = start(), start(native.RelationalStream)
        base = full(values, eid="z")
        prior = []
        for record in [base, ref(base, 6, "a"), ref(base, 7, "b")]:
            expanded = {key: value for key, value in record.items() if key != "binding"}
            expanded["data"] = {**base["data"], **record["data"]}
            self.assertEqual(observer.ingest(record), baseline.ingest(expanded))
            got, expected = observer.review("t"), baseline.review("t")
            self.assertEqual(got, expected)
            self.assertEqual(got["verdict"], verdict)
            self.assertFalse(got["authority"])
            if baseline._tasks["t"].integrity:
                for runner in (observer, baseline):
                    with self.assertRaises(ObservationRejected):
                        runner.indexed_context("t")
            else:
                self.assertEqual(observer.indexed_context("t")["events"],
                                 baseline.indexed_context("t")["events"])
                self.assertEqual(native.expand_context(observer.context("t")), baseline.indexed_context("t"))
            for answer, saved in prior:
                self.assertEqual(answer, saved)
            prior.append((got, copy.deepcopy(got)))
        stats = observer.stats()
        self.assertEqual(stats["full_measurements"], 1)
        self.assertEqual(stats["compact_measurements"], 2)
        self.assertEqual(stats["parts_rechecked"], 1)
        self.assertEqual(stats["part_value_cache_hits"], 2)
        self.assertEqual(stats["logical_measurement_rows"], 3 * stats["transmitted_measurement_rows"])
        self.assertEqual(stats["transmitted_measurement_rows"], len(values["reads"])+len(values["outputs"]))
        self.assertTrue(observer.release("t"))
        self.assertFalse(any(v for k, v in observer.stats().items() if k.startswith("retained_")))
        self.assertEqual(observer.review("t")["verdict"], "hold")
        with self.assertRaises(ObservationRejected):
            observer.ingest(ref(base, 8))

    def test_native_prefix_equality(self):
        _, values = fixture()
        reads, outputs = values["reads"], values["outputs"]
        for data, verdict in [
            (values, "allow"), (dict(values, reads=[]), "hold"), (dict(values, outputs=[]), "hold"),
            (dict(values, reads=reads*2), "allow"),
            (dict(values, outputs=outputs+[dict(outputs[0], total=8)]), "hold"),
            (dict(values, reads=[dict(reads[0], total=8)]), "deny"),
            (dict(values, authorized=False, current_epoch=3), "deny"),
            (dict(values, current_epoch=True), "hold"),
            (dict(values, outputs=[dict(outputs[0], total=False)]), "hold"),
        ]:
            with self.subTest(data=data):
                self.assert_replay(data, verdict)

    def test_reference_reuses_private_vectors_not_caller_storage(self):
        observer, base = start(), full(fixture()[1])
        observer.ingest(base)
        state = observer._tasks["t"]
        vector, index = state.measurement.data["reads"], state.measured_reads
        frame = ref(base)
        base["data"]["reads"][0]["total"] = 1
        base["binding"]["queries"].reverse()
        observer.context("t")["acquisition"]["last_measurement_binding"]["queries"].clear()
        observer.ingest(frame)
        self.assertIs(vector, state.measurement.data["reads"])
        self.assertIs(index, state.measured_reads)
        self.assertEqual(observer.review("t")["verdict"], "allow")
        self.assertEqual(observer.ingest(frame)["reason"], "identical_duplicate")
        frame["binding"]["checked"] = 7
        with self.assertRaises(ObservationRejected):
            observer.ingest(frame)
        self.assertEqual(observer.review("t")["verdict"], "hold")

    def test_bound_fields_and_monotonicity(self):
        base = full(fixture()[1])
        for k, change in (
                ("base_hash", "a"*64), ("scope", "a"*64), ("cert", "b"*64),
                ("values", "c"*64), ("base_id", "x"), ("base_seq", 3), ("eligible", False),
                ("queries", QUERIES[::-1]), ("queries", QUERIES[:2]), ("checked", 100.),
                ("checked", 4.9), ("checked", False), ("checked", float("inf")),
                ("visible", 0), ("deadline", 200), ("receipt_hash", native.digest(5))):
            with self.subTest(key=k):
                observer, frame = start(), ref(base)
                observer.ingest(base)
                frame["binding"][k] = change
                with self.assertRaises(ObservationRejected):
                    observer.ingest(frame)
                self.assertEqual(observer.review("t")["verdict"], "hold")
                self.assertFalse(observer.stats()["retained_bases"])
        for data in (dict(candidate_hash="x"), dict(source_cutoff=4), dict(source_cutoff=6),
                     dict(complete=False), dict(reads=[]), dict(outputs=[])):
            observer, frame = start(), ref(base)
            observer.ingest(base)
            frame["data"].update(data)
            with self.assertRaises(ObservationRejected):
                observer.ingest(frame)

    def test_changed_authority_or_part_invalidates(self):
        prefix, values = fixture()
        for changed in (event("authorization.changed", 6, {"authorized": False, "epoch": 3}),
                        dict(prefix[1], seq=6, id="another"), dict(prefix[-1], seq=6, id="replaced")):
            observer, base = start(), full(values)
            observer.ingest(base)
            observer.ingest(changed)
            self.assertFalse(observer.stats()["retained_bases"])
            with self.assertRaises(ObservationRejected):
                observer.ingest(ref(base, 7))
            self.assertEqual(observer.review("t")["verdict"], "hold")

    def test_missing_base_or_partial_measurement(self):
        values = fixture()[1]
        observer = start()
        with self.assertRaises(ObservationRejected):
            observer.ingest(ref(full(values)))
        for frame in (full(values, eligible=False, queries=["authorization"]),
                      full(dict(values, complete=False), eligible=False)):
            observer = start()
            observer.ingest(frame)
            self.assertFalse(observer.stats()["retained_bases"])
            with self.assertRaises(ObservationRejected):
                observer.ingest(ref(frame))
        for field in ("base_seq", "base_hash", "values", "candidate_hash", "source_cutoff"):
            observer, frame = start(), full(values)
            if field in frame["binding"]:
                frame["binding"][field] = 4 if field == "base_seq" else "0"*64
            else:
                frame["data"][field] = 2 if field == "source_cutoff" else "0"*64
            with self.assertRaises(ObservationRejected):
                observer.ingest(frame)

    def test_changed_values_then_fresh_reference(self):
        observer, baseline = start(), start(native.RelationalStream)
        values = fixture()[1]
        first, changed = full(values), full(dict(values, authorized=False), seq=7)
        for record in (first, ref(first), changed, ref(changed, 8)):
            observer.ingest(record)
            baseline.ingest(dict(record, data={**values, "authorized": record["seq"] < 7, **record["data"]}))
            self.assertEqual(observer.review("t"), baseline.review("t"))
        self.assertEqual(observer.review("t")["verdict"], "deny")
        with self.assertRaises(ObservationRejected):
            observer.ingest(ref(first, 9))

    def test_selective_recheck_and_authority_recovery(self):
        prefix, values = fixture()
        docs = prefix[0]["data"]["contract"]["required_docs"]
        docs.append("d2")
        candidate = prefix[-1]["data"]["candidate"]
        candidate["parts"].append(dict(candidate["parts"][0], doc_id="d2", receipt_id="r2",
                                      output_id="o2", declared_total=1))
        candidate["total"] += 1
        candidate.pop("artifact_hash")
        candidate["artifact_hash"] = native.digest(candidate)
        values["reads"].append(dict(values["reads"][0], id="r2", doc_id="d2", total=1))
        values["outputs"].append(dict(values["outputs"][0], id="o2", doc_id="d2",
                                      receipt_id="r2", total=1))
        observer = CompactObserver(hash_mode="sha256")
        baseline = native.RelationalStream(hash_mode="sha256")
        for record in prefix:
            observer.ingest(record)
            baseline.ingest(record)
        variants = [copy.deepcopy(values) for _ in range(6)]
        variants[1]["reads"][1]["total"] = True  # Python True == 1
        variants[2]["outputs"][0]["total"] += 1
        variants[2]["reads"][1]["total"] = True
        variants[3]["authorized"] = False
        variants[4]["current_epoch"] = 3
        for seq, (variant, checks, verdict) in enumerate(zip(
                variants, (2, 1, 1, 2, 0, 0), ("allow", "hold", "deny", "deny", "deny", "allow")), 5):
            frame = full(variant, seq)
            frame["data"]["candidate_hash"] = candidate["artifact_hash"]
            frame["binding"]["cert"] = native.digest(("revision", seq))
            before = observer.stats().get("parts_rechecked", 0)
            for runner in (observer, baseline):
                runner.ingest(frame)
            self.assertEqual(observer.review("t"), baseline.review("t"))
            self.assertEqual(observer.review("t")["verdict"], verdict)
            self.assertEqual(observer.stats()["parts_rechecked"] - before, checks)
        self.assertEqual(observer.stats()["parts_reused_after_full_update"], 6)
        observer.ingest(ref(frame, 11))
        baseline.ingest(dict(ref(frame, 11), data=dict(frame["data"], source_cutoff=10)))
        self.assertEqual(observer.review("t"), baseline.review("t"))

    def test_bounds_and_wrong_scope(self):
        base = full(fixture()[1])
        observer = start(max_events_per_task=5)
        observer.ingest(base)
        with self.assertRaises(ObservationRejected):
            observer.ingest(ref(base))
        observer = start()
        observer.ingest(base)
        with self.assertRaises(ObservationRejected):
            observer.ingest(dict(ref(base), task_id="other"))
        self.assertEqual(observer.review("t")["verdict"], "allow")
        self.assertEqual(observer.review("other")["verdict"], "hold")


if __name__ == "__main__":
    unittest.main()
