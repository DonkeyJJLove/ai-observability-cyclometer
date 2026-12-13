"""Finite executable certificate of a conditional observation-channel theorem.

This is an exhaustive finite execution-model check, not a real-model benchmark.
Projection code never receives the truth ledger. The validator independently
implements chain/producer verification and checks fibers and query recovery.
Public fixture keys below are solely for this finite model, never deployment.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import hmac
import itertools
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from ai_observatory.events import SEMANTIC_FIELDS, STORAGE_FIELDS, canonical_bytes, normalize_event, utc_now
from ai_observatory.provenance import sign_event, verify_event
from ai_observatory.store import Store

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = "PRODUCT_RELEASE_GATES.json"
CHAIN_KEY = b"public-finite-proof-chain-key-only"
OBSERVER_KEY = b"public-finite-proof-observer-only"
AI_KEY = b"public-finite-proof-ai-key-only!!"
SERVICE_KEY = b"public-finite-proof-service-only!"
FORGED_KEY = b"public-finite-proof-wrong-key!!!!"
BACKENDS = ("edge-a", "edge-b")
TRUST = {"proof-observer": {"actor_kind": "observer", "component_id": "load-balancer", "key_hex": OBSERVER_KEY.hex()}}
for _backend in BACKENDS:
    TRUST["proof-ai-" + _backend] = {"actor_kind": "ai", "component_id": _backend, "key_hex": AI_KEY.hex()}
    TRUST["proof-service-" + _backend] = {"actor_kind": "service", "component_id": _backend, "key_hex": SERVICE_KEY.hex()}


def _digest(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _pack_digest(values: list[dict]) -> str:
    digest = hashlib.sha256(b"aioc-finite-observation-pack-v1\x00")
    for item in values:
        encoded = canonical_bytes(item)
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    return digest.hexdigest()


def _protocol(root: Path = ROOT) -> dict:
    return json.loads((root / PROTOCOL_PATH).read_text(encoding="utf-8"))


def create_freeze_manifest(project_root: str | Path | None = None) -> dict:
    root = Path(project_root).resolve() if project_root else ROOT
    protocol = _protocol(root)
    paths = sorted({path.relative_to(root).as_posix() for directory in ("ai_observatory", "validation", "scripts", "tests")
                    for path in (root / directory).glob("*.py")}
                   | {path.relative_to(root).as_posix() for pattern in ("*.py", "*.json")
                      for path in (root / "examples").glob(pattern)}
                   | {path.relative_to(root).as_posix() for path in (root / "ai_observatory" / "static").glob("*") if path.is_file()}
                   | {PROTOCOL_PATH, "PRODUCT_CONTRACT.md", "pyproject.toml", "docs/STRUCTURAL_ADVANTAGE.md"})
    hashes = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in paths}
    return {"schema_version": 1, "protocol_id": protocol["protocol_id"], "protocol_sha256": hashes[PROTOCOL_PATH],
            "frozen_at": utc_now(), "source_hashes": hashes,
            "development_holdout_separation": {"development_horizon": protocol["structural_protocol"]["development"]["horizon"],
                                              "holdout_horizon": protocol["structural_protocol"]["holdout"]["horizon"],
                                              "holdout_used_for_tuning": False}}


def verify_freeze_manifest(manifest: dict, project_root: str | Path | None = None) -> dict:
    root = Path(project_root).resolve() if project_root else ROOT
    problems = []
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1 or not isinstance(manifest.get("source_hashes"), dict):
        return {"verified": False, "problems": ["malformed_freeze_manifest"]}
    current = create_freeze_manifest(root)
    if manifest.get("protocol_id") != current["protocol_id"] or manifest.get("protocol_sha256") != current["protocol_sha256"]:
        problems.append("protocol_changed")
    if manifest["source_hashes"] != current["source_hashes"]:
        problems.append("source_set_or_content_changed")
    if manifest.get("development_holdout_separation") != current["development_holdout_separation"]:
        problems.append("holdout_separation_not_declared")
    return {"verified": not problems, "problems": problems, "freeze_sha256": _digest(manifest)}


def _expected_producer(mode: str) -> tuple[bool, str, str]:
    if mode == "configured_ai":
        return True, "ai", "valid_configured_producer_attestation"
    if mode == "service":
        return True, "service", "valid_configured_producer_attestation"
    return False, "unknown", "signature_mismatch" if mode == "forged_ai" else "missing_attestation"


def _make_execution(visible: int, routes: tuple[str, ...], parent_mode: str,
                    producer_mode: str, version: str) -> tuple[dict, dict]:
    """Produce captured operational observations and a SEPARATE truth ledger.

    Request IDs and clocks depend only on elapsed request index. They do not
    encode the route schedule, split, world index or any future operation.
    """
    ordinary = []
    emitted = []
    checkpoints = []
    expected_routes, expected_parents, expected_producers = [], [], []
    with Store(":memory:", CHAIN_KEY) as store:
        inventory = store.import_sbom({"bomFormat": "CycloneDX", "specVersion": "1.6",
            "components": [{"bom-ref": backend, "name": backend, "version": version} for backend in BACKENDS],
            "dependencies": [{"ref": backend, "dependsOn": []} for backend in BACKENDS]})
        for index, backend in enumerate(routes):
            request_id, work_id = f"request-{index:04d}", f"work-{index:04d}"
            stamp = f"2026-01-01T00:00:{index:02d}.000000Z"
            parent_id = "" if index == 0 or parent_mode == "independent" else (f"work-{index-1:04d}" if parent_mode == "chain" else "work-0000")
            trace_id = f"trace-{index:04d}" if parent_mode == "independent" else "trace-0000"
            plain = {"request_id": request_id, "occurred_at": stamp, "method": "POST",
                     "path": f"/owned/operation-{visible}", "status": 200, "response_bytes": 32}
            ordinary.append(plain)
            marker = {"verified": True, "trace_id": trace_id, "actor_id": "declared-client",
                      "backend_id": backend, "cohort": "baseline", "issuer": "finite-owned-proxy",
                      "issued_at": 1767225600 + index, "expires_at": 1767225900 + index}
            route = sign_event({"event_id": f"route-{index:04d}", "source": "finite-owned-observer",
                "occurred_at": stamp, "actor_id": "declared-client", "trace_id": trace_id,
                "component_id": "load-balancer", "event_type": "http.route", "action": "route", "outcome": "success",
                "attributes": {"request_id": request_id, "backend_id": backend, "marker": marker}}, OBSERVER_KEY, "proof-observer")
            work = normalize_event({"event_id": work_id, "source": "finite-owned-workflow", "occurred_at": stamp,
                "actor_id": "declared-client", "trace_id": trace_id, "parent_id": parent_id,
                "component_id": backend, "event_type": "work.step", "action": "step", "outcome": "success",
                "attributes": {"request_id": request_id, "component_version": version}})
            if producer_mode != "unsigned":
                producer = ("proof-service-" if producer_mode == "service" else "proof-ai-") + backend
                key = SERVICE_KEY if producer_mode == "service" else (FORGED_KEY if producer_mode == "forged_ai" else AI_KEY)
                work = sign_event(work, key, producer)
            store.append(route)
            store.append(work)
            emitted.extend([route, work])
            checkpoints.append(store.checkpoint())
            expected_routes.append([request_id, backend])
            expected_parents.append([work_id, parent_id])
            verified, kind, reason = _expected_producer(producer_mode)
            expected_producers.append([work_id, verified, kind, reason])
        bundle = {"ordinary": ordinary, "events": store.query(limit=5000), "inventory": inventory,
                  "checkpoint": store.checkpoint(), "prefix_checkpoints": checkpoints,
                  "store_id": store.stats()["store_id"]}
        if not store.verify_chain(bundle["checkpoint"])["verified"]:
            raise AssertionError("product chain rejected its own finite fixture")
    truth = {"route_backends": expected_routes, "parent_links": expected_parents,
             "declared_component_versions": [[backend, version] for backend in BACKENDS],
             "producer_verification": expected_producers}
    return bundle, truth


def _independent_producer(event: dict) -> dict:
    """Validator implementation deliberately does not call verify_event."""
    result = {"verified": False, "actor_kind": "unknown", "producer": None, "reason": "missing_attestation"}
    attestation = event.get("attestation")
    if attestation is None:
        return result
    if not isinstance(attestation, dict) or set(attestation) != {"version", "algorithm", "producer", "signature"}:
        return {**result, "reason": "unsupported_attestation"}
    producer = attestation.get("producer")
    result["producer"] = producer
    config = TRUST.get(producer) if isinstance(producer, str) else None
    if config is None:
        return {**result, "reason": "untrusted_producer"}
    if event.get("component_id") != config["component_id"]:
        return {**result, "reason": "component_mismatch"}
    if type(attestation["version"]) is not int or attestation["version"] != 1 or attestation["algorithm"] != "hmac-sha256":
        return {**result, "reason": "unsupported_attestation"}
    payload = {"version": 1, "algorithm": "hmac-sha256", "producer": producer,
               "event": {name: event[name] for name in SEMANTIC_FIELDS}}
    expected = hmac.new(bytes.fromhex(config["key_hex"]), b"aioc.producer-attestation.v1\x00" + canonical_bytes(payload), hashlib.sha256).hexdigest()
    if not isinstance(attestation["signature"], str) or not hmac.compare_digest(expected, attestation["signature"]):
        return {**result, "reason": "signature_mismatch"}
    return {"verified": True, "actor_kind": config["actor_kind"], "producer": producer,
            "reason": "valid_configured_producer_attestation"}


def _independent_integrity(bundle: dict) -> bool:
    """Recompute exported chain, checkpoint and actual inventory receipt."""
    try:
        previous = "0" * 64
        for expected_seq, event in enumerate(bundle["events"], 1):
            if event["_seq"] != expected_seq or event["_chain_version"] != 2 or event["_origin"] not in {"external", "internal_metadata"}:
                return False
            content = {key: value for key, value in event.items() if key not in STORAGE_FIELDS}
            payload = {"version": 2, "store_id": bundle["store_id"], "seq": expected_seq,
                       "previous_hash": previous, "event_hash": _digest(content),
                       "received_at": event["_received_at"], "origin": event["_origin"]}
            expected_hash = hmac.new(CHAIN_KEY, b"aioc.evidence-chain.v1\x00" + canonical_bytes(payload), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected_hash, event["_chain_hash"]):
                return False
            previous = expected_hash
        checkpoint = bundle["checkpoint"]
        payload = {key: value for key, value in checkpoint.items() if key != "mac"}
        expected_mac = hmac.new(CHAIN_KEY, b"aioc.evidence-checkpoint.v1\x00" + canonical_bytes(payload), hashlib.sha256).hexdigest()
        if (not hmac.compare_digest(expected_mac, checkpoint["mac"]) or checkpoint["store_id"] != bundle["store_id"]
                or checkpoint["last_seq"] != len(bundle["events"]) or checkpoint["chain_hash"] != previous):
            return False
        inventory = bundle["inventory"]
        binding = inventory["chain_receipt"]
        actual = _digest({key: value for key, value in inventory.items() if key != "chain_receipt"})
        receipt = next(event for event in bundle["events"] if event["event_id"] == binding["event_id"])
        return (receipt["_origin"] == "internal_metadata" and receipt["event_type"] == "aioc.meta.sbom_import"
                and receipt["attributes"]["artifact_sha256"] == actual == binding["artifact_sha256"]
                and receipt["attributes"]["artifact_id"] == inventory["import_id"]
                and receipt["_seq"] == binding["seq"] and receipt["_chain_hash"] == binding["chain_hash"])
    except (ValueError, KeyError, TypeError, StopIteration):
        return False


def ordinary_projection(bundle: dict) -> bytes:
    """O0: explicitly restricted ordinary access-log channel."""
    return canonical_bytes(bundle["ordinary"])


def authenticated_projection(bundle: dict) -> dict:
    """O1 uses observations and configured keys only; truth is not an input."""
    if not _independent_integrity(bundle):
        return {"available": False, "reason": "integrity_unestablished", "ordinary": bundle["ordinary"]}
    routes = {event["attributes"].get("request_id"): event for event in bundle["events"] if event["event_type"] == "http.route"}
    work = {event["attributes"].get("request_id"): event for event in bundle["events"] if event["event_type"] == "work.step"}
    request_ids = [record["request_id"] for record in bundle["ordinary"]]
    if len(set(request_ids)) != len(request_ids) or set(routes) != set(request_ids) or set(work) != set(request_ids):
        return {"available": False, "reason": "coverage_unestablished", "ordinary": bundle["ordinary"]}
    recovered = {"route_backends": [], "parent_links": [], "declared_component_versions": [], "producer_verification": []}
    for request_id in request_ids:
        route, item = routes[request_id], work[request_id]
        status = _independent_producer(route)
        marker = route["attributes"].get("marker", {})
        if not status["verified"] or status["actor_kind"] != "observer" or marker.get("verified") is not True:
            return {"available": False, "reason": "observer_authentication_unestablished", "ordinary": bundle["ordinary"]}
        backend = route["attributes"]["backend_id"]
        if (marker.get("backend_id") != backend or item["component_id"] != backend
                or marker.get("trace_id") != route["trace_id"] or route["trace_id"] != item["trace_id"]
                or marker.get("actor_id") != route["actor_id"]):
            return {"available": False, "reason": "marker_trace_inconsistent", "ordinary": bundle["ordinary"]}
        captured = datetime.fromisoformat(route["occurred_at"].replace("Z", "+00:00")).timestamp()
        if not (type(marker.get("issued_at")) is int and type(marker.get("expires_at")) is int
                and marker["issued_at"] <= captured <= marker["expires_at"]):
            return {"available": False, "reason": "marker_time_inconsistent", "ordinary": bundle["ordinary"]}
        provenance = _independent_producer(item)
        recovered["route_backends"].append([request_id, backend])
        recovered["parent_links"].append([item["event_id"], item["parent_id"]])
        recovered["producer_verification"].append([item["event_id"], provenance["verified"], provenance["actor_kind"], provenance["reason"]])
    recovered["declared_component_versions"] = sorted([[component["component_id"], component["version"]] for component in bundle["inventory"]["components"]])
    return {"available": True, "ordinary": bundle["ordinary"], "queries": recovered}


def conventional_complete_projection(bundle: dict) -> dict:
    """O2: a fair complete authenticated conventional-tracing baseline.

    It is given the same source observations and integrity/trust facilities;
    it recovers queries directly from its full span inventory without motifs.
    """
    if not _independent_integrity(bundle):
        return {"available": False}
    spans = [event for event in bundle["events"] if event["event_type"] == "work.step"]
    conventional = {"route_backends": [[event["attributes"]["request_id"], event["component_id"]] for event in spans],
        "parent_links": [[event["event_id"], event["parent_id"]] for event in spans],
        "declared_component_versions": sorted([[component["component_id"], component["version"]] for component in bundle["inventory"]["components"]]),
        "producer_verification": []}
    for event in spans:
        result = _independent_producer(event)
        conventional["producer_verification"].append([event["event_id"], result["verified"], result["actor_kind"], result["reason"]])
    return {"available": True, "ordinary": bundle["ordinary"], "queries": conventional}


def _prefix(bundle: dict, count: int) -> dict:
    checkpoint = bundle["prefix_checkpoints"][count - 1]
    return {"ordinary": bundle["ordinary"][:count],
            "events": [event for event in bundle["events"] if event["_seq"] <= checkpoint["last_seq"]],
            "inventory": bundle["inventory"], "checkpoint": checkpoint, "store_id": bundle["store_id"]}


def _observation_whitelist(bundle: dict) -> bool:
    ordinary_keys = {"request_id", "occurred_at", "method", "path", "status", "response_bytes"}
    allowed_attrs = {"request_id", "backend_id", "marker", "component_version", "_normalization",
                     "artifact_kind", "artifact_id", "artifact_sha256", "hash_scope"}
    for record in bundle["ordinary"]:
        if set(record) != ordinary_keys:
            return False
    for event in bundle["events"]:
        if set(event) - set(SEMANTIC_FIELDS) - STORAGE_FIELDS - {"attestation"}:
            return False
        if set(event["attributes"]) - allowed_attrs:
            return False
    def forbidden_keys(value: Any) -> bool:
        if isinstance(value, dict):
            return any(any(word in key.lower() for word in ("ground_truth", "expected", "future", "world_id", "scenario_id", "split")) or forbidden_keys(child) for key, child in value.items())
        return isinstance(value, list) and any(forbidden_keys(child) for child in value)
    return not forbidden_keys(bundle)


def _boundary_controls() -> dict:
    bundle, truth = _make_execution(0, BACKENDS, "chain", "configured_ai", "1")
    controls = {}
    tampered = copy.deepcopy(bundle)
    tampered["events"][-1]["action"] = "rewritten"
    controls["semantic_tamper_rejected"] = not authenticated_projection(tampered)["available"]
    missing = copy.deepcopy(bundle)
    missing["events"].pop()
    controls["retained_checkpoint_detects_tail_removal"] = not authenticated_projection(missing)["available"]
    inventory = copy.deepcopy(bundle)
    inventory["inventory"]["components"][0]["version"] = "rewritten"
    controls["inventory_receipt_binds_actual_content"] = not authenticated_projection(inventory)["available"]
    for mode in ("service", "unsigned", "forged_ai"):
        control, _ = _make_execution(0, BACKENDS, "chain", mode, "1")
        projected = authenticated_projection(control)
        controls[mode + "_cannot_verify_ai"] = projected["available"] and all(item[2] != "ai" or not item[1] for item in projected["queries"]["producer_verification"])
    wrong_component = copy.deepcopy(bundle)
    target = next(event for event in wrong_component["events"] if event["event_type"] == "work.step")
    target["component_id"] = "unconfigured-component"
    controls["producer_component_binding_enforced"] = not _independent_producer(target)["verified"]
    unsigned_route = copy.deepcopy(bundle)
    route = next(event for event in unsigned_route["events"] if event["event_type"] == "http.route")
    route.pop("attestation")
    controls["marker_flag_alone_has_no_observer_authority"] = not _independent_producer(route)["verified"]
    rebuilt = _rebuild_observations(unsigned_route)
    controls["valid_chain_does_not_upgrade_unsigned_marker_claim"] = authenticated_projection(rebuilt).get("reason") == "observer_authentication_unestablished"
    incomplete = copy.deepcopy(bundle)
    incomplete["events"] = [event for event in incomplete["events"] if event["event_id"] != "work-0001"]
    controls["valid_partial_chain_does_not_establish_coverage"] = authenticated_projection(_rebuild_observations(incomplete)).get("reason") == "coverage_unestablished"
    expired = copy.deepcopy(bundle)
    for index, event in enumerate(expired["events"]):
        if event["event_type"] == "http.route":
            event["attributes"]["marker"]["expires_at"] = 1
            expired["events"][index] = sign_event(event, OBSERVER_KEY, "proof-observer")
            break
    controls["observer_marker_time_checked_at_capture"] = authenticated_projection(_rebuild_observations(expired)).get("reason") == "marker_time_inconsistent"
    # This is deliberately an assumption-limit witness, not a claimed defense:
    # possession of the trusted AI key lets a signer make a valid attestation.
    unsigned, _ = _make_execution(0, BACKENDS, "chain", "unsigned", "1")
    unsigned_event = next(event for event in unsigned["events"] if event["event_type"] == "work.step")
    forged_with_stolen_key = sign_event(unsigned_event, AI_KEY, "proof-ai-" + unsigned_event["component_id"])
    controls["trusted_key_compromise_is_explicitly_outside_guarantee"] = _independent_producer(forged_with_stolen_key)["verified"]
    outside_truth_a, outside_truth_b = {"unobserved_action": "a"}, {"unobserved_action": "b"}
    controls["events_outside_observed_boundary_are_not_claimed_identifiable"] = outside_truth_a != outside_truth_b and authenticated_projection(bundle) == authenticated_projection(copy.deepcopy(bundle))
    with Store(":memory:", CHAIN_KEY) as store:
        store.import_sbom({"bomFormat": "CycloneDX", "specVersion": "1.6", "components": []})
        lookalike = store.append({"event_id": "lookalike", "event_type": "aioc.meta.sbom_import", "source": "aioc.meta", "_origin": "internal_metadata",
                                 "attributes": {"artifact_kind": "sbom", "artifact_id": "absent", "artifact_sha256": "0" * 64}})
        controls["ingest_cannot_impersonate_internal_metadata_origin"] = lookalike["_origin"] == "external" and store.verify_chain()["verified"]
    return {"status": "PASS" if all(controls.values()) else "FAIL", "checks": controls,
            "limitations": ["A compromised trusted signing key defeats the provenance assumption.",
                            "Actions outside the declared observation boundary may be identical under every implemented channel.",
                            "A retained protected checkpoint and known observation coverage are assumptions, not facts inferred from silence."]}


def _rebuild_observations(bundle: dict) -> dict:
    """Recommit supplied records, without repairing their producer statements."""
    with Store(":memory:", CHAIN_KEY) as store:
        inventory = store.import_sbom({"bomFormat": "CycloneDX", "specVersion": "1.6", "components": [
            {"bom-ref": item["component_id"], "name": item["name"], "version": item["version"]}
            for item in bundle["inventory"]["components"]]})
        for event in bundle["events"]:
            if event.get("_origin", "external") != "internal_metadata":
                store.append(event)
        return {"ordinary": copy.deepcopy(bundle["ordinary"]), "events": store.query(limit=5000),
                "inventory": inventory, "checkpoint": store.checkpoint(), "store_id": store.stats()["store_id"]}


def validate_finite_universe(observations: list[dict], truth_ledger: list[dict], expected_count: int) -> dict:
    """Independent exhaustive fiber and declared-query validator.

    The private truth argument is consumed only AFTER each observation has been
    projected. No projector, signature, request ID or context receives it.
    """
    if len(observations) != expected_count or len(truth_ledger) != expected_count:
        raise ValueError("finite universe is incomplete")
    horizon = len(observations[0]["ordinary"]) if observations else 0
    structural_protocol = _protocol()["structural_protocol"]
    matching_splits = [name for name in ("development", "holdout")
                       if horizon == structural_protocol[name]["horizon"]]
    if len(matching_splits) != 1:
        raise ValueError("unregistered finite horizon")
    spec = structural_protocol[matching_splits[0]]
    # Independently derive each factor tuple from captured ordinary fields and
    # the separate scoring ledger, then compare the COMPLETE Cartesian set.
    # Count alone is insufficient: repeated or omitted states must fail.
    expected_factors = set(itertools.product(range(spec["visible_variants"]),
        itertools.product(BACKENDS, repeat=horizon), spec["parent_modes"],
        spec["producer_modes"], spec["declared_versions"]))
    actual_factors = []
    fixed_statuses = {
        (True, "ai", "valid_configured_producer_attestation"): "configured_ai",
        (True, "service", "valid_configured_producer_attestation"): "service",
        (False, "unknown", "missing_attestation"): "unsigned",
        (False, "unknown", "signature_mismatch"): "forged_ai",
    }
    valid_parents = {}
    for mode in spec["parent_modes"]:
        links = tuple((f"work-{index:04d}", "" if index == 0 or mode == "independent" else f"work-{index-1:04d}" if mode == "chain" else "work-0000") for index in range(horizon))
        valid_parents[links] = mode
    for observed, hidden in zip(observations, truth_ledger):
        rows = observed["ordinary"]
        if len(rows) != horizon or len(hidden["route_backends"]) != horizon or len(hidden["producer_verification"]) != horizon:
            raise ValueError("execution horizon differs from registered factors")
        paths = {row["path"] for row in rows}
        if len(paths) != 1 or any(row["request_id"] != f"request-{index:04d}" or row["occurred_at"] != f"2026-01-01T00:00:{index:02d}.000000Z" for index, row in enumerate(rows)):
            raise ValueError("request identities or clocks contain unregistered information")
        path = next(iter(paths))
        if path not in {f"/owned/operation-{index}" for index in range(spec["visible_variants"])}:
            raise ValueError("unregistered visible factor")
        visible = int(path.rsplit("-", 1)[1])
        parent_mode = valid_parents.get(tuple(tuple(item) for item in hidden["parent_links"]))
        states = {tuple(item[1:]) for item in hidden["producer_verification"]}
        mode = fixed_statuses.get(next(iter(states))) if len(states) == 1 else None
        versions = hidden["declared_component_versions"]
        if len(versions) != 2 or [item[0] for item in versions] != list(BACKENDS) or versions[0][1] != versions[1][1]:
            raise ValueError("unregistered inventory factor")
        actual_factors.append((visible, tuple(item[1] for item in hidden["route_backends"]), parent_mode, mode, versions[0][1]))
    exhaustive = len(actual_factors) == len(set(actual_factors)) and set(actual_factors) == expected_factors and expected_count == spec["expected_states"]
    coarse, fine, conventional = defaultdict(list), defaultdict(list), defaultdict(list)
    query_recovery = True
    conventional_equal = True
    producer_agreement = True
    whitelist = True
    prefix_map: dict[str, set[str]] = defaultdict(set)
    prefix_members = CounterLike()
    witnesses = []
    qdigests = []
    for index, bundle in enumerate(observations):
        plain = ordinary_projection(bundle)
        projected = authenticated_projection(bundle)
        complete = conventional_complete_projection(bundle)
        truth = truth_ledger[index]
        qdigests.append(_digest(truth))
        ckey, fkey, bkey = hashlib.sha256(plain).hexdigest(), _digest(projected), _digest(complete)
        coarse[ckey].append(index)
        fine[fkey].append(index)
        conventional[bkey].append(index)
        query_recovery &= projected.get("available") is True and projected.get("queries") == truth
        conventional_equal &= complete.get("available") is True and complete.get("queries") == truth
        whitelist &= _observation_whitelist(bundle)
        for event in bundle["events"]:
            if event["event_type"] in {"work.step", "http.route"}:
                producer_agreement &= _independent_producer(event) == verify_event(event, TRUST)
        for size in range(1, len(bundle["ordinary"])):
            prefix = _prefix(bundle, size)
            past_semantics = {"ordinary": prefix["ordinary"],
                "events": [{key: value for key, value in event.items() if key not in STORAGE_FIELDS}
                           for event in prefix["events"] if event["_origin"] == "external"],
                "declared_components": [[item["component_id"], item["version"]] for item in prefix["inventory"]["components"]]}
            pkey = _digest(past_semantics)
            prefix_map[pkey].add(_digest(authenticated_projection(prefix)))
            prefix_members.add(pkey)
    fine_refines = all(len({hashlib.sha256(ordinary_projection(observations[index])).hexdigest() for index in members}) == 1 for members in fine.values())
    fine_qconstant = all(len({qdigests[index] for index in members}) == 1 for members in fine.values())
    split_count = 0
    ambiguous_count = 0
    optimal_coarse_correct = 0
    for ckey, members in coarse.items():
        projected_keys = {_digest(authenticated_projection(observations[index])) for index in members}
        counts = defaultdict(int)
        for index in members:
            counts[qdigests[index]] += 1
        optimal_coarse_correct += max(counts.values())
        split_count += len(projected_keys) > 1
        ambiguous_count += len(counts) > 1
        if len(counts) > 1 and not witnesses:
            left = members[0]
            right = next(index for index in members if qdigests[index] != qdigests[left])
            witnesses.append({"ordinary_bytes": ordinary_projection(observations[left]).decode(),
                "ordinary_sha256": ckey, "left_truth": truth_ledger[left], "right_truth": truth_ledger[right],
                "left_o1_sha256": _digest(authenticated_projection(observations[left])),
                "right_o1_sha256": _digest(authenticated_projection(observations[right]))})
    causal = all(len(values) == 1 for values in prefix_map.values()) and prefix_members.repeated_count() > 0
    boundaries = _boundary_controls()
    success = exhaustive and fine_refines and split_count > 0 and ambiguous_count > 0 and fine_qconstant and query_recovery and conventional_equal and whitelist and causal and producer_agreement and boundaries["status"] == "PASS"
    return {"status": "PASS" if success else "FAIL", "finite_universe_count": expected_count,
        "independent_exhaustive_factor_coverage": exhaustive,
        "fiber_refinement": {"o0_fibers": len(coarse), "o1_fibers": len(fine), "o2_fibers": len(conventional),
                             "o1_refines_o0": fine_refines, "properly_split_o0_fibers": split_count,
                             "q_ambiguous_o0_fibers": ambiguous_count, "q_constant_in_every_o1_fiber": fine_qconstant},
        "deterministic_query_recovery": query_recovery, "conventional_baseline_equivalence": conventional_equal,
        "product_provenance_crosscheck": producer_agreement,
        "truth_separation": {"observation_whitelist_pass": whitelist, "truth_passed_to_projectors": False},
        "causal_prefix_check": {"passed": causal, "prefix_groups": len(prefix_map),
                                "shared_past_groups_with_multiple_executions": prefix_members.repeated_count()},
        "finite_uniform_distribution_only": {"best_possible_joint_q_accuracy_from_o0": optimal_coarse_correct / expected_count,
                                              "o1_exact_q_accuracy": 1.0 if query_recovery else None,
                                              "not_a_real_world_accuracy_estimate": True},
        "boundary_controls": boundaries, "witnesses": witnesses,
        "observation_pack_sha256": _pack_digest(observations), "separate_truth_ledger_sha256": _pack_digest(truth_ledger)}


class CounterLike:
    def __init__(self):
        self.values = defaultdict(int)

    def add(self, key: str) -> None:
        self.values[key] += 1

    def repeated_count(self) -> int:
        return sum(count > 1 for count in self.values.values())


def certify(split: str = "development", freeze_manifest: dict | None = None,
            project_root: str | Path | None = None) -> dict:
    root = Path(project_root).resolve() if project_root else ROOT
    protocol = _protocol(root)
    if split not in {"development", "holdout"}:
        raise ValueError("split must be development or holdout")
    freeze = verify_freeze_manifest(freeze_manifest, root) if freeze_manifest is not None else {"verified": False, "problems": ["not_provided"]}
    if split == "holdout" and not freeze["verified"]:
        raise ValueError("holdout certification requires an unchanged pre-run freeze manifest")
    spec = protocol["structural_protocol"][split]
    observations, truth = [], []
    for visible, routes, parents, producer, version in itertools.product(
        range(spec["visible_variants"]), itertools.product(BACKENDS, repeat=spec["horizon"]),
        spec["parent_modes"], spec["producer_modes"], spec["declared_versions"],
    ):
        observed, hidden = _make_execution(visible, routes, parents, producer, version)
        observations.append(observed)
        truth.append(hidden)
    result = validate_finite_universe(observations, truth, spec["expected_states"])
    exit_freeze = verify_freeze_manifest(freeze_manifest, root) if freeze_manifest is not None else freeze
    freeze_result = {"verified": freeze["verified"] and exit_freeze["verified"],
                     "entry": freeze, "exit": exit_freeze,
                     "problems": sorted(set(freeze.get("problems", []) + exit_freeze.get("problems", [])))}
    if freeze_manifest is not None and not freeze_result["verified"]:
        result["status"] = "FAIL"
    result.update({"schema_version": 1, "protocol_id": protocol["protocol_id"], "split": split,
                   "protocol_sha256": hashlib.sha256((root / PROTOCOL_PATH).read_bytes()).hexdigest(),
                   "freeze_verification": freeze_result, "certified_at": utc_now(),
                   "release_authorized": False, "model_advantage_status": "UNTESTED_BY_THIS_CERTIFIER",
                   "claim": "Conditional finite observation-channel distinguishability, not arbitrary AI detection or empirical model superiority."})
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "holdout"), default="development")
    parser.add_argument("--freeze", help="Create a source/protocol freeze manifest at this new path")
    parser.add_argument("--freeze-manifest", help="Existing pre-run freeze manifest required for holdout")
    parser.add_argument("--output", help="Write certificate JSON at this new path")
    args = parser.parse_args()
    if args.freeze:
        target = Path(args.freeze)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8") as handle:
            json.dump(create_freeze_manifest(), handle, sort_keys=True, indent=2)
            handle.write("\n")
        print(json.dumps({"freeze_manifest": str(target), "holdout_executed": False}))
        return 0
    manifest = json.loads(Path(args.freeze_manifest).read_text(encoding="utf-8")) if args.freeze_manifest else None
    result = certify(args.split, manifest)
    if args.output:
        target = Path(args.output)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, sort_keys=True, indent=2)
            handle.write("\n")
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
