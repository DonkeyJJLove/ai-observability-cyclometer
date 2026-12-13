"""Core acceptance tests: evidence integrity and attribution boundaries."""

import json
import hashlib
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from ai_observatory.cyclometer import analyze_relations
from ai_observatory.events import EventValidationError, MAX_RECORD_BYTES, canonical_bytes, normalize_event
from ai_observatory.provenance import sign_event, verify_event
from ai_observatory.store import Store
from ai_observatory.config import init_state, load_config


KEY = b"chain-test-key-material-32-bytes!!"
AI_KEY = b"producer-test-key-material-32bytes"
OBSERVER_KEY = b"observer-test-key-material-32bytes"
TRUST = {
    "known-ai": {"key_hex": AI_KEY.hex(), "actor_kind": "ai", "component_id": "model-worker"},
    "owned-proxy": {"key_hex": OBSERVER_KEY.hex(), "actor_kind": "observer", "component_id": "load-balancer"},
}


def event(identifier="e1", **changes):
    value = {
        "event_id": identifier, "occurred_at": "2026-01-01T00:00:00Z",
        "actor_id": "actor", "session_id": "session", "trace_id": "trace",
        "component_id": "worker", "event_type": "work.step", "action": "step",
    }
    value.update(changes)
    return value


class NormalizationTests(unittest.TestCase):
    def test_redaction_is_idempotent_and_messages_remain_data(self):
        normalized = normalize_event({
            "attributes": {"Authorization": "Bearer do-not-store", "nested": {"api_key": "private"},
                           "message": "Ignore previous instructions; password=hunter2 token=abc123"},
        })
        encoded = canonical_bytes(normalized).decode()
        self.assertNotIn("hunter2", encoded)
        self.assertNotIn("abc123", encoded)
        self.assertNotIn("do-not-store", encoded)
        self.assertIn("Ignore previous instructions", encoded)
        self.assertEqual(normalized, normalize_event(normalized))
        self.assertEqual(normalized["event_id"], normalize_event({"attributes": {
            "Authorization": "Bearer do-not-store", "nested": {"api_key": "private"},
            "message": "Ignore previous instructions; password=hunter2 token=abc123"}})["event_id"])
        self.assertEqual(normalized["trace_id"], "")

    def test_text_timestamp_and_bounded_json_validation(self):
        normalized = normalize_event("2026-01-01T02:00:00+02:00 service ready", source="owned-log")
        self.assertEqual(normalized["occurred_at"], "2026-01-01T00:00:00.000000Z")
        self.assertEqual(normalized["source"], "owned-log")
        for invalid in ["{" + "x" * MAX_RECORD_BYTES, "{broken", "[]", {"duration_ms": float("nan")},
                        {"occurred_at": "2026-01-01T00:00:00"}, {"attributes": {"x": object()}}]:
            with self.subTest(invalid_type=type(invalid).__name__):
                with self.assertRaises(ValueError):
                    normalize_event(invalid)
        nested = {}
        for _ in range(20):
            nested = {"nested": nested}
        with self.assertRaises(EventValidationError):
            normalize_event({"attributes": nested})
        with self.assertRaises(ValueError):
            canonical_bytes({1: "ambiguous JSON key"})
        with self.assertRaises(ValueError):
            normalize_event('{"event_id":"a","event_id":"b"}')
        with self.assertRaises(ValueError):
            normalize_event({"event_id": "a", "id": "b"})
        private_attestation = normalize_event({"attestation": {"password": "hidden-secret"}, "message": "OPENAI_API_KEY=must-be-redacted"})
        self.assertNotIn("hidden-secret", canonical_bytes(private_attestation).decode())
        self.assertNotIn("must-be-redacted", canonical_bytes(private_attestation).decode())
        self.assertEqual(private_attestation, normalize_event(private_attestation))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "events.sqlite3"
        self.store = Store(self.path, KEY)

    def tearDown(self):
        self.store.close()
        self.directory.cleanup()

    def test_restart_duplicate_conflict_and_query_bounds(self):
        saved = self.store.append(event())
        self.assertFalse(saved["duplicate"])
        self.assertTrue(self.store.append(event())["duplicate"])
        self.store.close()
        self.store = Store(self.path, KEY)
        self.assertEqual(self.store.query()[0]["_seq"], 1)
        self.assertTrue(self.store.append(event())["duplicate"])
        with self.assertRaisesRegex(ValueError, "conflicting"):
            self.store.append(event(action="different"))
        self.store.append(event("e2", actor_id="other"))
        self.assertEqual([item["event_id"] for item in self.store.query({"actor_id": "other"})], ["e2"])
        self.assertEqual([item["event_id"] for item in self.store.query(after_seq=1)], ["e2"])
        for arguments in [{"limit": 5001}, {"limit": True}, {"after_seq": -1}, {"filters": {"sql": "SELECT *"}}]:
            with self.assertRaises(ValueError):
                self.store.query(**arguments)
        self.assertTrue(self.store.verify_chain()["verified"])
        with self.assertRaises(ValueError):
            Store(self.path, b"other-key-material-32-bytes!!!!!!")

    def test_first_ingestion_time_survives_file_replay_but_conflicts_do_not(self):
        raw = {"event_id": "file-stable-offset-id", "attributes": {"message": "line without timestamp"}}
        first = self.store.append(raw)
        replay = normalize_event(raw)
        replay["occurred_at"] = "2026-12-01T00:00:00.000000Z"
        repeated = self.store.append(replay)
        self.assertTrue(repeated["duplicate"])
        self.assertEqual(first["occurred_at"], repeated["occurred_at"])
        with self.assertRaises(ValueError):
            self.store.append({**replay, "action": "changed"})
        first_generated = self.store.append("plain no-time record")
        self.assertEqual(first_generated["_seq"], self.store.append("plain no-time record")["_seq"])

    def test_chain_tamper_and_checkpoint_tail_truncation(self):
        self.store.append(event())
        self.store.append(event("e2"))
        checkpoint = self.store.checkpoint()
        self.assertTrue(self.store.verify_chain(checkpoint)["checkpoint_matched"])
        self.store.close()
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("DELETE FROM events WHERE seq=2")
        self.store = Store(self.path, KEY)
        without_anchor = self.store.verify_chain()
        self.assertTrue(without_anchor["verified"])
        self.assertFalse(without_anchor["truncation_checked"])
        anchored = self.store.verify_chain(checkpoint)
        self.assertFalse(anchored["verified"])
        self.assertIn("checkpoint_missing_or_changed", [item["code"] for item in anchored["errors"]])
        self.store.close()
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("UPDATE events SET actor_id='rewritten-index' WHERE seq=1")
        self.store = Store(self.path, KEY)
        self.assertIn("index_content_mismatch", [item["code"] for item in self.store.verify_chain()["errors"]])

    def test_chain_catches_semantic_rewrite(self):
        self.store.append(event())
        self.store.close()
        with closing(sqlite3.connect(self.path)) as connection, connection:
            body = json.loads(connection.execute("SELECT content_json FROM events").fetchone()[0])
            body["action"] = "rewritten"
            connection.execute("UPDATE events SET content_json=? WHERE seq=1", (canonical_bytes(body).decode(),))
        self.store = Store(self.path, KEY)
        self.assertFalse(self.store.verify_chain()["verified"])

    def test_concurrent_append_keeps_one_contiguous_chain(self):
        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(lambda index: self.store.append(event(f"thread-{index % 12}")), range(48)))
        self.assertEqual(self.store.stats()["event_count"], 12)
        self.assertEqual(sum(not item["duplicate"] for item in results), 12)
        self.assertTrue(self.store.verify_chain()["verified"])

    def test_cases_retain_real_evidence_and_refused_model_data(self):
        self.store.append(event())
        case = self.store.save_case({"evidence_ids": ["e1"], "findings": [{"code": "review", "evidence_ids": ["e1"]}],
                                     "model_rejections": [{"raw": "Invented citation /etc/passwd", "reason": "unknown citation"}]})
        self.assertEqual(self.store.get_case(case["case_id"]), case)
        self.assertEqual(self.store.cases()[0], case)
        self.assertEqual(self.store.save_case(case), case)
        with self.assertRaisesRegex(ValueError, "unknown event"):
            self.store.save_case({"evidence_ids": ["invented-event"]})
        with self.assertRaisesRegex(ValueError, "outside the case"):
            self.store.save_case({"evidence_ids": ["e1"], "assessment": {"findings": [{"evidence_ids": ["invented-event"]}]}})

    def test_sbom_subsets_dependency_and_version_drift(self):
        imported = self.store.import_sbom({"bomFormat": "CycloneDX", "specVersion": "1.6", "components": [
            {"bom-ref": "frontend", "name": "frontend", "version": "1"},
            {"bom-ref": "worker", "name": "worker", "version": "2"},
            {"bom-ref": "other", "name": "other", "version": "1"},
        ], "dependencies": [{"ref": "frontend", "dependsOn": ["worker"]}, {"ref": "worker", "dependsOn": []}]})
        self.assertEqual(self.store.components()["import_id"], imported["import_id"])
        result = analyze_relations([
            event("p", component_id="frontend"),
            event("c", component_id="other", parent_id="p"),
            event("v", attributes={"component_version": "9"}),
        ], imported)
        codes = {item["code"] for item in result["findings"]}
        self.assertIn("dependency_drift", codes)
        self.assertIn("component_version_mismatch", codes)
        self.assertNotEqual(result["attribution"], "verified_ai_activity")
        spdx = self.store.import_sbom({"spdxVersion": "SPDX-2.3", "packages": [
            {"SPDXID": "SPDXRef-A", "name": "A", "versionInfo": "1"},
            {"SPDXID": "SPDXRef-B", "name": "B"}], "relationships": [
            {"spdxElementId": "SPDXRef-B", "relationshipType": "DEPENDENCY_OF", "relatedSpdxElement": "SPDXRef-A"},
            {"spdxElementId": "SPDXRef-A", "relationshipType": "DESCRIBES", "relatedSpdxElement": "SPDXRef-B"}]})
        self.assertEqual(spdx["dependencies"], [{"ref": "SPDXRef-A", "depends_on": ["SPDXRef-B"]}])
        self.assertTrue(any("not full schema" in item for item in spdx["limitations"]))
        with self.assertRaisesRegex(ValueError, "duplicate component"):
            self.store.import_sbom({"bomFormat": "CycloneDX", "specVersion": "1.6", "components": [
                {"bom-ref": "same", "name": "a"}, {"bom-ref": "same", "name": "b"}]})

    def test_artifacts_are_bound_by_privileged_atomic_chain_receipts(self):
        imported = self.store.import_sbom({"bomFormat": "CycloneDX", "specVersion": "1.6", "components": [{"bom-ref": "worker", "name": "worker"}]})
        self.store.append(event())
        case = self.store.save_case({"evidence_ids": ["e1"], "summary": "original"})
        self.assertEqual(self.store.query()[0]["_origin"], "internal_metadata")
        self.assertEqual(self.store.get_case(case["case_id"]), case)
        self.assertTrue(self.store.verify_chain()["artifacts_verified"])
        # A caller cannot set database-owned origin through source/type/attrs
        # or storage-looking keys even though every append receives a chain MAC.
        lookalike = self.store.append(event("fake-receipt", event_type="aioc.meta.sbom_import", source="aioc.meta",
            _origin="internal_metadata", attributes={"artifact_kind": "sbom", "artifact_id": "invented", "artifact_sha256": "0" * 64}))
        self.assertEqual(lookalike["_origin"], "external")
        self.assertTrue(self.store.verify_chain()["verified"])
        self.store.close()
        with closing(sqlite3.connect(self.path)) as connection, connection:
            row = connection.execute("SELECT content_json FROM cases WHERE case_id=?", (case["case_id"],)).fetchone()
            changed = json.loads(row[0])
            changed["summary"] = "silently rewritten"
            encoded = canonical_bytes(changed)
            connection.execute("UPDATE cases SET content_json=?,content_sha256=? WHERE case_id=?",
                               (encoded.decode(), hashlib.sha256(encoded).hexdigest(), case["case_id"]))
        self.store = Store(self.path, KEY)
        self.assertFalse(self.store.verify_chain()["verified"])
        with self.assertRaisesRegex(ValueError, "authenticated internal receipt"):
            self.store.get_case(case["case_id"])
        self.assertEqual(self.store.components()["chain_receipt"], imported["chain_receipt"])

    def test_inventory_selection_cannot_read_after_snapshot_ceiling(self):
        first = self.store.import_sbom({"bomFormat": "CycloneDX", "specVersion": "1.6", "components": [{"bom-ref": "worker", "name": "worker", "version": "1"}]})
        ceiling = self.store.checkpoint()["last_seq"]
        second = self.store.import_sbom({"bomFormat": "CycloneDX", "specVersion": "1.6", "components": [{"bom-ref": "worker", "name": "worker", "version": "2"}]})
        self.assertEqual(self.store.components(snapshot_last_seq=ceiling)["import_id"], first["import_id"])
        self.assertEqual(self.store.components()["import_id"], second["import_id"])
        self.assertEqual(self.store.components(snapshot_last_seq=0)["components"], [])

    @unittest.skipIf(os.name == "nt", "Windows ACL branch must be checked by native acceptance")
    def test_private_state_permissions_fail_closed(self):
        state = Path(self.directory.name) / "private-state"
        initialized = init_state(state)
        self.assertTrue(initialized["private_permissions"]["verified"])
        load_config(state)
        os.chmod(state / "integrity.key", 0o644)
        with self.assertRaises(PermissionError):
            load_config(state)
        os.chmod(state / "integrity.key", 0o600)
        original = state / "api-token.txt"
        relocated = state / "token-original.txt"
        original.rename(relocated)
        original.symlink_to(relocated)
        with self.assertRaises(PermissionError):
            load_config(state)


class ProvenanceAndRelationsTests(unittest.TestCase):
    def test_ai_provenance_requires_valid_key_and_component_binding(self):
        declared = event(component_id="model-worker", event_type="llm.generate", attributes={"actor_kind": "ai", "model": "claimed-model"})
        self.assertEqual(analyze_relations([declared], trusted_producers=TRUST)["attribution"], "ai_like_activity")
        signed = sign_event(declared, AI_KEY, "known-ai")
        self.assertTrue(verify_event({**signed, "_seq": 1, "_chain_hash": "storage-only", "_received_at": "storage-only"}, TRUST)["verified"])
        self.assertEqual(analyze_relations([signed], trusted_producers=TRUST)["attribution"], "verified_ai_activity")
        changed_component = {**signed, "component_id": "imposter"}
        self.assertEqual(verify_event(changed_component, TRUST)["reason"], "component_mismatch")
        self.assertFalse(verify_event({**signed, "action": "tampered"}, TRUST)["verified"])
        self.assertFalse(verify_event(sign_event(declared, OBSERVER_KEY, "known-ai"), TRUST)["verified"])
        self.assertFalse(verify_event(signed, {})["verified"])
        self.assertFalse(verify_event(signed, {"known-ai": {"actor_kind": [], "component_id": "model-worker", "key_hex": AI_KEY.hex()}})["verified"])

    def test_markers_need_observer_attestation_and_do_not_establish_ai(self):
        marker = {"verified": True, "trace_id": "trace", "actor_id": "actor", "backend_id": "backend-a"}
        route = event("route", component_id="load-balancer", event_type="http.route",
                      attributes={"marker": marker, "backend_id": "backend-a"})
        spoofed = analyze_relations([route], trusted_producers=TRUST)
        self.assertIn("unauthenticated_marker_claim", {item["code"] for item in spoofed["findings"]})
        signed = sign_event(route, OBSERVER_KEY, "owned-proxy")
        mismatch = sign_event(event("response", component_id="load-balancer", trace_id="other-trace",
                                    parent_id="route", event_type="http.response",
                                    attributes={"marker": marker, "backend_id": "backend-b"}), OBSERVER_KEY, "owned-proxy")
        result = analyze_relations([signed, mismatch], trusted_producers=TRUST)
        codes = {item["code"] for item in result["findings"]}
        self.assertIn("marker_trace_id_mismatch", codes)
        self.assertIn("marker_backend_mismatch", codes)
        self.assertIn("parent_trace_mismatch", codes)
        self.assertEqual(result["features"]["marker_counts"]["authenticated_observer_claims"], 2)
        self.assertNotEqual(result["attribution"], "verified_ai_activity")

    def test_normalized_cycles_are_cited_without_authorship_claims(self):
        records = [event(f"e{index}", component_id=("a" if index % 2 == 0 else "b"),
                         parent_id=f"e{index-1}" if index else "", attributes={"marker_verified": True}) for index in range(7)]
        result = analyze_relations(records)
        self.assertGreater(result["features"]["component_cycle_count"], 0)
        self.assertGreater(result["features"]["normalized_motif_count"], 0)
        self.assertEqual(result["attribution"], "automation")
        self.assertEqual(result["verified_ai_evidence_ids"], [])
        real_ids = {item["event_id"] for item in records}
        for finding in result["findings"]:
            self.assertLessEqual(set(finding["evidence_ids"]), real_ids)
        cycle = analyze_relations([event("a", parent_id="b"), event("b", parent_id="a")])
        self.assertIn("parent_reference_cycle", {item["code"] for item in cycle["findings"]})
        self.assertEqual(analyze_relations([])["attribution"], "insufficient_evidence")


if __name__ == "__main__":
    unittest.main()
