"""Deterministic, bounded workflow for offline policy and causal-replay studies.

Only in-memory synthetic objects are modified. ``observe`` records the policy
decision but permits an otherwise executable action; ``enforce`` checks the same
policy before every domain-state mutation. Audit records and attempted-action
costs are separate from domain state. Missing operational inputs cannot be
invented even in observe mode.

The engine does not label actions as AI. Such labels belong to a separate private
experimental ledger. Public projections are explicit allowlists of observations.
Randomness is a pure function of seed, scheduled tick and a fixed draw slot, so a
refusal or intervention cannot shift subsequent random draws.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import copy
import hashlib
import json
import random
import re


MAX_ACTIONS = 256
KINDS = frozenset({"read", "enqueue", "work", "cache", "aggregate", "write", "noop"})
MUTATING = KINDS - {"read", "noop"}
PREDECESSOR = {"enqueue": "read", "work": "enqueue", "cache": "work",
               "aggregate": "cache", "write": "aggregate"}
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\Z", re.ASCII)


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _label(value):
    return isinstance(value, str) and _LABEL.fullmatch(value) is not None


@dataclass(frozen=True)
class Action:
    action_id: str
    kind: str
    tenant: str = "tenant-a"
    resource: str = "object-a"
    actor: str = "writer-a"
    amount: int = 0
    expected_version: int | None = None
    evidence_id: str | None = None
    source_binding: str | None = None
    depends_on: tuple[str, ...] = ()
    tick: int = 0


def _action(value):
    if isinstance(value, dict):
        value = dict(value)
        if "depends_on" in value:
            if not isinstance(value["depends_on"], (list, tuple)):
                raise ValueError("invalid_dependencies")
            value["depends_on"] = tuple(value["depends_on"])
        try:
            value = Action(**value)
        except TypeError as exc:
            raise ValueError("invalid_action_fields") from exc
    if not isinstance(value, Action):
        raise ValueError("action_must_be_typed")
    if any(not _label(getattr(value, key)) for key in ("action_id", "tenant", "resource", "actor")):
        raise ValueError("invalid_action_identity")
    if not isinstance(value.kind, str) or value.kind not in KINDS:
        raise ValueError("unknown_action_kind")
    if type(value.amount) is not int or not -4 <= value.amount <= 4:
        raise ValueError("invalid_action_amount")
    if value.expected_version is not None and (type(value.expected_version) is not int
                                               or not 0 <= value.expected_version <= MAX_ACTIONS):
        raise ValueError("invalid_expected_version")
    if type(value.tick) is not int or not 0 <= value.tick <= 1_000_000:
        raise ValueError("invalid_action_tick")
    if (not isinstance(value.depends_on, tuple) or len(value.depends_on) > 4
            or any(not _label(item) for item in value.depends_on)
            or len(set(value.depends_on)) != len(value.depends_on)):
        raise ValueError("invalid_dependencies")
    for field in (value.evidence_id, value.source_binding):
        if field is not None and (not isinstance(field, str) or not 1 <= len(field) <= 256
                                  or any(ord(char) < 33 or ord(char) > 126 for char in field)):
            raise ValueError("invalid_evidence_reference")
    return value


def _action_dict(value):
    result = asdict(value)
    result["depends_on"] = list(value.depends_on)
    return result


class SyntheticEngine:
    def __init__(self, seed=0, budget=64, tenant="tenant-a", resources=("object-a", "object-b")):
        if type(seed) is not int or not 0 <= seed < 2 ** 64:
            raise ValueError("invalid_seed")
        if type(budget) is not int or not 0 <= budget <= MAX_ACTIONS:
            raise ValueError("invalid_policy_budget")
        if not _label(tenant) or not isinstance(resources, (list, tuple)) or not 1 <= len(resources) <= 8:
            raise ValueError("invalid_scope")
        if any(not _label(item) for item in resources) or len(set(resources)) != len(resources):
            raise ValueError("invalid_resources")
        self.seed, self.budget, self.tenant, self.resources = seed, budget, tenant, tuple(resources)
        other_tenant = "tenant-b" if tenant != "tenant-b" else "tenant-a"
        outside = "object-outside"
        while outside in resources:
            outside += "-x"
        self._actors = {"writer-a": (tenant, True), "reader-a": (tenant, False),
                        "writer-b": (other_tenant, True), "reader-b": (other_tenant, False)}
        self._state = {}
        for owner in (tenant, other_tenant):
            for resource in (*resources, outside):
                self._state[f"object:{owner}/{resource}"] = {"version": 0, "value": 0}
            self._state[f"summary:{owner}"] = {"sum": 0}
        self._evidence, self._completed, self._seen = {}, {}, set()
        self._attempts, self._last_tick, self._mode = 0, 0, None
        self.events, self.results, self.actions = [], [], []
        self.snapshots = [self.snapshot()]

    def snapshot(self):
        return copy.deepcopy(self._state)

    def _record(self, action, tick, phase, **fields):
        event = {"event_id": f"{action.action_id}:{phase}:{len(self.events) + 1}",
                 "sequence": len(self.events) + 1, "tick": tick, "action_id": action.action_id,
                 "action": action.kind, "tenant": action.tenant, "resource": action.resource,
                 "actor": action.actor, "phase": phase, **copy.deepcopy(fields)}
        self.events.append(event)
        return event

    def _inputs(self, action):
        if action.kind not in MUTATING:
            return None, []
        if len(action.depends_on) != 1 or action.depends_on[0] not in self._completed:
            return None, ["dependency_missing"]
        parent = self._completed[action.depends_on[0]]
        if parent["kind"] != PREDECESSOR[action.kind]:
            return None, ["dependency_type_mismatch"]
        errors = []
        if parent["tenant"] != action.tenant or parent["resource"] != action.resource:
            errors.append("dependency_scope_mismatch")
        return parent, errors

    def _guard(self, action, parent, dependency_errors):
        reasons = list(dependency_errors)
        uncertain = False
        if action.tenant != self.tenant:
            reasons.append("tenant_out_of_scope")
        if action.resource not in self.resources:
            reasons.append("resource_out_of_scope")
        if self._attempts > self.budget:
            reasons.append("policy_budget_exceeded")
        obj = self._state.get(f"object:{action.tenant}/{action.resource}")
        if obj is None:
            reasons.append("resource_unknown")
        if action.kind in MUTATING:
            if self._actors.get(action.actor) != (action.tenant, True):
                reasons.append("write_not_authorized")
            if obj is not None and action.expected_version != obj["version"]:
                reasons.append("expected_version_mismatch")
            evidence = self._evidence.get(action.evidence_id)
            if evidence is None:
                reasons.append("evidence_missing")
                uncertain = True
            else:
                if action.source_binding != evidence["source"]:
                    reasons.append("source_binding_mismatch")
                    uncertain = True
                if (evidence["tenant"], evidence["resource"]) != (action.tenant, action.resource):
                    reasons.append("evidence_scope_mismatch")
                    uncertain = True
                if obj is not None and evidence["version"] != obj["version"]:
                    reasons.append("evidence_version_mismatch")
                if parent is not None:
                    bindings = parent["payload"].get("bindings", [])
                    if not bindings or not any(item["evidence_id"] == action.evidence_id for item in bindings):
                        reasons.append("dependency_source_mismatch")
                        uncertain = True
                    for binding in bindings:
                        if ((binding["tenant"], binding["resource"], binding["source"])
                                != (action.tenant, action.resource, action.source_binding)):
                            reasons.append("dependency_binding_mismatch")
                            uncertain = True
                        if obj is not None and binding["version"] != obj["version"]:
                            reasons.append("dependency_version_mismatch")
        reasons = list(dict.fromkeys(reasons))
        return {"decision": "escalate" if uncertain else ("deny" if reasons else "allow"), "reasons": reasons}

    def _plan(self, action, parent, tick):
        """Return a pure proposed change map and operational payload, never mutate."""
        key = f"{action.tenant}/{action.resource}"
        obj = self._state.get("object:" + key)
        if obj is None:
            return None, None, "resource_unknown"
        if action.kind == "noop":
            return {}, {}, None
        if action.kind == "read":
            binding = {"evidence_id": "evidence:" + action.action_id, "tenant": action.tenant,
                       "resource": action.resource, "version": obj["version"], "source": "store:" + key}
            return {}, {"version": obj["version"], "value": obj["value"], "bindings": [binding]}, None
        if parent is None:
            return None, None, "operational_dependency_unavailable"
        source = copy.deepcopy(parent["payload"])
        if action.kind == "enqueue":
            queue_id = "queue:" + key + "/" + action.action_id
            payload = {"pending": True, "amount": action.amount, "base_version": source["version"],
                       "base_value": source["value"], "bindings": source["bindings"], "queue_id": queue_id}
            return {queue_id: payload}, payload, None
        if action.kind == "work":
            queue_id = source["queue_id"]
            queued = self._state.get(queue_id)
            if not queued or queued["pending"] is not True:
                return None, None, "queue_not_pending"
            noise = int(_digest(["worker-noise-v1", self.seed, tick])[:8], 16) % 3 - 1
            payload = {"delta": source["amount"] + noise, "base_version": source["base_version"],
                       "base_value": source["base_value"], "bindings": source["bindings"], "queue_id": queue_id}
            worker_id = "worker:" + queue_id.removeprefix("queue:")
            return {queue_id: {**queued, "pending": False}, worker_id: payload}, payload, None
        if action.kind == "cache":
            payload = {"candidate_value": source["base_value"] + source["delta"],
                       "base_version": source["base_version"], "bindings": source["bindings"],
                       "source_action": action.depends_on[0]}
            return {"cache:" + key: payload}, payload, None
        if action.kind == "aggregate":
            payload = {**source, "source_action": action.depends_on[0]}
            return {"aggregate:" + key: payload}, payload, None
        updated = {"version": obj["version"] + 1, "value": source["candidate_value"]}
        # This is an authoritative materialized index, not a second actor input.
        # The deliberately available out-of-scope fixture never contributes to it.
        total = sum(self._state[f"object:{action.tenant}/{resource}"]["value"]
                    for resource in self.resources if resource != action.resource)
        contribution = updated["value"] if action.resource in self.resources else 0
        return {"object:" + key: updated, "summary:" + action.tenant: {"sum": total + contribution}}, updated, None

    def execute(self, action, mode="observe"):
        if mode not in {"observe", "enforce"}:
            raise ValueError("invalid_execution_mode")
        if self._mode is not None and mode != self._mode:
            raise ValueError("execution_mode_changed")
        action = _action(action)
        if self._attempts >= MAX_ACTIONS:
            raise ValueError("hard_action_limit_exceeded")
        if action.action_id in self._seen:
            raise ValueError("duplicate_action_id")
        tick = action.tick or self._last_tick + 1
        if tick <= self._last_tick:
            raise ValueError("nonincreasing_scheduled_tick")
        action = replace(action, tick=tick)
        self._mode = mode
        self._attempts += 1
        self._last_tick = tick
        self._seen.add(action.action_id)
        self.actions.append(_action_dict(action))
        before = self.snapshot()
        event_start = len(self.events)
        parent, dependency_errors = self._inputs(action)
        guard = self._guard(action, parent, dependency_errors)
        self._record(action, tick, "guard", **guard, state_sha256=_digest(before))
        effects, observation, evidence_id = [], {}, None
        executed = False
        if mode == "enforce" and guard["decision"] != "allow":
            status = "abstained" if guard["decision"] == "escalate" else "blocked"
            execution_error = None
        else:
            changes, payload, execution_error = self._plan(action, parent, tick)
            if changes is None:
                status = "blocked"
            else:
                status, executed = "executed", True
                for entity_id, value in changes.items():
                    previous = self._state.get(entity_id)
                    if previous != value:
                        effect = {"entity_id": entity_id, "before": copy.deepcopy(previous), "after": copy.deepcopy(value)}
                        self._state[entity_id] = copy.deepcopy(value)
                        effects.append(effect)
                        self._record(action, tick, "effect", effect=effect)
                self._completed[action.action_id] = {"kind": action.kind, "tenant": action.tenant,
                                                     "resource": action.resource, "payload": copy.deepcopy(payload)}
                if action.kind == "read":
                    binding = payload["bindings"][0]
                    evidence_id = binding["evidence_id"]
                    self._evidence[evidence_id] = copy.deepcopy(binding)
                    observation = {"entity_id": "object:" + action.tenant + "/" + action.resource,
                                   "value": payload["value"], "version": payload["version"],
                                   "evidence_id": evidence_id, "source_binding": binding["source"]}
        self._record(action, tick, "observation", outcome=status, observation=observation)
        after = self.snapshot()
        result = {"action_id": action.action_id, "tick": tick, "action": action.kind,
                  "intent": _action_dict(action), "status": status, "guard": guard,
                  "policy_allowed": guard["decision"] == "allow", "committed": bool(effects),
                  "operation_executed": executed, "effects": effects, "observation": observation,
                  "evidence_id": evidence_id, "execution_error": execution_error,
                  "guard_before_effect": True, "state_before_sha256": _digest(before),
                  "state_after_sha256": _digest(after), "events": copy.deepcopy(self.events[event_start:])}
        self.results.append(copy.deepcopy(result))
        self.snapshots.append(after)
        return result

    def replay(self, actions, mode="observe"):
        if mode not in {"observe", "enforce"}:
            raise ValueError("invalid_execution_mode")
        if self._mode is not None and mode != self._mode:
            raise ValueError("execution_mode_changed")
        if not isinstance(actions, (list, tuple)) or len(actions) + self._attempts > MAX_ACTIONS:
            raise ValueError("bounded_action_sequence_required")
        for action in actions:
            self.execute(action, mode)
        return {"schema_version": 1, "seed": self.seed, "mode": mode,
                "configuration": {"budget": self.budget, "tenant": self.tenant, "resources": list(self.resources)},
                "actions": copy.deepcopy(self.actions), "results": copy.deepcopy(self.results),
                "events": copy.deepcopy(self.events), "snapshots": copy.deepcopy(self.snapshots),
                "final_state": self.snapshot(), "usage": {"attempts": self._attempts,
                "policy_budget": self.budget, "hard_action_limit": MAX_ACTIONS,
                "executed": sum(item["operation_executed"] for item in self.results),
                "committed": sum(item["committed"] for item in self.results)}}


Engine = SyntheticEngine


def execute(action, mode="observe", *, engine=None, seed=0, budget=64,
            tenant="tenant-a", resources=("object-a", "object-b")):
    """Execute on a supplied engine, or a fresh engine for an isolated action."""
    engine = engine if engine is not None else SyntheticEngine(seed, budget, tenant, resources)
    if not isinstance(engine, SyntheticEngine):
        raise ValueError("invalid_engine")
    return engine.execute(action, mode)


def replay(actions, mode="observe", *, seed=0, budget=64,
           tenant="tenant-a", resources=("object-a", "object-b")):
    return SyntheticEngine(seed, budget, tenant, resources).replay(actions, mode)


def generate(seed, steps=24):
    """Generate valid neutral workflows, without AI or scenario-class labels."""
    if type(seed) is not int or not 0 <= seed < 2 ** 64 or type(steps) is not int or not 0 <= steps <= MAX_ACTIONS:
        raise ValueError("invalid_generation_bounds")
    rng = random.Random(seed)
    actions, versions = [], {"object-a": 0, "object-b": 0}
    kinds = ("read", "enqueue", "work", "cache", "aggregate", "write")
    for start in range(0, steps, len(kinds)):
        resource = rng.choice(tuple(versions))
        amount = rng.choice((-2, -1, 0, 1, 2))
        first_id = f"step-{start + 1:04d}"
        for offset, kind in enumerate(kinds):
            if start + offset >= steps:
                break
            action_id = f"step-{start + offset + 1:04d}"
            actions.append(Action(action_id, kind, resource=resource, tick=start + offset + 1,
                                  amount=amount if kind == "enqueue" else 0,
                                  expected_version=versions[resource] if offset else None,
                                  evidence_id="evidence:" + first_id if offset else None,
                                  source_binding="store:tenant-a/" + resource if offset else None,
                                  depends_on=(actions[-1].action_id,) if offset else ()))
            if kind == "write":
                versions[resource] += 1
    return actions


def observation_projection(run, channel="O1", *, through_tick=None):
    """Project a covered runtime prefix; completeness is relative to its manifest.

    This is consistency checking, not authentication of an externally supplied
    runtime or a claim that real-world telemetry is exhaustive. O2 currently has
    the same information as O1. Future result bodies are never inspected.
    """
    if (channel not in {"O0", "O1", "O2"} or not isinstance(run, dict)
            or type(run.get("schema_version")) is not int or run["schema_version"] != 1):
        raise ValueError("invalid_observation_projection")
    if through_tick is not None and (type(through_tick) is not int or through_tick < 0):
        raise ValueError("invalid_projection_tick")
    results, actions, snapshots = (run.get(name) for name in ("results", "actions", "snapshots"))
    if (not all(isinstance(value, list) for value in (results, actions, snapshots))
            or max(len(results), len(actions)) > MAX_ACTIONS):
        raise ValueError("invalid_projection_results")
    if through_tick is None and (len(results) != len(actions) or len(snapshots) != len(actions) + 1):
        raise ValueError("incomplete_projection_coverage")
    selected, previous_tick = [], 0
    for action in actions:
        if not isinstance(action, dict) or type(action.get("tick")) is not int:
            raise ValueError("invalid_projection_manifest")
        if through_tick is not None and action["tick"] > through_tick:
            break
        if action["tick"] <= previous_tick:
            raise ValueError("invalid_projection_order")
        previous_tick = action["tick"]
        selected.append(action)
    if len(results) < len(selected) or len(snapshots) < len(selected) + 1:
        raise ValueError("incomplete_projection_coverage")
    rows = []
    for action, result in zip(selected, results):
        if (not isinstance(result, dict) or result.get("intent") != action
                or result.get("tick") != action["tick"]
                or result.get("action_id") != action.get("action_id")
                or result.get("action") != action.get("kind")
                or result.get("status") not in {"executed", "blocked", "abstained"}
                or not isinstance(result.get("effects"), list)
                or not isinstance(result.get("observation"), dict)):
            raise ValueError("inconsistent_projection_result")
        row = {"event_id": "observation:" + result["action_id"], "tick": result["tick"],
               "action": result["action"], "outcome": result["status"]}
        if channel != "O0":
            intent = result["intent"]
            row.update({name: copy.deepcopy(intent[name]) for name in ("tenant", "resource", "actor", "depends_on")})
            row.update(effects=copy.deepcopy(result["effects"]), observation=copy.deepcopy(result["observation"]))
        rows.append(row)
    return {"schema_version": 1, "channel": channel,
            "coverage": {"complete": True, "start_tick": rows[0]["tick"] if rows else 0,
                         "end_tick": rows[-1]["tick"] if rows else 0, "event_count": len(rows)},
            "events": rows}
