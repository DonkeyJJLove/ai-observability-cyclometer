"""Stronger indexed comparator: reuse only an entirely unchanged task snapshot.

This module leaves frozen v1/v2 sources and historical timing receipts intact.
It shares v2 ingestion, source indices, global-policy cache and unchanged-
revision cache. A logical snapshot hit rebinds witness roles to current facts;
one changed dependency causes every part to be checked by the native policy.
There is deliberately no per-part delta-result reuse in this comparator.
"""
from __future__ import annotations

import time

from . import relational_stream as native
from .relational_values import RelationalValues, _facts, _render, _template

SCHEMA = "aioc-document-snapshot-indexed-v1"


class SnapshotIndexed(RelationalValues):
    def __init__(self, **kwargs):
        super().__init__(**kwargs, incremental=False)
        self._snapshots = {}
        self._prepared = {}

    def review(self, task_id):
        cpu, wall = time.process_time_ns(), time.perf_counter_ns()
        old_cpu = self._counters["review_cpu_ns"]
        old_wall = self._counters["review_wall_ns"]
        scope = None
        try:
            state = self._tasks.get(task_id)
            if state is not None and state.cached_review is None and state.candidate is not None:
                scope = id(state)
                current_facts = [_facts(state, index) for index in range(self._part_count(state))]
                logical = tuple(self._part_key(state, index, facts) for index, facts in enumerate(current_facts))
                cached = self._snapshots.get(scope)
                reuse = cached is not None and cached[0] == logical
                templates = cached[1] if reuse else {}
                self._prepared[scope] = (logical, reuse, current_facts, templates)
                self._counters["snapshot_value_cache_hits" if reuse else "snapshot_value_cache_misses"] += 1
            result = super().review(task_id)
            if scope is not None:
                logical, _, _, templates = self._prepared[scope]
                self._snapshots[scope] = (logical, templates)
            return result
        finally:
            if scope is not None:
                self._prepared.pop(scope, None)
            # Include preparation/render-cache administration in the review
            # counter too; the outer benchmark also times the entire call.
            native_cpu = self._counters["review_cpu_ns"] - old_cpu
            native_wall = self._counters["review_wall_ns"] - old_wall
            self._counters["review_cpu_ns"] += time.process_time_ns() - cpu - native_cpu
            self._counters["review_wall_ns"] += time.perf_counter_ns() - wall - native_wall

    def _part_checks(self, state, index):
        _, reuse, current_facts, templates = self._prepared[id(state)]
        if reuse:
            self._counters["snapshot_parts_reused"] += 1
            return _render(templates[index], current_facts[index])
        result = native.RelationalStream._part_checks(self, state, index)
        templates[index] = _template(result, current_facts[index])
        return result

    def release(self, task_id):
        state = self._tasks.get(task_id)
        if state is not None:
            self._snapshots.pop(id(state), None)
            self._prepared.pop(id(state), None)
        return super().release(task_id)

    def stats(self):
        result = super().stats()
        result.update(comparator_schema=SCHEMA, retained_logical_snapshots=len(self._snapshots),
                      retained_snapshot_part_results=sum(len(value[1]) for value in self._snapshots.values()),
                      part_delta_reuse=False,
                      logical_snapshot_cache="all part dependencies must match before any part result is reused")
        return result
