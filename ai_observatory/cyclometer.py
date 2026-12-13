"""Deterministic, evidence-limited relational analysis of a bounded snapshot.

This module describes log relationships and repeated motifs. It is not a
universal AI detector. A valid configured AI-producer attestation is the only
path to the verified_ai_activity attribution.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from .events import canonical_bytes, normalize_event
from .provenance import verify_event

MAX_ANALYSIS_EVENTS = 10_000
MAX_FINDINGS = 128
MAX_FINDING_EVIDENCE = 40
_AI_EVENTS = {
    "llm.generate", "llm.request", "llm.response", "model.inference",
    "ai.inference", "ai.generate", "assistant.response", "agent.tool_call",
    "model.completion", "llm.completion",
}
_LIMITATIONS = [
    "The analysis covers only the supplied snapshot; absent, late or filtered events can change relationships.",
    "Parent IDs, trace IDs, component versions and timestamps are logged claims, not independently measured causal proof.",
    "Repeated motifs and AI-related labels are behavioral indications and cannot establish AI authorship.",
    "Only a valid attestation from a configured actor_kind=ai producer, bound to its configured component, verifies AI provenance under the shared-key trust model.",
    "Routing markers establish bounded routing context when authenticated; they do not prove AI authorship or authorize an actor.",
    "Imported SBOM inventory describes declarations, not the software currently running; missing edges can reflect incomplete inventory.",
]


def _unique(values: list[str], maximum: int | None = None) -> list[str]:
    result = list(dict.fromkeys(values))
    return result if maximum is None else result[:maximum]


def _seconds(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def analyze_relations(
    events: list[dict], components: dict | None = None,
    trusted_producers: dict | None = None,
) -> dict:
    if not isinstance(events, (list, tuple)) or len(events) > MAX_ANALYSIS_EVENTS:
        raise ValueError(f"analysis requires at most {MAX_ANALYSIS_EVENTS} event records")
    normalized: list[dict] = []
    by_id: dict[str, dict] = {}
    duplicate_ids: list[str] = []
    for original in events:
        event = normalize_event(original)
        if isinstance(original, dict) and type(original.get("_seq")) is int:
            event["_seq"] = original["_seq"]
        existing = by_id.get(event["event_id"])
        if existing is not None:
            if canonical_bytes({k: v for k, v in existing.items() if k != "_seq"}) != canonical_bytes({k: v for k, v in event.items() if k != "_seq"}):
                duplicate_ids.append(event["event_id"])
            continue
        by_id[event["event_id"]] = event
        normalized.append(event)
    if normalized and all("_seq" in event for event in normalized):
        normalized.sort(key=lambda event: event["_seq"])
    else:
        # Stable input order breaks timestamp ties; no artificial lexical order
        # is imposed on IDs. Timestamp order itself does not prove causation.
        normalized.sort(key=lambda event: event["occurred_at"])
    evidence_ids = [event["event_id"] for event in normalized]
    evidence_set = set(evidence_ids)
    findings: list[dict] = []
    omitted_findings = 0
    protected_evidence: set[str] = set()
    routine_codes = {"verified_ai_provenance", "recurring_relational_motif", "component_return_cycle", "missing_component_inventory"}

    def finding(code: str, severity: str, explanation: str, ids: list[str], **extra: Any) -> None:
        nonlocal omitted_findings
        actual = _unique([item for item in ids if item in evidence_set])
        if code not in routine_codes:
            protected_evidence.update(actual)
        if len(findings) >= MAX_FINDINGS:
            omitted_findings += 1
            return
        item = {"code": code, "severity": severity, "explanation": explanation,
                "evidence_ids": actual[:MAX_FINDING_EVIDENCE], **extra}
        if len(actual) > MAX_FINDING_EVIDENCE:
            item["evidence_count"] = len(actual)
            item["evidence_truncated"] = True
        findings.append(item)

    if duplicate_ids:
        finding("conflicting_duplicate_in_snapshot", "high", "The supplied snapshot repeats an event ID with different content. Only the first occurrence was analyzed; resolve the conflict before relying on its conclusions.", duplicate_ids)
    verification = {event["event_id"]: verify_event(event, trusted_producers) for event in normalized}
    verified_ai = [event["event_id"] for event in normalized if verification[event["event_id"]]["verified"] and verification[event["event_id"]]["actor_kind"] == "ai"]
    verified_services = [event["event_id"] for event in normalized if verification[event["event_id"]]["verified"] and verification[event["event_id"]]["actor_kind"] in {"automation", "service"}]
    invalid_attestations = [event["event_id"] for event in normalized if "attestation" in event and not verification[event["event_id"]]["verified"]]
    declared_ai = []
    for event in normalized:
        attributes = event["attributes"]
        if (event["event_type"].lower() in _AI_EVENTS or event["action"].lower() in _AI_EVENTS
                or attributes.get("actor_kind") == "ai" or attributes.get("producer_kind") == "ai"
                or isinstance(attributes.get("model"), str) and bool(attributes["model"])):
            declared_ai.append(event["event_id"])
    if verified_ai:
        finding("verified_ai_provenance", "info", "These events carry valid component-bound attestations from configured AI producers. Verification depends on key custody and the producer configuration; it does not independently measure the model or validate every logged claim.", verified_ai)
    verified_ai_set = set(verified_ai)
    unverified_ai = [item for item in declared_ai if item not in verified_ai_set]
    if unverified_ai:
        finding("unverified_ai_indication", "info", "These events declare AI-related workflow fields. Labels, model names and actions provide context, but AI authorship remains unverified without a valid configured AI-producer attestation.", unverified_ai)
    if invalid_attestations:
        reasons = Counter(verification[item]["reason"] for item in invalid_attestations)
        finding("invalid_or_untrusted_attestation", "medium", "Some producer attestations could not establish configured provenance. The records remain available as untrusted observations.", invalid_attestations, reasons=dict(reasons))

    missing = {field: [event["event_id"] for event in normalized if not event[field]] for field in ("actor_id", "session_id", "trace_id", "component_id")}
    ingestion_time_ids = [event["event_id"] for event in normalized if event["attributes"].get("_normalization", {}).get("time_source") == "ingestion"]
    if any(missing.values()):
        finding("missing_correlation_context", "info", "Some records lack actor, session, trace or component identifiers. Missing identities are not synthesized into shared actors or traces.", [item for values in missing.values() for item in values], missing_counts={key: len(value) for key, value in missing.items()})
    if ingestion_time_ids:
        finding("missing_observed_timestamp", "info", "These records lacked an observed timestamp and retain their first ingestion time. Their timestamps cannot establish the time of the underlying activity.", ingestion_time_ids)

    missing_parents, trace_conflicts, earlier_children = [], [], []
    edges: dict[tuple[str, str], dict] = {}

    def add_edge(origin: str, target: str, ids: list[str], basis: str) -> None:
        if not origin or not target or origin == target:
            return
        edge = edges.setdefault((origin, target), {"source": origin, "target": target, "count": 0, "evidence_ids": [], "bases": set()})
        edge["count"] += 1
        # Retain every contributor internally so display limits cannot hide
        # anomaly evidence from a downstream perception guard.
        edge["evidence_ids"] = _unique(edge["evidence_ids"] + ids)
        edge["bases"].add(basis)

    for event in normalized:
        parent_id = event["parent_id"]
        if parent_id:
            parent = by_id.get(parent_id)
            if parent is None:
                missing_parents.append(event["event_id"])
            else:
                if event["trace_id"] and parent["trace_id"] and event["trace_id"] != parent["trace_id"]:
                    trace_conflicts.extend([parent_id, event["event_id"]])
                if event["occurred_at"] < parent["occurred_at"]:
                    earlier_children.extend([parent_id, event["event_id"]])
                add_edge(parent["component_id"], event["component_id"], [parent_id, event["event_id"]], "declared_parent")
        for field in ("target_component_id", "to_component_id", "peer_component_id"):
            target = event["attributes"].get(field)
            if isinstance(target, str) and 0 < len(target) <= 256:
                add_edge(event["component_id"], target, [event["event_id"]], "declared_target")
    if missing_parents:
        finding("missing_parent_evidence", "info", "Some parent IDs are absent from this snapshot. This may result from filtering, late ingestion or missing telemetry; no absent parent was invented.", missing_parents)
    if trace_conflicts:
        finding("parent_trace_mismatch", "medium", "A child and its declared parent have different nonempty trace IDs. This is inconsistent correlation metadata unless the instrumentation intentionally crosses trace boundaries.", trace_conflicts)
    if earlier_children:
        finding("clock_or_order_ambiguity", "info", "A declared child has a timestamp earlier than its parent. Clock skew, ingestion timestamps or instrumentation errors can explain this; timestamp order alone cannot settle causality.", earlier_children)

    # Each event has at most one declared parent. Iterative path walking detects
    # cycles in O(n) space/time without recursion or enumerating arbitrary walks.
    completed: set[str] = set()
    parent_cycles = []
    for first in evidence_ids:
        if first in completed:
            continue
        path: list[str] = []
        positions: dict[str, int] = {}
        current = first
        while current in by_id and current not in completed and current not in positions:
            positions[current] = len(path)
            path.append(current)
            current = by_id[current]["parent_id"]
        if current in positions:
            cycle = path[positions[current]:]
            parent_cycles.append(cycle)
            finding("parent_reference_cycle", "medium", "Declared event parent references form a cycle, so they cannot represent an acyclic event ancestry. This can indicate a correlation error; it does not identify an AI actor.", cycle)
        completed.update(path)

    groups: dict[str, list[dict]] = defaultdict(list)
    for event in normalized:
        group = "trace:" + event["trace_id"] if event["trace_id"] else ("session:" + event["session_id"] if event["session_id"] else None)
        if group is not None:
            groups[group].append(event)
    motifs: dict[tuple, dict] = {}
    component_cycles: dict[tuple, dict] = {}
    late_ids = []
    for grouped in groups.values():
        for previous, current in zip(grouped, grouped[1:]):
            if "_seq" in previous and "_seq" in current and current["occurred_at"] < previous["occurred_at"]:
                late_ids.append(current["event_id"])
        for length in (2, 3, 4):
            for start in range(max(0, len(grouped) - length + 1)):
                window = grouped[start:start + length]
                roles: dict[str, str] = {}
                role_pattern = []
                for event in window:
                    component = event["component_id"]
                    role_pattern.append(roles.setdefault(component, "c" + str(len(roles))) if component else "unknown")
                # Identity-independent role labels retain relational shape.
                pattern = tuple((role_pattern[index], event["event_type"], event["action"]) for index, event in enumerate(window))
                motif = motifs.setdefault(pattern, {"pattern": [{"component_role": item[0], "event_type": item[1], "action": item[2]} for item in pattern], "length": length, "occurrences": 0, "evidence_ids": []})
                motif["occurrences"] += 1
                if len(motif["evidence_ids"]) < MAX_FINDING_EVIDENCE:
                    motif["evidence_ids"] = _unique(motif["evidence_ids"] + [event["event_id"] for event in window], MAX_FINDING_EVIDENCE)
                first_component, last_component = window[0]["component_id"], window[-1]["component_id"]
                if length >= 3 and first_component and first_component == last_component and len({event["component_id"] for event in window if event["component_id"]}) >= 2:
                    cycle = component_cycles.setdefault(pattern, {"component_roles": role_pattern, "event_types": [event["event_type"] for event in window], "occurrences": 0, "evidence_ids": []})
                    cycle["occurrences"] += 1
                    cycle["evidence_ids"] = _unique(cycle["evidence_ids"] + [event["event_id"] for event in window], MAX_FINDING_EVIDENCE)
    recurring_motifs = sorted((value for value in motifs.values() if value["occurrences"] >= 2), key=lambda item: (-item["occurrences"], -item["length"], canonical_bytes(item["pattern"])))
    cycle_list = sorted(component_cycles.values(), key=lambda item: -item["occurrences"])
    if recurring_motifs:
        finding("recurring_relational_motif", "info", "The same short ordered pattern of component roles, event types and actions recurs within trace/session groups. This is compatible with repeated workflows or automation; human activity can produce the same pattern.", [item for motif in recurring_motifs[:10] for item in motif["evidence_ids"]], motif_count=len(recurring_motifs))
    if cycle_list:
        finding("component_return_cycle", "info", "Within a trace/session, the recorded sequence returns to a component after visiting another component. This is a bounded sequence motif, not proof of a feedback controller, causal cycle or AI authorship.", [item for cycle in cycle_list[:10] for item in cycle["evidence_ids"]], motif_count=len(cycle_list))
    if late_ids:
        finding("out_of_order_observation", "info", "Some events arrived later in sequence while carrying earlier timestamps than preceding events in their trace/session. Motifs retain ingestion order where sequence numbers exist; timing conclusions remain ambiguous.", late_ids)

    inventory = components if isinstance(components, dict) else {}
    inventory_rows = inventory.get("components", [])
    if not isinstance(inventory_rows, list) or len(inventory_rows) > 10_000:
        raise ValueError("component inventory must be a bounded list")
    declared_components = {item.get("component_id", item.get("id")): item for item in inventory_rows if isinstance(item, dict) and isinstance(item.get("component_id", item.get("id")), str)}
    declared_dependencies = {}
    dependency_rows = inventory.get("dependencies", [])
    if not isinstance(dependency_rows, list) or len(dependency_rows) > 50_000:
        raise ValueError("dependency inventory must be a bounded list")
    total_declared_edges = 0
    for item in dependency_rows:
        if isinstance(item, dict) and isinstance(item.get("ref"), str) and isinstance(item.get("depends_on"), list):
            total_declared_edges += len(item["depends_on"])
            if total_declared_edges > 50_000:
                raise ValueError("dependency inventory edge budget exceeded")
            declared_dependencies[item["ref"]] = {target for target in item["depends_on"] if isinstance(target, str)}
    unlisted, version_mismatches = [], []
    if declared_components:
        for event in normalized:
            component = event["component_id"]
            if component and component not in declared_components:
                unlisted.append(event["event_id"])
            elif component:
                observed_version = event["attributes"].get("component_version")
                expected_version = declared_components[component].get("version")
                if isinstance(observed_version, str) and expected_version is not None and observed_version != expected_version:
                    version_mismatches.append(event["event_id"])
        if unlisted:
            finding("component_not_in_declared_inventory", "low", "Some logged component IDs are absent from the imported component subset. The SBOM may be incomplete or refer to different component names; actual installed software has not been measured.", unlisted)
        if version_mismatches:
            finding("component_version_mismatch", "medium", "A logged component_version differs from the imported version declaration. Both are claims; verify the deployed artifact before treating this as established runtime drift.", version_mismatches)
    elif normalized:
        finding("missing_component_inventory", "info", "No component inventory is available, so component/dependency consistency cannot be evaluated.", [])
    drift_edges = []
    uncovered_edges = []
    for edge in edges.values():
        source, target = edge["source"], edge["target"]
        if source in declared_dependencies:
            if target not in declared_dependencies[source]:
                drift_edges.append(edge)
        elif declared_components:
            uncovered_edges.append(edge)
    if drift_edges:
        finding("dependency_drift", "medium", "Logged parent/target relationships include a component edge absent from that source's imported dependency declaration. This is a declaration mismatch requiring review, not proof of an unauthorized runtime dependency or compromise.", [item for edge in drift_edges for item in edge["evidence_ids"]], edges=[{"source": edge["source"], "target": edge["target"]} for edge in drift_edges[:40]])
    if uncovered_edges:
        finding("dependency_coverage_missing", "info", "Observed component edges originate from components with no imported dependency declaration. Their dependency coverage is unknown; absence is not interpreted as an empty dependency list.", [item for edge in uncovered_edges for item in edge["evidence_ids"]])

    marker_counts = Counter()
    marker_mismatches: dict[str, list[str]] = defaultdict(list)
    untrusted_markers, missing_markers = [], []
    trace_backends: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for event in normalized:
        attributes = event["attributes"]
        marker = attributes.get("marker", attributes.get("marker_verification"))
        if not isinstance(marker, dict):
            if event["event_type"] == "http.route":
                missing_markers.append(event["event_id"])
            if attributes.get("marker_verified") is True:
                untrusted_markers.append(event["event_id"])
                marker_counts["untrusted_claims"] += 1
            continue
        marker_counts["claims"] += 1
        status = verification[event["event_id"]]
        authenticated = status["verified"] and status["actor_kind"] == "observer" and marker.get("verified") is True
        if authenticated:
            marker_counts["authenticated_observer_claims"] += 1
        else:
            marker_counts["untrusted_claims"] += 1
            untrusted_markers.append(event["event_id"])
        for field in ("trace_id", "actor_id"):
            claimed = marker.get(field)
            if isinstance(claimed, str) and claimed and event[field] and claimed != event[field]:
                marker_mismatches[("marker_" if authenticated else "untrusted_marker_") + field + "_mismatch"].append(event["event_id"])
        marker_backend = marker.get("backend_id")
        event_backend = attributes.get("backend_id")
        if isinstance(marker_backend, str) and isinstance(event_backend, str) and marker_backend != event_backend:
            marker_mismatches["marker_backend_mismatch" if authenticated else "untrusted_marker_backend_mismatch"].append(event["event_id"])
        if authenticated and event["trace_id"] and isinstance(marker_backend, str):
            trace_backends[event["trace_id"]][marker_backend].append(event["event_id"])
    for code, ids in marker_mismatches.items():
        finding(code, "medium", "A logged routing-marker claim conflicts with the surrounding event identity or selected backend. Only claims in valid configured observer attestations are authenticated here; the marker token itself is checked at the proxy boundary.", ids)
    if untrusted_markers:
        finding("unauthenticated_marker_claim", "info", "A marker verification flag appears without a valid configured observer attestation, or does not assert successful verification. It remains an untrusted log claim and provides no AI provenance.", untrusted_markers)
    if missing_markers:
        finding("missing_route_marker_evidence", "info", "Some route events have no structured marker evidence. Their trace context can still be inspected, but marker consistency is unavailable.", missing_markers)
    divergent = [item for backend_map in trace_backends.values() if len(backend_map) > 1 for values in backend_map.values() for item in values]
    if divergent:
        finding("trace_backend_divergence", "info", "Authenticated observer records associate one trace with several backends. This can be legitimate multi-service routing; inspect the route/parent records before interpreting it as an anomaly.", divergent)

    if verified_ai:
        attribution = "verified_ai_activity"
        basis = "At least one event has a valid attestation from a configured AI producer for its configured component. This conclusion applies only to the cited verified events."
    elif declared_ai:
        attribution = "ai_like_activity"
        basis = "AI-related workflow fields are present, but none establish authenticated AI authorship."
    elif verified_services or recurring_motifs:
        attribution = "automation"
        basis = "Configured service provenance or repeated workflow motifs support an automation indication; they do not establish AI authorship."
    else:
        attribution = "insufficient_evidence"
        basis = "The available evidence does not establish AI provenance or a sufficiently repeated workflow pattern."
    if duplicate_ids:
        # Conflicting inputs are not a sound basis for a positive attribution.
        attribution = "insufficient_evidence"
        basis = "Conflicting event content makes this supplied snapshot ambiguous; resolve the event ID conflict before relying on attribution."
    observed_times = [_seconds(event["occurred_at"]) for event in normalized if event["attributes"].get("_normalization", {}).get("time_source") == "observed"]
    serialized_edges = [{**{key: value for key, value in edge.items() if key not in {"bases", "evidence_ids"}},
                         "bases": sorted(edge["bases"]), "evidence_ids": edge["evidence_ids"][:MAX_FINDING_EVIDENCE],
                         "evidence_count": len(edge["evidence_ids"]),
                         "evidence_truncated": len(edge["evidence_ids"]) > MAX_FINDING_EVIDENCE}
                        for edge in edges.values()]
    summary = {
        "event_count": len(normalized), "trace_count": len({event["trace_id"] for event in normalized if event["trace_id"]}),
        "component_count": len({event["component_id"] for event in normalized if event["component_id"]}),
        "verified_ai_event_count": len(verified_ai), "unverified_ai_indication_count": len(unverified_ai),
        "observed_span_seconds": round(max(observed_times) - min(observed_times), 6) if observed_times else None,
        "attribution_basis": basis, "finding_count": len(findings), "omitted_findings": omitted_findings,
        "limitations": list(_LIMITATIONS),
    }
    features = {
        "verified_ai_evidence_ids": verified_ai,
        "provenance_counts": dict(Counter(status["actor_kind"] if status["verified"] else "unverified" for status in verification.values())),
        "missing_context_counts": {key: len(value) for key, value in missing.items()},
        "ingestion_timestamp_count": len(ingestion_time_ids),
        "normalized_motifs": recurring_motifs[:64], "normalized_motif_count": len(recurring_motifs),
        "component_cycles": cycle_list[:64], "component_cycle_count": len(cycle_list),
        "parent_reference_cycles": [cycle[:MAX_FINDING_EVIDENCE] for cycle in parent_cycles[:64]],
        "component_edges": serialized_edges[:256], "component_edge_count": len(serialized_edges),
        "marker_counts": dict(marker_counts), "dependency_drift_edge_count": len(drift_edges),
        "feature_output_truncated": len(recurring_motifs) > 64 or len(cycle_list) > 64 or len(parent_cycles) > 64 or len(serialized_edges) > 256 or any(len(cycle) > MAX_FINDING_EVIDENCE for cycle in parent_cycles),
    }
    return {"findings": findings, "summary": summary, "features": features,
            "attribution": attribution, "evidence_ids": evidence_ids,
            "protected_evidence_ids": [item for item in evidence_ids if item in protected_evidence],
            "verified_ai_evidence_ids": verified_ai}
