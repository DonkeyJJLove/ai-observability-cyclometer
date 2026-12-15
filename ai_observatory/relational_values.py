"""V2 value-result cache with independently refreshed evidence provenance.

The immutable v1 module remains the policy owner. This implementation changes
neither input projection nor native checks. Both arms share the same source
indices, revision cache and global-result reuse. The incremental arm also
reuses per-part results whose complete policy dependencies remain unchanged.
Full measurement records are still ingested; no source acquisition is skipped.
"""
from __future__ import annotations

from . import relational_stream as native

SCHEMA = "aioc-document-value-cache-v2"
POLICY_SCHEMA = native.SCHEMA
ObservationRejected = native.ObservationRejected
expand_context = native.expand_context


def _row_key(value):
    """Native dependency equality preserves scalar types relevant to policy.

The row itself preserves absent/null and all field values. Python equates True
with 1, but native _version/_amount reject booleans. Explicit version/total
types prevent that invalid reuse. Other row scalars are compared against stable
candidate/contract values by the unmodified native checks.
Projected internal dictionaries are immutable by convention: ingestion replaces
them; no public API returns these objects without a defensive copy.
"""
    if value is None:
        return None
    return value, type(value.get("version")), type(value.get("total"))


def _facts(state, index=None):
    facts = {"contract": state.contract, "candidate": state.candidate,
             "measurement": state.measurement, "authority": state.authority}
    if index is not None and state.candidate is not None:
        part = state.candidate.data["candidate"]["parts"][index]
        rid, oid = part.get("receipt_id"), part.get("output_id")
        facts["read_header"] = state.reads.get(rid) if native._identity(rid) else None
        facts["output_header"] = state.outputs.get(oid) if native._identity(oid) else None
    return facts


def _template(result, facts):
    roles = {fact.event["id"]: role for role, fact in facts.items() if fact is not None}
    return tuple(tuple((row["code"], tuple(roles[ident] for ident in row["source_ids"])) for row in group)
                 for group in result)


def _render(template, facts):
    # No cached source ID survives a refreshed measurement. Empty results share
    # immutable tuples only; the native reviewer constructs its own lists.
    return tuple([{"code": code, "source_ids": [facts[role].event["id"] for role in roles]}
                  for code, roles in group] for group in template)


class RelationalValues(native.RelationalStream):
    """Same public ingest/review/context/release API; no actions or I/O."""
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._part_value_cache = {}
        self._global_value_cache = {}

    @staticmethod
    def _identity_of(fact):
        return None if fact is None else fact.event["id"]

    def _global_key(self, state):
        bound = self._measurement_bound(state)
        m, a = state.measurement, state.authority
        authority_used = a is not None and (not bound or a.position > m.position)
        measured = tuple((type(m.data.get(k)), m.data.get(k)) for k in
                         ("complete", "authorized", "current_epoch")) if bound else ()
        return (self._identity_of(state.contract), self._identity_of(state.candidate),
                bound, m is not None, measured,
                self._identity_of(a) if authority_used else None,
                bool(bound and authority_used),
                # Two unbound measurements can have different missing-evidence
                # reasons. Preserve this dependency even when neither snapshot
                # can authorize a complete review.
                self._authority_outside_measurement_cutoff(state))

    def _global_checks(self, state):
        """Both candidate and indexed baseline get this exact same cache."""
        key = self._global_key(state)
        cached = self._global_value_cache.get(id(state))
        facts = _facts(state)
        if cached is not None and cached[0] == key:
            self._counters["global_value_cache_hits"] += 1
            return _render(cached[1], facts)
        result = super()._global_checks(state)
        self._global_value_cache[id(state)] = (key, _template(result, facts))
        return result

    def _part_key(self, state, index, facts):
        part = state.candidate.data["candidate"]["parts"][index]
        rid, oid = part.get("receipt_id"), part.get("output_id")
        bound = self._measurement_bound(state)
        read = state.measured_reads.get(rid) if bound and native._identity(rid) else None
        output = state.measured_outputs.get(oid) if bound and native._identity(oid) else None
        return (self._identity_of(state.contract), self._identity_of(state.candidate), index, bound,
                _row_key(facts["read_header"].data if facts["read_header"] else None),
                _row_key(facts["output_header"].data if facts["output_header"] else None),
                _row_key(read), _row_key(output))

    def _part_checks(self, state, index):
        if not self.incremental:
            return super()._part_checks(state, index)
        facts = _facts(state, index)
        key = self._part_key(state, index, facts)
        cache = self._part_value_cache.setdefault(id(state), {})
        cached = cache.get(index)
        if cached is not None and cached[0] == key:
            self._counters["part_value_cache_hits"] += 1
            return _render(cached[1], facts)
        result = super()._part_checks(state, index)
        cache[index] = (key, _template(result, facts))
        self._counters["part_value_cache_misses"] += 1
        return result

    def release(self, task_id):
        state = self._tasks.get(task_id)
        if state is not None:
            self._part_value_cache.pop(id(state), None)
            self._global_value_cache.pop(id(state), None)
        return super().release(task_id)

    def stats(self):
        result = super().stats()
        result.update(implementation_schema=SCHEMA, native_policy_schema=POLICY_SCHEMA,
                      retained_part_value_results=sum(len(c) for c in self._part_value_cache.values()),
                      retained_global_value_results=len(self._global_value_cache),
                      complete_source_ingestion=True,
                      provenance="cached logical roles are rebound to current native source facts")
        return result


class IndexedBatch(RelationalValues):
    """Strong indexed batch baseline with identical global/revision caches."""
    def __init__(self, **kwargs):
        super().__init__(**kwargs, incremental=False)


# Explicit module selection selects v2. Existing imports keep the frozen v1.
RelationalStream = RelationalValues


def replay(events, task_id, **kwargs):
    observer = RelationalValues(**kwargs)
    for event in events:
        observer.ingest(event)
    indexed, context = observer.indexed_context(task_id), observer.context(task_id)
    if expand_context(context) != indexed:
        raise RuntimeError("same-source context reconstruction differs")
    return {"review": observer.review(task_id), "indexed_context": indexed, "context": context,
            "stats": observer.stats(), "publication_decision": "NO_PUBLISH"}
