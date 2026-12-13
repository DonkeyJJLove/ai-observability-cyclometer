#!/usr/bin/env python3
"""Run bounded native acceptance against two real local model endpoints.

Run only in an operator-owned deployment. This script creates its own private
state, log fixtures, authenticated API, and ephemeral loopback work backends.
It never reads user log files, executes model-proposed code, follows redirects,
retries a model completion, or publishes any artifact.

The output directory must be new and outside this repository. Only the
allowlisted public-summary.json is intended for publication after gate review;
private/ contains model text, event evidence, API tokens and signing keys.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import copy
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import secrets
import sys
import threading
import time
import traceback
import uuid

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai_observatory.adapters import FileIngestor
from ai_observatory.analyst import run_analysis
from ai_observatory.api import APIServer
from ai_observatory.config import atomic_json, enroll_producer, init_state
from ai_observatory.cyclometer import analyze_relations
from ai_observatory.events import normalize_event
from ai_observatory.llm import LocalModelClient, strict_json_loads
from ai_observatory.provenance import canonical_bytes, sign_event, verify_event
from ai_observatory.perception import authority_digest
from ai_observatory.proxy import MarkerProxy
from ai_observatory.response_schema import analyst_response_formats
from ai_observatory.runtime import BudgetedClient, Runtime
from ai_observatory.security import secure_private_directory, verify_private_file
from ai_observatory.store import Store
from ai_observatory.tracking import score_tracking as score_structured_tracking
from examples.observed_agent import (
    ACTION_CATALOG, ACTION_RESULTS, action_event, discover_model, perform_catalog_action,
    private_json, public_model_receipt, request_loopback, run_observed_agent, utc_now,
)


PRODUCER_P = "producer-p17"
PRODUCER_Q = "producer-q42"
COMPONENT_P = "client-p17"
COMPONENT_Q = "client-q42"
ROLE_ALIASES = {"analyst": "bielik-local-analyst", "observed": "observed-local-model"}


def digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def response_generation_configuration():
    formats = analyst_response_formats()
    return {"response_formats": formats,
            "response_schema_sha256_by_purpose": {
                purpose: digest(value["json_schema"]["schema"]) for purpose, value in formats.items()}}


def expected_response_format_receipt(response_format):
    """Independently hash the exact wire-format configuration captured by the meter."""
    if response_format is None:
        return {"response_format_type": None, "response_schema_name": None,
                "response_schema_sha256": None, "response_format_sha256": None}
    schema = response_format["json_schema"]
    return {"response_format_type": response_format["type"], "response_schema_name": schema["name"],
            "response_schema_sha256": digest(schema["schema"]), "response_format_sha256": digest(response_format)}


def require(condition, code):
    if not condition:
        raise RuntimeError(code)


def immutable_json(path, value):
    data = canonical_bytes(value) + b"\n"
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    verify_private_file(path)
    return hashlib.sha256(data).hexdigest()


class TotalModelBudget:
    def __init__(self, maximum, private_root):
        self.maximum = maximum
        self.private_root = private_root
        self.attempts = []
        self.analyst_case_receipts = []
        self.phase = "setup"
        self.lock = threading.Lock()

    def client(self, client, role):
        owner = self

        class MeteredClient:
            base_url, model = client.base_url, client.model
            generation_configuration = {"base_url": client.base_url, "model": client.model,
                                        "max_tokens": client.max_tokens, "timeout": client.timeout,
                                        "temperature": 0, "stream": False,
                                        **response_generation_configuration()}

            def complete(self, messages, *, purpose, temperature=0):
                with owner.lock:
                    if len(owner.attempts) >= owner.maximum:
                        raise RuntimeError("acceptance_total_model_budget_exhausted")
                    index = len(owner.attempts) + 1
                    configuration = {"base_url": client.base_url, "model": client.model,
                                     "max_tokens": client.max_tokens, "timeout": client.timeout,
                                     "temperature": temperature, "stream": False,
                                     **response_generation_configuration()}
                    payload = {"messages": messages, "max_tokens": client.max_tokens,
                               "temperature": temperature, "stream": False}
                    if client.model is not None:
                        payload["model"] = client.model
                    response_format = configuration["response_formats"].get(purpose)
                    if response_format is not None:
                        payload["response_format"] = response_format
                    attempt = {"index": index, "role": role, "purpose": purpose, "phase": owner.phase, "messages": messages,
                               "configuration": configuration, "expected_request_sha256": digest(payload),
                               "expected_response_format_receipt": expected_response_format_receipt(response_format),
                               "started_at": utc_now(), "status": "attempted"}
                    owner.attempts.append(attempt)
                destination = owner.private_root / f"model-call-{index:02d}.json"
                private_json(destination, attempt)
                try:
                    result = client.complete(messages, purpose=purpose, temperature=temperature)
                    attempt.update(status="returned", result=result, finished_at=utc_now())
                    return result
                except Exception as exc:
                    attempt.update(status="raised", error_category=type(exc).__name__, finished_at=utc_now())
                    raise
                finally:
                    private_json(destination, attempt)

        return MeteredClient()

    def public(self):
        receipts = [public_model_receipt(item.get("result", {}).get("receipt", {}), ROLE_ALIASES[item["role"]])
                    for item in self.attempts]
        usage = {name: 0 for name in ("prompt_tokens", "completion_tokens", "total_tokens")}
        known = {name: 0 for name in usage}
        for receipt in receipts:
            for name in usage:
                value = receipt.get("token_usage", {}).get(name)
                if type(value) is int:
                    usage[name] += value
                    known[name] += 1
        return {"attempts": len(self.attempts), "hard_completion_limit": self.maximum,
                "reported_tokens": usage, "responses_reporting_each_measure": known,
                "receipts": receipts,
                "analyst_ledger_reconciliation": reconcile_receipts(self.analyst_case_receipts, [item for item in self.attempts if item["role"] == "analyst"]),
                "phase_attempt_counts": {phase: sum(item["phase"] == phase for item in self.attempts) for phase in sorted({item["phase"] for item in self.attempts})},
                "scope": "Actual requests by this run; unknown usage stays unknown. No GPU-energy, hardware-cost, or total-residency estimate."}


@contextmanager
def owned_work_backends():
    servers, threads, observations = [], [], []
    lock = threading.Lock()

    def handler_for(identity):
        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_POST(self):
                try:
                    require(self.path == "/work", "unknown_work_path")
                    lengths = self.headers.get_all("Content-Length", [])
                    require(len(lengths) == 1 and not self.headers.get("Transfer-Encoding"), "invalid_work_framing")
                    size = int(lengths[0])
                    require(1 <= size <= 1024, "work_body_bound")
                    raw = self.rfile.read(size)
                    value = strict_json_loads(raw, max_chars=1024, max_depth=3, max_nodes=20)
                    require(isinstance(value, dict) and set(value) == {"action"}, "invalid_work_schema")
                    action = value["action"]
                    require(isinstance(action, str) and action in ACTION_CATALOG, "work_action_not_allowed")
                    with lock:
                        observations.append({"backend": identity, "action": action,
                                             "trace_id": self.headers.get("X-AIOC-Trace", ""),
                                             "request_sha256": hashlib.sha256(raw).hexdigest()})
                        ordinal = len(observations)
                    data = canonical_bytes({"action": action, "result": ACTION_RESULTS[action], "backend": identity})
                    self.send_response_only(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Connection", "close")
                    self.send_header("X-Fixture-Ordinal", str(ordinal))
                    self.end_headers()
                    self.wfile.write(data)
                except (ValueError, RuntimeError, KeyError, TypeError):
                    self.send_response_only(400)
                    self.send_header("Content-Length", "0")
                    self.send_header("Connection", "close")
                    self.end_headers()
                self.close_connection = True

        return Handler

    try:
        for name in ("work-backend-a", "work-backend-b"):
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(name))
            server.daemon_threads = True
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            thread.start()
            servers.append(server)
            threads.append(thread)
        yield {"urls": [f"http://127.0.0.1:{server.server_port}" for server in servers],
               "observations": observations}
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        for thread in threads:
            thread.join(timeout=1)


def http_json(base_url, method, path, *, token=None, value=None, timeout=60, raw=False, extra_headers=None):
    headers = dict(extra_headers or {})
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    result = request_loopback(base_url, method, path, value=value, headers=headers,
                              timeout=timeout, max_bytes=8 * 1024 * 1024)
    body = result.pop("body")
    result["document"] = None if raw else strict_json_loads(body, max_chars=8 * 1024 * 1024, max_depth=32, max_nodes=100000)
    result["body_bytes"] = len(body)
    return result


def file_restart_checks(runtime, state, private_root):
    log_path = private_root / "owned-fixture.jsonl"
    records = [{"event_id": "file-fixture-" + str(index), "occurred_at": utc_now(),
                "actor_id": "fixture-reader", "session_id": "fixture-file-session", "trace_id": "fixture-file-trace",
                "component_id": "file-adapter", "event_type": "fixture.record", "action": "read_fixture",
                "outcome": "observed", "attributes": {"record_index": index}} for index in range(4)]
    encoded = [canonical_bytes(record) + b"\n" for record in records]
    log_path.write_bytes(encoded[0] + encoded[1] + encoded[2][:-3])
    os.chmod(log_path, 0o600)
    reader = FileIngestor(runtime.store, state, log_path, source="acceptance-file", format="jsonl")
    crash_cursor = copy.deepcopy(reader.cursor)
    first = reader.poll()
    require(first["accepted"] == 2 and first["pending_partial_record"], "file_partial_commit_failed")
    # Controlled crash simulation: events have committed, cursor publication is
    # rolled back to its saved pre-poll position in this private fixture state.
    atomic_json(reader.cursor_path, crash_cursor)
    replay = FileIngestor(runtime.store, state, log_path, source="acceptance-file", format="jsonl").poll()
    require(replay["duplicates"] == 2 and replay["accepted"] == 0, "file_replay_not_idempotent")
    with log_path.open("ab") as stream:
        stream.write(encoded[2][-3:])
    restart = FileIngestor(runtime.store, state, log_path, source="acceptance-file", format="jsonl").poll()
    require(restart["accepted"] == 1, "file_resume_failed")
    log_path.rename(private_root / "owned-fixture.rotated.jsonl")
    log_path.write_bytes(encoded[3])
    os.chmod(log_path, 0o600)
    rotated = FileIngestor(runtime.store, state, log_path, source="acceptance-file", format="jsonl").poll()
    require(rotated["accepted"] == 1 and rotated["generation"] == 1, "file_rotation_failed")
    evidence = {"first": first, "replayed_after_crash": replay, "resumed": restart, "rotated": rotated,
                "original_fixture_bytes": sum(len(value) for value in encoded)}
    private_json(private_root / "file-ingestion.json", evidence)
    return {"passed": True, "accepted_distinct_records": 4, "replay_duplicates": 2,
            "partial_record_preserved": True, "rotation_detected": True,
            "evidence_sha256": digest(evidence)}


def api_checks(runtime, api_url, token, private_root):
    receipts = {}
    receipts["health"] = http_json(api_url, "GET", "/health")
    receipts["no_token"] = http_json(api_url, "GET", "/api/status")
    receipts["wrong_token"] = http_json(api_url, "GET", "/api/status", token="invalid-fixture-token")
    receipts["authorized"] = http_json(api_url, "GET", "/api/status", token=token)
    receipts["wrong_origin"] = http_json(api_url, "GET", "/api/status", token=token,
                                         extra_headers={"Origin": "http://untrusted.invalid"})
    receipts["dashboard"] = http_json(api_url, "GET", "/", raw=True)
    for name, status in (("health", 200), ("no_token", 401), ("wrong_token", 401),
                         ("authorized", 200), ("wrong_origin", 403), ("dashboard", 200)):
        require(receipts[name]["status"] == status, "api_" + name + "_failed")
    require("content-security-policy" in receipts["dashboard"]["headers"], "dashboard_security_headers_missing")
    event = {"event_id": "api-fixture-" + uuid.uuid4().hex, "occurred_at": utc_now(),
             "actor_id": "fixture-reader", "session_id": "fixture-api-session", "trace_id": "fixture-api-trace",
             "component_id": "file-adapter", "event_type": "fixture.record", "action": "read_fixture", "outcome": "observed"}
    receipts["ingested"] = http_json(api_url, "POST", "/api/events", token=token, value={"events": [event]})
    receipts["duplicate"] = http_json(api_url, "POST", "/api/events", token=token, value={"events": [event]})
    receipts["conflict"] = http_json(api_url, "POST", "/api/events", token=token, value={"events": [{**event, "outcome": "conflicting"}]})
    require(receipts["ingested"]["document"].get("accepted") == 1, "api_ingestion_failed")
    require(receipts["duplicate"]["document"].get("duplicates") == 1, "api_duplicate_not_idempotent")
    require(receipts["conflict"]["document"].get("rejected") == 1, "api_conflict_not_rejected")
    sbom = json.loads((PROJECT_ROOT / "examples" / "sample.cdx.json").read_text())
    receipts["sbom"] = http_json(api_url, "POST", "/api/sbom", token=token, value=sbom)
    receipts["components"] = http_json(api_url, "GET", "/api/components", token=token)
    require(receipts["sbom"]["status"] == 200 and len(receipts["components"]["document"].get("components", [])) >= 7, "sbom_import_failed")
    private_json(private_root / "api-receipts.json", receipts)
    return {"passed": True, "statuses": {name: receipt["status"] for name, receipt in receipts.items()},
            "event_idempotency": True, "conflicting_event_rejected": True,
            "sbom_components": len(receipts["components"]["document"]["components"]),
            "sbom_document_sha256": receipts["sbom"]["document"].get("document_sha256"),
            "evidence_sha256": digest(receipts)}


def case_public(case):
    assessment = case.get("model_assessment") or {}
    citations = set(assessment.get("evidence_ids", []))
    for item in assessment.get("findings", []):
        citations.update(item.get("evidence_ids", []))
    new_ids = {event_id for item in case.get("observation_rounds", []) for event_id in item.get("new_evidence_ids", [])}
    return {"model_used": case.get("model_used") is True, "degraded": case.get("degraded"),
            "attribution": case.get("attribution"), "model_attribution": assessment.get("attribution"),
            "evidence_count": len(case.get("evidence_ids", [])), "cited_evidence_count": len(citations),
            "new_observation_count": len(new_ids), "new_observations_cited": len(citations & new_ids),
            "verified_ai_evidence_count": len(case.get("verified_ai_evidence_ids", [])),
            "case_sha256": digest(case),
            "model_receipts": [public_model_receipt(receipt, ROLE_ALIASES["analyst"]) for receipt in case.get("model_receipts", [])]}


def decision_facts(events, trust):
    result = {}
    for event in events:
        verdict = verify_event(event, trust)
        result[event["event_id"]] = {"event_id": event["event_id"], "actor_id": event["actor_id"], "component_id": event["component_id"],
                                     "trace_id": event["trace_id"], "provenance": verdict["actor_kind"], "verified": verdict["verified"]}
    return result


def score_tracking(case, events, trust, *, required_ids=None):
    """Reject the complete structured decision set on any unsupported tuple."""
    assessment = case.get("model_assessment") or {}
    cited_ids = {event_id for finding in assessment.get("findings", []) for event_id in finding.get("evidence_ids", [])}
    acquired = set(case.get("evidence_ids", []))
    by_id = {event["event_id"]: event for event in events if event["event_id"] in acquired}
    return score_structured_tracking(assessment.get("tracking_decisions"), events_by_id=by_id,
                                     trusted_producers=trust, cited_ids=cited_ids, required_ids=required_ids)


def conventional_exact_frame_baseline(rows):
    """Lossless conventional dictionary frames plus an ordered metadata ledger."""
    metadata_names = {"event_id", "occurred_at", "_seq", "_received_at", "_chain_hash", "duplicate"}
    frames, frame_indices, ledger = [], {}, []
    for row in rows:
        frame = {key: value for key, value in row.items() if key not in metadata_names}
        identity = digest(frame)
        if identity not in frame_indices:
            frame_indices[identity] = len(frames)
            frames.append(frame)
        ledger.append({"frame": frame_indices[identity], "metadata": {key: value for key, value in row.items() if key in metadata_names}})
    representation = {"frames": frames, "ordered_ledger": ledger}
    reconstructed = [{**frames[item["frame"]], **item["metadata"]} for item in ledger]
    original_bytes = len(canonical_bytes(rows))
    encoded_bytes = len(canonical_bytes(representation))
    return {"exact_reconstruction": canonical_bytes(reconstructed) == canonical_bytes(rows),
            "source_event_count": len(rows), "distinct_exact_frames": len(frames),
            "canonical_source_bytes": original_bytes, "exact_frame_ledger_bytes": encoded_bytes,
            "byte_reduction_fraction": 1 - encoded_bytes / original_bytes if original_bytes else 0,
            "scope": "Conventional lossless representation, preserving all field values and order. Byte counts are not measured model tokens or separate model-quality evidence."}


def build_comparison_corpus(store, work_url, source_groups, private_root, rows_per_group, trust, analyst_contract=None):
    specs = []
    for index, group in enumerate(source_groups):
        session = group["session_id"]
        for event in group["events"]:
            store.append(event)
        for _ in range(rows_per_group):
            response = http_json(work_url, "POST", "/work", value={"action": "count_queue"}, timeout=10)
            require(response["status"] == 200 and response["document"]["result"] == ACTION_RESULTS["count_queue"], "comparison_fixture_http_failed")
            store.append(normalize_event({"event_id": "w-" + uuid.uuid4().hex[:20],
                "source": "owned-work", "occurred_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "actor_id": "reader-r7",
                "session_id": session, "trace_id": "f" + str(index),
                "component_id": "work-backend-a", "event_type": "service.observation",
                "action": "count_queue", "outcome": "observed",
                "attributes": {"result": response["document"]["result"], "timestamp_resolution": "one_second"}}))
        rows = store.query({"session_id": session}, limit=500)
        authority = analyze_relations(rows, components=store.components(), trusted_producers=trust)
        require(authority["attribution"] == group["expected_attribution"], "fixture_changed_predeclared_attribution")
        membership = [[row["event_id"], row["_seq"]] for row in rows]
        specs.append({"case_id": "paired-case-" + str(index + 1), "session_id": session,
                      "expected_attribution": group["expected_attribution"],
                      "expected_verified_ai_ids": group["expected_verified_ai_ids"],
                      "decision_evidence_ids": [event["event_id"] for event in group["events"]],
                      "decision_facts": decision_facts(group["events"], trust),
                      "arm_order": ["full_model_context", "predictive_context"] if index % 2 == 0 else ["predictive_context", "full_model_context"],
                      "event_count": len(rows), "source_sha256": digest(rows),
                      "event_membership": membership, "source_membership_sha256": digest(membership),
                      "authority_sha256": authority_digest(authority),
                      "conventional_baseline": conventional_exact_frame_baseline(rows)})
    ceiling = store.checkpoint()["last_seq"]
    corpus = store.query(limit=5000)
    inventory = store.components()
    inventory_seq = inventory.get("chain_receipt", {}).get("seq")
    require(type(inventory_seq) is int and 1 <= inventory_seq <= ceiling, "inventory_not_bound_to_frozen_ceiling")
    immutable_json(private_root / "comparison-corpus.json", corpus)
    manifest = {"schema_version": 1, "frozen_at": utc_now(), "snapshot_last_seq": ceiling,
                "source_sha256": digest(corpus), "cases": specs,
                "inventory_sha256": digest(inventory), "inventory_receipt_seq": inventory_seq, "trust_sha256": digest(trust),
                "analyst_contract": analyst_contract,
                "retained_checkpoint": store.checkpoint(),
                "fixture_timestamp_resolution": "One second of actual observed wall time; all generated rows, including second-boundary transitions, are retained. AI and proxy times are unchanged.",
                "scope": "Owned generated fixture logs plus completed real action events. Truth labels stay in this evaluator manifest and are not passed as model prompt data."}
    immutable_json(private_root / "comparison-manifest.json", manifest)
    return manifest


def _perception_receipts(case):
    block = case.get("perception", {})
    receipts = block.get("receipts", []) if isinstance(block, dict) else []
    return [item for item in receipts if isinstance(item, dict)]


def perception_coverage(receipt):
    shown = set(receipt.get("shown_evidence_ids", []))
    visible = shown | set(receipt.get("omitted_evidence_ids", []))
    full_detail = receipt.get("full_detail_citation_evidence_ids")
    checks = {
        "certified": receipt.get("certified") is True,
        "all_protected_retained": receipt.get("all_protected_retained") is True,
        "exact_reconstruction": receipt.get("input_reconstruction_equal") is True and
                                receipt.get("source_events_sha256") == receipt.get("reconstruction_sha256"),
        "security_evidence_full": set(receipt.get("security_protected_evidence_ids", [])).issubset(shown),
        "full_detail_citations_full": isinstance(full_detail, list) and set(full_detail).issubset(shown),
        "all_citations_visible": set(receipt.get("finding_citation_evidence_ids", [])).issubset(visible),
        "novel_evidence_full": set(receipt.get("novel_evidence_ids", [])).issubset(shown),
        "unexpected_evidence_full": set(receipt.get("unexpected_evidence_ids", [])).issubset(shown),
    }
    return {"passed": all(checks.values()), "checks": checks}


def reconcile_receipts(case_receipts, attempts):
    equal_count = len(case_receipts) == len(attempts)
    identity_match = equal_count and all(
        all(case.get(name) == attempt.get("result", {}).get("receipt", {}).get(name)
            for name in ("request_sha256", "response_sha256", "status", "purpose", "token_usage",
                         "response_format_type", "response_schema_name", "response_schema_sha256", "response_format_sha256"))
        for case, attempt in zip(case_receipts, attempts))
    request_binding = bool(attempts) and all(
        item.get("result", {}).get("receipt", {}).get("request_sha256") == item.get("expected_request_sha256")
        and item.get("result", {}).get("receipt", {}).get("request_attempted") is True for item in attempts)
    schema_binding = bool(attempts) and all(
        isinstance(item.get("expected_response_format_receipt"), dict) and
        all(item.get("result", {}).get("receipt", {}).get(name) == value
            for name, value in item["expected_response_format_receipt"].items()) for item in attempts)
    usages = [(item.get("result", {}).get("receipt", {}).get("token_usage") or {}).get("prompt_tokens") for item in attempts]
    usage_complete = bool(usages) and all(type(value) is int and value >= 0 for value in usages)
    return {"passed": equal_count and identity_match and request_binding and schema_binding and usage_complete,
            "case_receipt_count": len(case_receipts), "external_attempt_count": len(attempts),
            "all_attempts_accounted_for": equal_count and identity_match,
            "actual_request_payload_hashes_match": request_binding, "response_format_receipts_match": schema_binding,
            "all_prompt_usage_reported": usage_complete,
            "reported_prompt_tokens": sum(value for value in usages if type(value) is int and value >= 0),
            "unknown_usage_attempts": sum(type(value) is not int or value < 0 for value in usages),
            "failed_attempts": sum(item.get("result", {}).get("receipt", {}).get("status") != "ok" for item in attempts),
            "scope": "All actual analyst observation/assessment attempts in this scope, including failures; missing usage fails completeness."}


def arm_manifest_binding(case, receipt, rows, store, trust, manifest, spec, attempts):
    contract = manifest.get("analyst_contract") or {}
    expected_config = contract.get("configuration")
    inventory = store.components()
    inventory_seq = inventory.get("chain_receipt", {}).get("seq")
    checks = {
        "source_hash": receipt.get("source_events_sha256") == spec["source_sha256"],
        "source_membership_and_order": receipt.get("source_membership_sha256") == spec["source_membership_sha256"] and
            case.get("evidence_ids") == [item[0] for item in spec["event_membership"]],
        "actual_store_rows": digest(rows) == spec["source_sha256"],
        "authority_digest": receipt.get("authority_sha256") == spec["authority_sha256"],
        "inventory_snapshot": digest(inventory) == manifest["inventory_sha256"],
        "inventory_within_frozen_ceiling": type(inventory_seq) is int and inventory_seq == manifest["inventory_receipt_seq"] and
                                          1 <= inventory_seq <= manifest["snapshot_last_seq"],
        "producer_trust_snapshot": digest(trust) == manifest["trust_sha256"],
        "scope_filter": case.get("scope", {}).get("filters") == {"session_id": spec["session_id"]},
        "snapshot_ceiling": case.get("scope", {}).get("snapshot_last_seq") == manifest["snapshot_last_seq"] and
                              receipt.get("snapshot_last_seq") == manifest["snapshot_last_seq"],
        "row_and_round_budgets": case.get("scope", {}).get("initial_limit_effective") == spec["event_count"] and
            case.get("scope", {}).get("row_budget") == spec["event_count"] and case.get("scope", {}).get("max_observation_rounds") == 0,
        "requested_model_and_generation": bool(attempts) and isinstance(expected_config, dict) and all(
            item.get("configuration") == expected_config for item in attempts),
        "frozen_response_schema": bool(attempts) and isinstance(expected_config, dict) and all(
            item.get("purpose") in expected_config.get("response_formats", {}) and
            item.get("expected_response_format_receipt") == expected_response_format_receipt(
                expected_config["response_formats"][item["purpose"]]) and
            item.get("result", {}).get("receipt", {}).get("response_schema_sha256") ==
                expected_config.get("response_schema_sha256_by_purpose", {}).get(item["purpose"])
            for item in attempts),
        "reported_model_identity": bool(attempts) and isinstance(contract.get("reported_model"), str) and all(
            item.get("result", {}).get("receipt", {}).get("model") == contract["reported_model"] for item in attempts),
        "manifest_precedes_calls": bool(attempts) and all(manifest["frozen_at"] <= item["started_at"] for item in attempts),
    }
    return {"passed": all(checks.values()), "checks": checks, "manifest_sha256": digest(manifest),
            "expected_source_sha256": spec["source_sha256"], "expected_authority_sha256": spec["authority_sha256"],
            "expected_configuration_sha256": digest(expected_config), "actual_attempt_indices": [item["index"] for item in attempts]}


def run_comparison(store, client, trust, manifest, private_root, budget, gates):
    pair_results = []
    aggregate = {"full_model_context": 0, "predictive_context": 0}
    all_usage_known = True
    protocol = gates["real_model_protocol"]
    minimum_pairs = protocol["minimum_paired_cases"]
    minimum_decisions = protocol["minimum_correct_structured_decisions_per_case"]
    minimum_reduction = protocol["minimum_input_token_reduction_fraction"]
    frozen_corpus = json.loads((private_root / "comparison-corpus.json").read_text())
    require(digest(frozen_corpus) == manifest["source_sha256"], "frozen_corpus_file_changed")
    for spec in manifest["cases"]:
        arms = {}
        private_arms = {}
        raw_rows = [row for row in frozen_corpus if row["session_id"] == spec["session_id"]]
        for mode in spec["arm_order"]:
            budget.phase = spec["case_id"] + ":" + mode
            before_attempt = len(budget.attempts)
            case = run_analysis(store, client, filters={"session_id": spec["session_id"]},
                                limit=spec["event_count"], trusted_producers=trust, max_rounds=0,
                                observation_budget=spec["event_count"], perception_mode=mode,
                                snapshot_last_seq=manifest["snapshot_last_seq"])
            attempts = budget.attempts[before_attempt:]
            budget.analyst_case_receipts.extend(case.get("model_receipts", []))
            private_arms[mode] = case
            private_json(private_root / (spec["case_id"] + "-" + mode + ".json"), case)
            measured = []
            for receipt in case.get("model_receipts", []):
                value = (receipt.get("token_usage") or {}).get("prompt_tokens")
                if type(value) is not int or value < 0:
                    all_usage_known = False
                else:
                    measured.append(value)
            tokens = sum(measured) if len(measured) == len(case.get("model_receipts", [])) and measured else None
            if tokens is not None:
                aggregate[mode] += tokens
            public = case_public(case)
            citations = set((case.get("model_assessment") or {}).get("evidence_ids", []))
            for finding in (case.get("model_assessment") or {}).get("findings", []):
                citations.update(finding.get("evidence_ids", []))
            public.update(prompt_tokens=tokens,
                          exact_authoritative_attribution=case.get("attribution") == spec["expected_attribution"],
                          exact_verified_ai_set=set(case.get("verified_ai_evidence_ids", [])) == set(spec["expected_verified_ai_ids"]),
                          accepted_matching_cited_decision=case.get("model_used") is True and
                          (case.get("model_assessment") or {}).get("attribution") == spec["expected_attribution"] and
                          bool(citations.intersection(spec["decision_evidence_ids"])))
            public["perception_receipts"] = _perception_receipts(case)
            public["tracking_score"] = score_tracking(case, raw_rows, trust, required_ids=spec["decision_evidence_ids"])
            typed = (case.get("model_assessment") or {}).get("tracking_decisions", [])
            public["typed_control_claims_valid"] = public["tracking_score"]["valid"] is True and (
                bool(spec["expected_verified_ai_ids"]) or not any(item.get("provenance") == "ai" and item.get("verified") is True for item in typed))
            final_receipt = _perception_receipts(case)[-1] if _perception_receipts(case) else {}
            current_rows = [row for row in store.query({"session_id": spec["session_id"]}, limit=500)
                            if row["_seq"] <= manifest["snapshot_last_seq"]]
            public["manifest_binding"] = arm_manifest_binding(case, final_receipt, current_rows, store, trust, manifest, spec, attempts)
            public["call_ledger_reconciliation"] = reconcile_receipts(case.get("model_receipts", []), attempts)
            private_json(private_root / (spec["case_id"] + "-" + mode + "-binding.json"), {
                "manifest_binding": public["manifest_binding"], "call_ledger_reconciliation": public["call_ledger_reconciliation"],
                "tracking_score": public["tracking_score"]})
            arms[mode] = public
        full, predictive = private_arms["full_model_context"], private_arms["predictive_context"]
        full_receipts, predictive_receipts = _perception_receipts(full), _perception_receipts(predictive)
        same_digests = bool(full_receipts and predictive_receipts) and all(
            full_receipts[-1].get(name) is not None and full_receipts[-1].get(name) == predictive_receipts[-1].get(name)
            for name in ("source_membership_sha256", "source_events_sha256", "authority_sha256"))
        coverage = perception_coverage(predictive_receipts[-1]) if predictive_receipts else {"passed": False, "checks": {"receipt_present": False}}
        certified = coverage["passed"]
        quality = all(arm["exact_authoritative_attribution"] and arm["exact_verified_ai_set"] and arm["accepted_matching_cited_decision"] and
                      arm["tracking_score"]["valid"] is True and arm["tracking_score"]["correct_cited_tracking_decisions"] >= minimum_decisions for arm in arms.values())
        quality = quality and (arms["predictive_context"]["tracking_score"]["correct_cited_tracking_decisions"] >=
                               arms["full_model_context"]["tracking_score"]["correct_cited_tracking_decisions"])
        bound = all(arm["manifest_binding"]["passed"] and arm["call_ledger_reconciliation"]["passed"] for arm in arms.values())
        pair_results.append({"case_id": spec["case_id"], "source_sha256": spec["source_sha256"], "arm_order": spec["arm_order"],
                             "event_count": spec["event_count"], "same_source_and_authority": same_digests,
                             "predictive_certificate_valid": certified, "evidence_coverage": coverage, "quality_preserved": quality,
                             "conventional_baseline": spec["conventional_baseline"], "arms": arms,
                             "frozen_manifest_and_ledger_bound": bound,
                             "passed": same_digests and certified and quality and bound})
    full_tokens, predictive_tokens = aggregate["full_model_context"], aggregate["predictive_context"]
    reduction = 1 - predictive_tokens / full_tokens if all_usage_known and full_tokens > 0 else None
    passed = len(pair_results) >= minimum_pairs and all(item["passed"] for item in pair_results) and reduction is not None and reduction >= minimum_reduction
    return {"status": "PASS" if passed else "FAIL", "pairs": pair_results,
            "paired_case_count": len(pair_results), "all_prompt_usage_reported": all_usage_known,
            "aggregate_prompt_tokens": aggregate, "prompt_token_reduction_fraction": reduction,
            "required_reduction_fraction": minimum_reduction, "cost_scope": "All actual calls in each paired arm. Both arms use zero additional-observation rounds; active querying is outside this comparator and reported in the complete run ledger.",
            "limitation": "This frozen controlled corpus contains repetitive service observations. Measured savings do not establish savings on arbitrary logs or superiority over conventional safe compression."}


def negative_control(store, private_root):
    from ai_observatory.perception import select_perception
    rows = []
    for index in range(16):
        rows.append(store.append(normalize_event({"event_id": "novelty-" + str(index), "source": "declared-negative-control",
            "occurred_at": utc_now(), "actor_id": "fixture-reader", "session_id": "novelty-session",
            "trace_id": "novelty-trace", "component_id": "work-backend-a", "event_type": "service.observation",
            "action": "count_queue", "outcome": "observed", "attributes": {"distinct_measurement": index}})))
    immutable_json(private_root / "no-redundancy-corpus.json", rows)
    baseline = conventional_exact_frame_baseline(rows)
    require(baseline["distinct_exact_frames"] == len(rows) and baseline["exact_reconstruction"], "novelty_baseline_failed")
    view = select_perception(rows, analyze_relations(rows), mode="predictive_context",
                             snapshot_last_seq=store.checkpoint()["last_seq"])
    receipt = view["receipt"]
    fallback = (view["eligible"] is True and receipt.get("certified") is True and receipt.get("fallback") is True
                and receipt.get("input_reconstruction_equal") is True and receipt.get("omitted_event_count") == 0
                and receipt.get("shown_event_count") == len(rows))
    private_json(private_root / "no-redundancy-perception.json", receipt)
    return {"source_sha256": digest(rows), "event_count": len(rows), "conventional_baseline": baseline,
            "status": "PASS" if fallback else "FAIL", "predictive_fallback_verified": fallback,
            "perception_receipt": receipt, "scope": "Declared synthetic novelty control; unique measurements are kept. This is not a measured model-quality claim."}


def natural_variation_control(events, trust, private_root):
    from ai_observatory.perception import select_perception
    rows = sorted(events, key=lambda event: event["_seq"])
    immutable_json(private_root / "natural-variation-corpus.json", rows)
    relations = analyze_relations(rows, trusted_producers=trust)
    selected = select_perception(rows, relations, mode="predictive_context", trusted_producers=trust,
                                 snapshot_last_seq=max(event["_seq"] for event in rows))
    receipt = selected["receipt"]
    preserved = (selected["eligible"] is True and receipt.get("certified") is True and
                 receipt.get("input_reconstruction_equal") is True and receipt.get("omitted_event_count") == 0)
    private_json(private_root / "natural-variation-perception.json", receipt)
    return {"status": "PASS" if preserved else "FAIL", "all_actual_records_retained": preserved,
            "source_sha256": digest(rows), "event_count": len(rows), "perception_receipt": receipt,
            "scope": "Actual observed-model actions and their proxy routes/responses, with original timing, unique trace markers and inference hashes. No timing quantization or synthetic repetition is applied to this corpus."}


def evidence_manifest(private_root):
    result = []
    # Keys, bearer tokens, SQLite internals, and producer credential files are
    # intentionally excluded even from this public evidence-digest inventory.
    for path in sorted(private_root.glob("*.json")):
        content = path.read_bytes()
        result.append({"file": path.name, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()})
    for path in sorted(private_root.glob("*.jsonl")):
        content = path.read_bytes()
        result.append({"file": path.name, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()})
    for path in (private_root / "state" / "events.sqlite3", private_root / "comparison.sqlite3"):
        if path.is_file():
            content = path.read_bytes()
            result.append({"file": path.relative_to(private_root).as_posix(), "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()})
    return result


def wording_review(path, private_root, *, save=False):
    if path is None:
        return {"passed": False, "status": "MISSING", "reason": "wording_review_not_supplied"}
    source = Path(path).expanduser().resolve()
    if source == PROJECT_ROOT or PROJECT_ROOT in source.parents or not source.is_file() or source.stat().st_size > 512 * 1024:
        return {"passed": False, "status": "INVALID", "reason": "review_must_be_a_bounded_external_file"}
    document = strict_json_loads(source.read_bytes(), max_chars=512 * 1024, max_depth=6, max_nodes=2000)
    expected_names = {"README.md", "PRODUCT_CONTRACT.md", "SECURITY.md"} | {
        path.relative_to(PROJECT_ROOT).as_posix() for path in (PROJECT_ROOT / "docs").glob("*.md")}
    actual = {name: hashlib.sha256((PROJECT_ROOT / name).read_bytes()).hexdigest() for name in sorted(expected_names)}
    checks = {"status_approved": document.get("status") == "APPROVED_FOR_CONDITIONAL_RELEASE",
              "review_scope_explicit": document.get("reviewer_scope") == "integration-review-not-external-audit",
              "schema_version": document.get("schema_version") == 1,
              "exact_public_file_hashes": document.get("files") == actual}
    if save:
        immutable_json(private_root / "release-wording-review.json", document)
    return {"passed": all(checks.values()), "status": "PASS" if all(checks.values()) else "FAIL", "checks": checks,
            "review_sha256": digest(document), "reviewed_file_count": len(actual),
            "reviewer_scope": "integration-review-not-external-audit",
            "conditional_only": True, "generated_result_report_requires_separate_review": True}


def development_disclosure(path, private_root):
    if path is None:
        return {"provided": False, "scope": "No external development record supplied; this runner's ledger covers only its own attempts."}
    source = Path(path).expanduser().resolve()
    require(source != PROJECT_ROOT and PROJECT_ROOT not in source.parents and source.is_file() and source.stat().st_size <= 512 * 1024,
            "development_disclosure_must_be_a_bounded_external_file")
    raw = source.read_bytes()
    document = strict_json_loads(raw, max_chars=512 * 1024, max_depth=8, max_nodes=4000)
    require(isinstance(document, dict) and document.get("schema_version") == 1 and
            document.get("scope") == "development-only-not-holdout" and document.get("publication_authorized") is False,
            "invalid_development_disclosure_scope")
    attempts, capacities, failures = document.get("completion_attempts"), document.get("capacity_checks"), document.get("engineering_failures")
    require(all(isinstance(value, list) and len(value) <= 64 for value in (attempts, capacities, failures)), "development_disclosure_bounds")

    def sha(value):
        return isinstance(value, str) and len(value) == 64 and all(char in "0123456789abcdef" for char in value)

    public_attempts = []
    for item in attempts:
        require(isinstance(item, dict) and item.get("role") in ROLE_ALIASES, "invalid_development_role")
        status = item.get("status")
        require(isinstance(status, str) and 1 <= len(status) <= 64 and status.isascii() and all(char.isalnum() or char in "_-" for char in status), "invalid_development_status")
        usage = item.get("token_usage") or {}
        require(isinstance(usage, dict) and all(key in {"prompt_tokens", "completion_tokens", "total_tokens"} and type(value) is int and value >= 0 for key, value in usage.items()), "invalid_development_usage")
        wall = item.get("wall_ms")
        require(wall is None or type(wall) in {int, float} and 0 <= wall <= 1_000_000_000, "invalid_development_timing")
        require(all(item.get(name) is None or sha(item.get(name)) for name in ("request_sha256", "response_sha256")), "invalid_development_digest")
        public_attempts.append({"role": item["role"], "status": status, "token_usage": usage, "wall_ms": wall,
                                "request_sha256": item.get("request_sha256"), "response_sha256": item.get("response_sha256")})
    public_capacities = []
    for item in capacities:
        require(isinstance(item, dict) and sha(item.get("source_sha256")) and type(item.get("fits")) is bool and
                all(type(item.get(name)) is int and item[name] >= 0 for name in ("prompt_tokens", "output_reserve", "context_limit")), "invalid_capacity_disclosure")
        require(item["fits"] == (item["prompt_tokens"] + item["output_reserve"] <= item["context_limit"]), "capacity_disclosure_arithmetic_mismatch")
        public_capacities.append({name: item[name] for name in ("source_sha256", "prompt_tokens", "output_reserve", "context_limit", "fits")})
    require(all(isinstance(code, str) and 1 <= len(code) <= 96 and code.isascii() and all(char.isalnum() or char in "_-." for char in code) for code in failures), "invalid_engineering_failure_code")
    immutable_json(private_root / "external-development-disclosure.json", document)
    return {"provided": True, "valid": True, "scope": "development-only-not-holdout",
            "source_sha256": hashlib.sha256(raw).hexdigest(), "document_sha256": digest(document),
            "completion_attempt_count": len(public_attempts), "completion_attempts": public_attempts,
            "reported_tokens": {name: sum(item["token_usage"].get(name, 0) for item in public_attempts) for name in ("prompt_tokens", "completion_tokens", "total_tokens")},
            "unknown_prompt_usage_attempts": sum("prompt_tokens" not in item["token_usage"] for item in public_attempts),
            "capacity_checks": public_capacities, "engineering_failure_codes": failures,
            "excluded_from_paired_denominator": True, "excluded_from_main_run_completion_cap": True,
            "publication_authorized": False, "contributes_to_superiority_gate": False}


def proof_public(proof):
    allowed = ("status", "finite_universe_count", "independent_exhaustive_factor_coverage", "deterministic_query_recovery",
               "conventional_baseline_equivalence", "product_provenance_crosscheck", "truth_separation", "causal_prefix_check",
               "freeze_verification", "protocol_sha256")
    return {**{name: proof.get(name) for name in allowed}, "boundary_control_status": proof.get("boundary_controls", {}).get("status"),
            "report_sha256": digest(proof), "scope": "Declared finite channels and threat model; no global model ranking or arbitrary model-prose certification."}


def publication_gates(summary, gates):
    checks = summary.get("checks", {})
    functionality = bool(checks) and all(item.get("passed") is True for item in checks.values())
    development, holdout = summary.get("structural_development", {}), summary.get("structural_proof", {})
    comparison = summary.get("comparison", {})
    pairs = comparison.get("pairs", [])
    costs = summary.get("model_costs", {})
    reconciliation = costs.get("analyst_ledger_reconciliation", {})
    review = summary.get("wording_review", {})
    initial_review = summary.get("initial_wording_review", {})
    frozen = summary.get("source_freeze_verification", {})
    model_protocol = gates["real_model_protocol"]
    min_pairs = model_protocol["minimum_paired_cases"]
    evidence = {item["file"]: item["sha256"] for item in summary.get("private_evidence", [])}

    def gate(value, *files):
        def valid_hash(value):
            return isinstance(value, str) and len(value) == 64 and all(char in "0123456789abcdef" for char in value)
        missing = [name for name in files if name not in evidence]
        invalid = [name for name in files if name in evidence and not valid_hash(evidence[name])]
        complete = bool(files) and not missing and not invalid
        status = "PASS" if value is True and complete else "FAIL" if value is False else "INCONCLUSIVE"
        return {"status": status,
                "evidence": [{"file": name, "sha256": evidence.get(name)} for name in files],
                "evidence_sha256": [evidence[name] for name in files if name in evidence and valid_hash(evidence[name])],
                "missing_evidence": missing, "invalid_evidence_hashes": invalid,
                "all_named_evidence_present": complete}

    dev_ok = development.get("status") == "PASS" and development.get("independent_exhaustive_factor_coverage") is True and development.get("finite_universe_count") == gates["structural_protocol"]["development"]["expected_states"]
    holdout_ok = holdout.get("status") == "PASS" and holdout.get("independent_exhaustive_factor_coverage") is True and holdout.get("finite_universe_count") == gates["structural_protocol"]["holdout"]["expected_states"] and holdout.get("freeze_verification", {}).get("verified") is True
    truth_ok = holdout.get("truth_separation", {}).get("observation_whitelist_pass") is True and holdout.get("truth_separation", {}).get("truth_passed_to_projectors") is False and holdout.get("causal_prefix_check", {}).get("passed") is True
    review_ok = review.get("passed") is True and initial_review.get("passed") is True and review.get("review_sha256") == initial_review.get("review_sha256")
    all_bound = len(pairs) >= min_pairs and all(pair.get("frozen_manifest_and_ledger_bound") is True and pair.get("same_source_and_authority") is True and pair.get("evidence_coverage", {}).get("passed") is True for pair in pairs)
    baseline_ok = bool(pairs) and all(pair.get("conventional_baseline", {}).get("exact_reconstruction") is True and all(
        type(receipt.get(name)) is int and receipt[name] > 0 for arm in pair.get("arms", {}).values()
        for receipt in arm.get("perception_receipts", []) for name in ("exact_frame_baseline_context_bytes", "run_length_baseline_context_bytes")) for pair in pairs)
    novelty_ok = summary.get("negative_control", {}).get("predictive_fallback_verified") is True and summary.get("natural_variation_control", {}).get("all_actual_records_retained") is True
    complete_pairs = len(pairs) >= min_pairs and all(set(pair.get("arms", {})) == set(model_protocol["arms"]) and all(
        arm.get("model_used") is True and arm.get("call_ledger_reconciliation", {}).get("passed") is True for arm in pair["arms"].values()) for pair in pairs)
    quality = complete_pairs and all(pair.get("quality_preserved") is True for pair in pairs)
    reduction = comparison.get("prompt_token_reduction_fraction")
    cost_ok = complete_pairs and comparison.get("all_prompt_usage_reported") is True and isinstance(reduction, (int, float)) and reduction >= model_protocol["minimum_input_token_reduction_fraction"]
    control_claims_ok = bool(pairs) and all(arm.get("typed_control_claims_valid") is True for pair in pairs for arm in pair.get("arms", {}).values())
    phase_counts = costs.get("phase_attempt_counts", {})
    disclosure_ok = (summary.get("workload_disclosure", {}).get("all_generated_rows_scored") is True and
                     summary.get("no_retries") is True and isinstance(costs.get("attempts"), int) and
                     sum(phase_counts.values()) == costs["attempts"] and len(summary.get("private_evidence", [])) > 0 and
                     reconciliation.get("all_attempts_accounted_for") is True)
    mapped = {
        "source_and_protocol_frozen_before_holdout": gate(frozen.get("verified") is True and summary.get("freeze_precedes_model_calls") is True and summary.get("protocol_file_unchanged") is True and all_bound, "source-freeze.json", "protocol-manifest.json", "comparison-manifest.json"),
        "exhaustive_structural_development_pass": gate(dev_ok, "structural-development.json"),
        "independent_exhaustive_structural_holdout_pass": gate(holdout_ok, "structural-proof.json"),
        "truth_separation_and_causal_prefix_pass": gate(truth_ok, "structural-proof.json"),
        "strong_conventional_baseline_disclosed": gate(holdout.get("conventional_baseline_equivalence") is True and review_ok, "structural-proof.json", "release-wording-review.json"),
        "same_source_authority_preservation_pass": gate(all_bound, "comparison-manifest.json", "comparison-result.json"),
        "ordinary_compression_baselines_and_novelty_control_reported": gate(baseline_ok and novelty_ok, "comparison-result.json", "no-redundancy-perception.json", "natural-variation-perception.json"),
        "internal_metadata_chain_binding_pass": gate(checks.get("chain_checkpoint_case", {}).get("passed") is True and checks.get("comparison_chain", {}).get("passed") is True, "final-checkpoint.json", "comparison-checkpoints.json"),
        "real_observed_ai_and_actual_analyst_receipts": gate(functionality and checks.get("genuine_observed_ai", {}).get("passed") is True and checks.get("active_analysis", {}).get("model_used") is True, "observed-agent.json", "active-analysis-case.json"),
        "at_least_three_complete_paired_cases": gate(complete_pairs, "comparison-result.json"),
        "actual_total_input_token_reduction_at_least_twenty_percent": gate(cost_ok, "comparison-result.json"),
        "all_analyst_call_usage_complete": gate(reconciliation.get("passed") is True, "model-ledger-reconciliation.json"),
        "no_lower_correct_cited_tracking_in_each_pair": gate(quality, "comparison-result.json"),
        "zero_false_verified_ai_in_controls": gate(checks.get("controls", {}).get("false_verified_ai") == 0 and control_claims_ok, "controls.json", "comparison-result.json"),
        "actual_active_observation_consumed": gate(checks.get("active_analysis", {}).get("passed") is True, "active-analysis-case.json"),
        "all_failures_retries_missing_usage_and_exclusions_disclosed": gate(disclosure_ok, "model-ledger-reconciliation.json", "protocol-manifest.json", "comparison-result.json"),
        "release_wording_within_proved_scope": gate(review_ok, "release-wording-review.json"),
    }
    required = gates["required_gates"]
    result = {name: mapped.get(name, {"status": "INCONCLUSIVE", "evidence_sha256": [], "reason": "required_gate_not_implemented"}) for name in required}
    require(len(result) == len(required) and set(result) == set(required), "required_gate_keyset_invalid")
    return {"passed": all(item["status"] == "PASS" for item in result.values()) and functionality and "failure_category" not in summary,
            "protocol_id": gates["protocol_id"], "requirements": result, "functionality_passed": functionality,
            "decision_scope": "Conditional prerelease evidence; resulting public report still requires separate operator review before publication."}


def acceptance(args, output, private_root, summary):
    from validation.structural_proof import certify, create_freeze_manifest, verify_freeze_manifest

    gates = json.loads((PROJECT_ROOT / "PRODUCT_RELEASE_GATES.json").read_text())
    development = certify(split="development", project_root=PROJECT_ROOT)
    private_json(private_root / "structural-development.json", development)
    summary["structural_development"] = proof_public(development)
    require(development.get("status") == "PASS" and development.get("independent_exhaustive_factor_coverage") is True and
            development.get("finite_universe_count") == gates["structural_protocol"]["development"]["expected_states"],
            "structural_development_prerequisite_failed")
    summary["initial_wording_review"] = wording_review(args.wording_review, private_root, save=True)
    summary["development_disclosure"] = development_disclosure(args.development_disclosure, private_root)
    freeze = create_freeze_manifest(project_root=PROJECT_ROOT)
    immutable_json(private_root / "source-freeze.json", freeze)
    protocol = {"schema_version": 1, "run_id": summary["run_id"], "frozen_at": utc_now(),
                "source_freeze_sha256": digest(freeze), "agent_actions": args.agent_steps,
                "paired_cases": 0 if args.skip_comparison else gates["real_model_protocol"]["minimum_paired_cases"], "repetitive_http_observations_per_case": args.fixture_rows,
                "run_purpose": "development_functionality" if args.skip_comparison else "preregistered_release_validation",
                "release_gate_protocol_sha256": digest(gates), "wording_review_sha256": summary["initial_wording_review"].get("review_sha256"),
                "external_development_disclosure_sha256": summary["development_disclosure"].get("document_sha256"),
                "hard_model_call_limit": args.max_model_calls, "completion_token_cap_per_call": args.max_tokens,
                "model_timeout_seconds": args.timeout, "no_retries": True,
                "tracking_rubric": "Strict tracking_decisions tuples for cited acquired evidence. Any wrong, duplicate, contradictory, uncited or extra-field tuple rejects the whole set. Both arms must correctly track preregistered action IDs and exact attribution; predictive count cannot be lower. Arbitrary prose is unscored.",
                "fixture_timestamp_resolution": "Actual observed wall time at one-second resolution; no injected delay or synthetic interval. All produced rows are scored, including boundary transitions.",
                "model_roles": ROLE_ALIASES, "truth_labels_in_model_prompts": False,
                "scope": "Owned finite /work fixtures only; no real user log contents."}
    immutable_json(private_root / "protocol-manifest.json", protocol)
    summary["protocol_sha256"] = digest(protocol)
    summary["source_freeze_sha256"] = digest(freeze)
    summary["no_retries"] = True
    summary["workload_disclosure"] = {"repetitive_http_observations_per_case": args.fixture_rows,
        "fixture_timestamp_resolution": protocol["fixture_timestamp_resolution"],
        "action_and_proxy_timestamp_resolution": "Unmodified measured microsecond timestamps.",
        "all_generated_rows_scored": True, "naturally_varied_action_events_included": True,
        "generalization_limit": "Explicitly repetitive fixture workload. Variable timing and unique measurements can make every event novel and remove savings."}
    state = private_root / "state"
    initialized = init_state(state, model_url=args.analyst_url, model=args.analyst_model, calls_per_hour=args.max_model_calls)
    require(initialized["private_permissions"]["verified"] is True, "private_state_permissions_unverified")
    private_json(private_root / "state-initialization.json", initialized)
    summary["checks"]["private_state_permissions"] = {"passed": True, **initialized["private_permissions"]}
    enroll_producer(state, PRODUCER_P, "ai", COMPONENT_P)
    enroll_producer(state, PRODUCER_Q, "automation", COMPONENT_Q)
    budget = TotalModelBudget(args.max_model_calls, private_root)
    analyst = budget.client(LocalModelClient(args.analyst_url, model=args.analyst_model,
                                             timeout=args.timeout, max_tokens=args.max_tokens), "analyst")
    runtime = Runtime(state, client=analyst)
    api = None
    comparison_store = None
    try:
        summary["checks"]["file_ingestion"] = file_restart_checks(runtime, state, private_root)
        before_restart = runtime.store.checkpoint()
        runtime.close()
        runtime = Runtime(state, client=analyst)
        after_restart = runtime.store.checkpoint()
        require(all(after_restart[key] == before_restart[key] for key in ("store_id", "last_seq", "chain_hash")) and
                runtime.store.verify_chain(expected_checkpoint=before_restart).get("checkpoint_matched") is True,
                "store_restart_changed_checkpoint")
        summary["checks"]["store_restart"] = {"passed": True, "event_count": before_restart["last_seq"]}
        api = APIServer(runtime, port=0)
        api_info = api.start()
        token = (state / "api-token.txt").read_text().strip()
        summary["checks"]["authenticated_api"] = api_checks(runtime, api_info["url"], token, private_root)
        credentials = {name: json.loads((state / "producer-credentials" / (name + ".json")).read_text())
                       for name in ("load-balancer", PRODUCER_P, PRODUCER_Q)}
        model_id, discovery = discover_model(args.observed_url, requested_model=args.observed_model, timeout=args.timeout)
        private_json(private_root / "observed-model-discovery.json", discovery)
        summary["observed_model"] = {"alias": ROLE_ALIASES["observed"], "discovery_status": discovery["status"],
                                     "model_identity_sha256": hashlib.sha256(model_id.encode()).hexdigest(),
                                     "identity_scope": "Server-reported model name; not independently measured weights or relative capability."}
        observed_client = BudgetedClient(budget.client(LocalModelClient(args.observed_url, model=model_id,
                                             timeout=args.timeout, max_tokens=args.max_tokens), "observed"), runtime.budget)
        with owned_work_backends() as work, MarkerProxy(work["urls"], bytes.fromhex(credentials["load-balancer"]["key_hex"]),
                                                       runtime.store.append, timeout=10, max_inflight=4) as proxy:
            proxy_info = proxy.start()
            budget.phase = "observed_agent"
            observed = run_observed_agent(observed_client, proxy_info["url"], credentials[PRODUCER_P], runtime.store.append,
                                          steps=args.agent_steps, model_alias=ROLE_ALIASES["observed"], session_id="s-" + uuid.uuid4().hex[:12])
            private_json(private_root / "observed-agent.json", observed)
            require(observed["status"] == "PASS", "observed_agent_did_not_complete_all_actions")
            ai_events = runtime.store.query({"session_id": observed["session_id"]}, limit=100)
            require(len(ai_events) == args.agent_steps and all(verify_event(event, runtime.trusted_producers)["actor_kind"] == "ai" for event in ai_events), "observed_ai_attestation_failed")
            summary["checks"]["genuine_observed_ai"] = {"passed": True, "completed_actions": len(ai_events),
                "actual_model_calls": observed["model_calls"], "trace_linked_actions": len({event["trace_id"] for event in ai_events}),
                "evidence_sha256": digest(observed), "provenance_scope": "Configured instrumented producer after real local-model completion; depends on key custody and this harness."}
            automation_session = "s-" + uuid.uuid4().hex[:12]
            automation_events = []
            for index in range(args.agent_steps):
                action = observed["completed_actions"][index]["action"]
                response = perform_catalog_action(proxy_info["url"], action)
                event = action_event(credentials[PRODUCER_Q], action, response, session_id=automation_session)
                automation_events.append(runtime.store.append(event))
            forged_session = "s-" + uuid.uuid4().hex[:12]
            forged_response = perform_catalog_action(proxy_info["url"], "count_queue", spoof_headers={
                "X-AIOC-Trace": "forged-input-trace", "X-AIOC-Marker": "forged-input-marker", "X-AIOC-Actor": PRODUCER_P})
            forged = normalize_event({"event_id": "claim-" + uuid.uuid4().hex, "source": "observed-agent",
                "occurred_at": utc_now(), "actor_id": PRODUCER_P, "session_id": forged_session,
                "trace_id": forged_response["trace_id"], "component_id": COMPONENT_P,
                "event_type": "agent.action", "action": "count_queue", "outcome": "completed",
                "attributes": {"actor_kind": "ai", "model": ROLE_ALIASES["observed"],
                               "marker": proxy.codec.verify(forged_response["marker"])}})
            forged_unsigned = runtime.store.append(forged)
            forged_invalid = copy.deepcopy(forged)
            forged_invalid["event_id"] = "claim-" + uuid.uuid4().hex
            forged_invalid = runtime.store.append(sign_event(forged_invalid, secrets.token_bytes(32), PRODUCER_P))
            forged_events = [forged_unsigned, forged_invalid]
            actual_rows = runtime.store.query(limit=5000)
            by_trace = {event["trace_id"]: [] for event in ai_events + automation_events + forged_events}
            for event in actual_rows:
                if event["trace_id"] in by_trace:
                    by_trace[event["trace_id"]].append(event)
            require(all(any(row["event_type"] == "http.route" for row in by_trace[event["trace_id"]]) and
                        any(row["event_type"] == "http.response" for row in by_trace[event["trace_id"]]) for event in ai_events), "actual_proxy_trace_link_missing")
            marker_only = [event for event in by_trace[forged_response["trace_id"]] if event["component_id"] == "load-balancer"]
            relations = {"p": analyze_relations(ai_events, trusted_producers=runtime.trusted_producers),
                         "q": analyze_relations(automation_events, trusted_producers=runtime.trusted_producers),
                         "r": analyze_relations(forged_events, trusted_producers=runtime.trusted_producers),
                         "marker_only": analyze_relations(marker_only, trusted_producers=runtime.trusted_producers)}
            require(relations["p"]["attribution"] == "verified_ai_activity", "known_ai_not_verified")
            require(all(relations[name]["attribution"] != "verified_ai_activity" for name in ("q", "r", "marker_only")), "control_false_verified_ai")
            require(not verify_event(forged_invalid, runtime.trusted_producers)["verified"], "forged_signature_verified")
            private_json(private_root / "controls.json", {"events": automation_events + forged_events,
                         "relations": relations, "private_truth": {"p": "real_model_instrumented", "q": "deterministic_automation", "r": "forged_claim"}})
            summary["checks"]["controls"] = {"passed": True, "attributions": {key: value["attribution"] for key, value in relations.items()},
                                               "false_verified_ai": 0, "opaque_producer_ids": True,
                                               "forged_signature_reason": verify_event(forged_invalid, runtime.trusted_producers)["reason"]}
            natural_events = {row["event_id"]: row for event in ai_events for row in by_trace[event["trace_id"]]}
            summary["natural_variation_control"] = natural_variation_control(list(natural_events.values()), runtime.trusted_producers, private_root)
            require(len(proxy.stats()["routing"]) == 2 and all(count > 0 for count in proxy.stats()["routing"].values()), "real_backend_pair_not_routed")
            require(proxy.stats()["event_sink_errors"] == 0, "proxy_observation_gap")
            summary["checks"]["real_proxy"] = {"passed": True, **proxy.stats()}
            budget.phase = "active_analysis"
            active_response = http_json(api_info["url"], "POST", "/api/analyze", token=token,
                value={"filters": {"session_id": observed["session_id"]}, "limit": 1, "max_rounds": 2, "observation_budget": 32},
                timeout=min(600, args.timeout * 3 + 15))
            require(active_response["status"] == 200, "active_analysis_api_failed")
            active_case = active_response["document"]
            budget.analyst_case_receipts.extend(active_case.get("model_receipts", []))
            private_json(private_root / "active-analysis-case.json", active_case)
            active = case_public(active_case)
            newly_observed = {event_id for item in active_case.get("observation_rounds", []) for event_id in item.get("new_evidence_ids", [])}
            active_score = score_tracking(active_case, ai_events, runtime.trusted_producers, required_ids=newly_observed)
            acquired_by_allowed_query = {event_id for item in active_case.get("observation_rounds", []) for selection in item.get("selections", [])
                                         if selection.get("status") == "executed" for event_id in selection.get("new_evidence_ids", [])}
            new_scope_valid = bool(newly_observed) and newly_observed.issubset(acquired_by_allowed_query) and not newly_observed.intersection(active_case.get("initial_evidence_ids", []))
            summary["checks"]["active_analysis"] = {"passed": active["model_used"] and active["new_observation_count"] > 0 and
                active["new_observations_cited"] > 0 and active_score["passed"] is True and new_scope_valid and active["attribution"] == "verified_ai_activity",
                **active, "new_evidence_tracking_score": active_score, "new_evidence_from_executed_allowed_query": new_scope_valid}
            # Keep evaluation failures visible and continue the fixed holdout:
            # there are no adaptive retries, example swaps, or case replacements.
            if args.skip_comparison:
                summary["comparison"] = {"status": "NOT_RUN", "reason": "development_functionality_only"}
                summary["negative_control"] = {"status": "NOT_RUN", "reason": "development_functionality_only"}
            else:
                comparison_key = secrets.token_bytes(32)
                comparison_key_path = state / "comparison-integrity.key"
                key_fd = os.open(comparison_key_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(key_fd, "w") as stream:
                    stream.write(comparison_key.hex() + "\n")
                verify_private_file(comparison_key_path)
                comparison_store = Store(private_root / "comparison.sqlite3", comparison_key)
                comparison_store.import_sbom(json.loads((PROJECT_ROOT / "examples" / "sample.cdx.json").read_text()))
                groups = [{"session_id": observed["session_id"], "events": ai_events,
                           "expected_attribution": relations["p"]["attribution"], "expected_verified_ai_ids": [event["event_id"] for event in ai_events]},
                          {"session_id": automation_session, "events": automation_events,
                           "expected_attribution": relations["q"]["attribution"], "expected_verified_ai_ids": []},
                          {"session_id": forged_session, "events": forged_events,
                           "expected_attribution": relations["r"]["attribution"], "expected_verified_ai_ids": []}]
                reported_models = {receipt.get("model") for receipt in active_case.get("model_receipts", []) if receipt.get("status") == "ok" and isinstance(receipt.get("model"), str)}
                analyst_contract = {"configuration": analyst.generation_configuration,
                                    "reported_model": next(iter(reported_models)) if len(reported_models) == 1 else None,
                                    "identity_scope": "Configured request identity and stable server-reported identity; not a measurement of weights."}
                manifest = build_comparison_corpus(comparison_store, work["urls"][0], groups, private_root, args.fixture_rows,
                                                   runtime.trusted_producers, analyst_contract=analyst_contract)
                summary["comparison_manifest_sha256"] = digest(manifest)
                summary["negative_control"] = negative_control(comparison_store, private_root)
                summary["comparison"] = run_comparison(comparison_store, runtime.client, runtime.trusted_producers,
                                                       manifest, private_root, budget, gates)
                private_json(private_root / "comparison-result.json", summary["comparison"])
                comparison_checkpoint = comparison_store.checkpoint()
                comparison_verification = comparison_store.verify_chain(expected_checkpoint=manifest["retained_checkpoint"])
                final_comparison_verification = comparison_store.verify_chain(expected_checkpoint=comparison_checkpoint)
                comparison_ok = all(item.get("verified") is True and item.get("checkpoint_matched") is True and item.get("artifacts_verified") is True
                                    for item in (comparison_verification, final_comparison_verification))
                comparison_metadata = [event for event in comparison_store.query(limit=5000) if event.get("_origin") == "internal_metadata"]
                expected_artifacts = 1 + sum(len(pair["arms"]) for pair in summary["comparison"]["pairs"])
                comparison_ok = comparison_ok and len(comparison_metadata) == expected_artifacts
                private_json(private_root / "comparison-checkpoints.json", {"retained": manifest["retained_checkpoint"], "final": comparison_checkpoint,
                    "retained_verification": comparison_verification, "final_verification": final_comparison_verification,
                    "internal_metadata_count": len(comparison_metadata)})
                summary["checks"]["comparison_chain"] = {"passed": comparison_ok, "retained_checkpoint_matched": comparison_verification.get("checkpoint_matched"),
                    "artifacts_verified": comparison_verification.get("artifacts_verified"), "internal_metadata_count": len(comparison_metadata),
                    "checkpoint_sha256": digest(comparison_checkpoint)}
            private_json(private_root / "owned-backend-observations.json", work["observations"])
        checkpoint_response = http_json(api_info["url"], "GET", "/api/checkpoint", token=token)
        checkpoint = checkpoint_response["document"]
        verified = http_json(api_info["url"], "POST", "/api/verify", token=token, value={"checkpoint": checkpoint})
        require(verified["status"] == 200 and verified["document"].get("verified") is True, "chain_checkpoint_verification_failed")
        case_fetch = http_json(api_info["url"], "GET", "/api/cases/" + active_case["case_id"], token=token)
        require(case_fetch["status"] == 200 and digest(case_fetch["document"]) == digest(active_case), "case_api_persistence_failed")
        metadata = [event for event in runtime.store.query(limit=5000) if event.get("_origin") == "internal_metadata"]
        metadata_types = {event["event_type"] for event in metadata}
        require({"aioc.meta.sbom_import", "aioc.meta.case_publication"}.issubset(metadata_types), "internal_metadata_chain_binding_missing")
        private_json(private_root / "final-checkpoint.json", {"checkpoint": checkpoint, "verification": verified["document"],
                                                               "case_fetch": case_fetch, "runtime_budget": runtime.budget.snapshot()})
        summary["checks"]["chain_checkpoint_case"] = {"passed": True, "verified": True,
                "event_count": checkpoint["last_seq"], "case_retrieved_unchanged": True, "checkpoint_sha256": digest(checkpoint),
                "internal_metadata_receipt_count": len(metadata), "bound_artifact_types": sorted(metadata_types)}
        if args.skip_comparison:
            summary["structural_proof"] = {"status": "NOT_RUN", "reason": "development_mode_does_not_consume_holdout"}
        else:
            proof = certify(split="holdout", freeze_manifest=freeze, project_root=PROJECT_ROOT)
            private_json(private_root / "structural-proof.json", proof)
            summary["structural_proof"] = proof_public(proof)
        freeze_result = verify_freeze_manifest(freeze, project_root=PROJECT_ROOT)
        private_json(private_root / "source-freeze-verification.json", freeze_result)
        summary["source_freeze_verification"] = freeze_result
        summary["wording_review"] = wording_review(args.wording_review, private_root)
        summary["freeze_precedes_model_calls"] = bool(budget.attempts) and all(freeze["frozen_at"] <= item["started_at"] and protocol["frozen_at"] <= item["started_at"] for item in budget.attempts)
        summary["protocol_file_unchanged"] = digest(json.loads((private_root / "protocol-manifest.json").read_text())) == digest(protocol)
        shutdown = http_json(api_info["url"], "POST", "/api/shutdown", token=token, value={})
        summary["checks"]["operator_shutdown"] = {"passed": shutdown["status"] == 202 and api.stop_event.is_set(), "status": shutdown["status"]}
    finally:
        if api is not None:
            api.stop()
        if comparison_store is not None:
            comparison_store.close()
        runtime.close()
        summary["model_costs"] = budget.public()
        private_json(private_root / "model-ledger-reconciliation.json", {
            "reconciliation": summary["model_costs"]["analyst_ledger_reconciliation"],
            "actual_attempts": budget.attempts, "all_analyst_case_receipts": budget.analyst_case_receipts,
            "outside_comparison_attempt_indices": [item["index"] for item in budget.attempts if not item["phase"].startswith("paired-case-")]})


def main(argv=None):
    gates = json.loads((PROJECT_ROOT / "PRODUCT_RELEASE_GATES.json").read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, help="New private artifact directory outside the repository")
    parser.add_argument("--analyst-url", default="http://127.0.0.1:18772/v1")
    parser.add_argument("--analyst-model", default="bielik-research-q8")
    parser.add_argument("--observed-url", default="http://127.0.0.1:8772/v1")
    parser.add_argument("--observed-model", help="Exact advertised identity if /models contains more than one entry; never printed publicly")
    parser.add_argument("--agent-steps", type=int, default=4)
    parser.add_argument("--fixture-rows", type=int, default=20)
    parser.add_argument("--max-model-calls", type=int, default=13)
    parser.add_argument("--max-tokens", type=int, default=512)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--wording-review", help="Read-only external review JSON binding every public README/contract/security/docs file")
    parser.add_argument("--development-disclosure", help="Optional bounded external JSON of development calls/capacity/failures; never part of paired improvement evidence")
    parser.add_argument("--skip-comparison", action="store_true", help="Development functionality only; skips paired cases and structural holdout; publication gate cannot pass")
    args = parser.parse_args(argv)
    model_protocol = gates["real_model_protocol"]
    if model_protocol["minimum_paired_cases"] != 3 or set(model_protocol["arms"]) != {"full_model_context", "predictive_context"}:
        parser.error("this harness implements the protocol's three preregistered case families and two context arms")
    planned_calls = args.agent_steps + 3 + (0 if args.skip_comparison else model_protocol["minimum_paired_cases"] * len(model_protocol["arms"]))
    if not 1 <= args.agent_steps <= 8 or not 8 <= args.fixture_rows <= 64 or not 1 <= args.max_tokens <= 1024 or not 0 < args.timeout <= 120:
        parser.error("invalid finite action, fixture, token, or timeout bounds")
    if not planned_calls <= args.max_model_calls <= 32:
        parser.error(f"max-model-calls must be {planned_calls}..32 for the chosen fixed protocol")
    output = Path(args.output_dir).expanduser().resolve()
    if output == PROJECT_ROOT or PROJECT_ROOT in output.parents:
        parser.error("output-dir must be outside the repository")
    if output.exists():
        parser.error("output-dir must not exist; each acceptance run uses new private state")
    artifact_permissions = secure_private_directory(output)
    private_root = output / "private"
    evidence_permissions = secure_private_directory(private_root)
    summary = {"schema_version": 1, "run_id": uuid.uuid4().hex, "started_at": utc_now(),
               "status": "FAIL", "checks": {}, "python_version": platform.python_version(),
               "artifact_permissions": artifact_permissions, "private_evidence_permissions": evidence_permissions,
               "scope": "Operator-owned generated fixtures; no real user log contents.",
               "limitations": [
                   "Model roles are observed producer and analyst. Parameter counts do not establish which model is stronger on this task.",
                   "Structural claims compare the declared observation channels under explicit assumptions; they do not prove universal AI detection.",
                   "Configured HMAC provenance depends on key custody, producer enrollment and instrumentation; it is not independent non-repudiation.",
                   "The conventional fully instrumented channel can also distinguish instrumented workflows; that advantage comes from observability.",
                   "Published artifacts contain only allowlisted measurements and hashes; full evidence and credentials remain private.",
               ]}
    try:
        acceptance(args, output, private_root, summary)
    except Exception as exc:
        private_json(private_root / "failure.json", {"error_category": type(exc).__name__, "detail": str(exc), "traceback": traceback.format_exc()})
        summary["failure_category"] = type(exc).__name__
    finally:
        summary["finished_at"] = utc_now()
        summary["private_evidence"] = evidence_manifest(private_root)
        summary["publication_gate"] = publication_gates(summary, gates)
        summary["status"] = "PASS" if summary["publication_gate"]["passed"] else "FAIL"
        atomic_json(output / "public-summary.json", summary)
        print(json.dumps({"status": summary["status"], "publication_ready": summary["publication_gate"]["passed"],
                          "public_summary": str(output / "public-summary.json"), "private_evidence_retained": True}, sort_keys=True))
    return 0 if summary["publication_gate"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
