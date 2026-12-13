"""Product composition and durable local inference budgets."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import threading
import time

from .analyst import run_analysis
from .config import atomic_json, load_config, public_producers
from .events import normalize_event
from .llm import LocalModelClient
from .locking import StateLock
from .store import Store


class CallBudget:
    def __init__(self, path: Path, maximum: int):
        self.path, self.maximum = path, maximum
        self.lock = threading.Lock()
        self.value = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
            "version": 1, "hour": "", "hour_attempts": 0, "total_attempts": 0,
            "responses_with_known_usage": 0, "responses_without_known_usage": 0,
            "known_total_tokens": 0, "reported_wall_ms": 0.0,
        }

    def reserve(self):
        with self.lock, StateLock(self.path.with_suffix(".lock")):
            if self.path.exists():
                self.value = json.loads(self.path.read_text(encoding="utf-8"))
            hour = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H")
            if self.value["hour"] != hour:
                self.value.update(hour=hour, hour_attempts=0)
            if self.value["hour_attempts"] >= self.maximum:
                raise RuntimeError("local_model_hourly_budget_exhausted")
            self.value["hour_attempts"] += 1
            self.value["total_attempts"] += 1
            atomic_json(self.path, self.value)

    def record(self, receipt):
        with self.lock, StateLock(self.path.with_suffix(".lock")):
            if self.path.exists():
                self.value = json.loads(self.path.read_text(encoding="utf-8"))
            usage = receipt.get("token_usage") or {}
            total = usage.get("total_tokens")
            if isinstance(total, int) and not isinstance(total, bool) and total >= 0:
                self.value["known_total_tokens"] += total
                self.value["responses_with_known_usage"] += 1
            else:
                self.value["responses_without_known_usage"] += 1
            wall = receipt.get("wall_ms")
            if isinstance(wall, (int, float)) and 0 <= wall < 10**9:
                self.value["reported_wall_ms"] += wall
            atomic_json(self.path, self.value)

    def snapshot(self):
        with self.lock:
            if self.path.exists():
                self.value = json.loads(self.path.read_text(encoding="utf-8"))
            return {**self.value, "maximum_calls_per_utc_hour": self.maximum,
                    "cost_scope": "This product's attempted local-model calls; tokens only when reported. Not GPU energy or total model residency cost."}


class BudgetedClient:
    def __init__(self, client, budget):
        self.client, self.budget = client, budget
        self.base_url, self.model = client.base_url, client.model

    def complete(self, messages, *, purpose, temperature=0):
        self.budget.reserve()
        try:
            result = self.client.complete(messages, purpose=purpose, temperature=temperature)
        except Exception:
            self.budget.record({})
            raise
        self.budget.record(result.get("receipt", {}))
        return result


class Runtime:
    def __init__(self, state_dir, *, client=None, model_enabled=True):
        self.root, self.config, self.key, self.trusted_producers = load_config(state_dir)
        self.store = Store(self.root / "events.sqlite3", key=self.key)
        self.budget = CallBudget(self.root / "model-budget.json", int(self.config["calls_per_hour"]))
        if model_enabled:
            model_client = client if client is not None else LocalModelClient(
                self.config["model_url"], model=self.config.get("model"), timeout=30, max_tokens=512)
            self.client = BudgetedClient(model_client, self.budget)
        else:
            self.client = None
        self.analysis_lock = threading.Lock()
        self.health_lock = threading.Lock()
        self.health = {"watchers": {}, "last_analysis": None, "last_background_error": None}
        self.started = time.monotonic()

    def ingest(self, records, *, source="api"):
        if not isinstance(records, list) or not 1 <= len(records) <= 500:
            raise ValueError("An ingestion batch requires 1..500 records")
        accepted, duplicates, rejected = [], [], []
        for index, record in enumerate(records):
            try:
                event = normalize_event(record, source=source)
                result = self.store.append(event)
                row = {"event_id": result["event_id"], "seq": result["_seq"]}
                (duplicates if result.get("duplicate") else accepted).append(row)
            except (ValueError, TypeError, RecursionError) as error:
                rejected.append({"index": index, "reason": type(error).__name__})
        return {"accepted": len(accepted), "duplicates": len(duplicates), "rejected": len(rejected),
                "accepted_events": accepted, "duplicate_events": duplicates, "rejections": rejected}

    def analyze(self, *, filters=None, limit=None, max_rounds=2, observation_budget=None,
                perception_mode="predictive_context", snapshot_last_seq=None, initial_after_seq=0):
        if not self.analysis_lock.acquire(blocking=False):
            raise RuntimeError("analysis_already_running")
        try:
            with StateLock(self.root / "analysis.lock"):
                self.trusted_producers = json.loads((self.root / "producers.json").read_text(encoding="utf-8"))
                case = run_analysis(self.store, self.client, filters=filters,
                                    limit=limit if limit is not None else self.config["max_analysis_rows"],
                                    trusted_producers=self.trusted_producers,
                                    max_rounds=max_rounds,
                                    observation_budget=observation_budget if observation_budget is not None else self.config["max_observation_rows"],
                                    perception_mode=perception_mode, snapshot_last_seq=snapshot_last_seq,
                                    initial_after_seq=initial_after_seq)
            with self.health_lock:
                self.health["last_analysis"] = {"case_id": case["case_id"],
                    "attribution": case.get("attribution"), "model_used": case.get("model_used"),
                    "degraded": case.get("degraded")}
            return case
        finally:
            self.analysis_lock.release()

    def analyze_next_batch(self):
        """Consume one bounded fresh page; never acknowledge an unseen tail.

        Internal receipt-only pages advance without generating another case.
        A new event arriving during inference remains beyond this page's ceiling
        and is consumed on a subsequent call, including after process restart.
        """
        cursor_path = self.root / "auto-analysis.json"
        with StateLock(self.root / "auto-analysis.lock"):
            checkpoint = self.store.checkpoint()
            cursor = json.loads(cursor_path.read_text(encoding="utf-8")) if cursor_path.exists() else {
                "version": 1, "store_id": checkpoint["store_id"], "last_seq": 0}
            last = cursor.get("last_seq")
            if cursor.get("store_id") != checkpoint["store_id"] or type(last) is not int or not 0 <= last <= checkpoint["last_seq"]:
                raise ValueError("Automatic analysis cursor does not match this evidence store")
            page = [row for row in self.store.query(limit=int(self.config["max_analysis_rows"]), after_seq=last)
                    if row["_seq"] <= checkpoint["last_seq"]]
            if not page:
                return {"status": "idle", "last_seq": last}
            target = page[-1]["_seq"]
            external = [row for row in page if row.get("_origin") != "internal_metadata"]
            case = self.analyze(limit=len(page), initial_after_seq=last, snapshot_last_seq=target) if external else None
            cursor.update(version=1, last_seq=target, last_case_id=case["case_id"] if case else cursor.get("last_case_id"))
            atomic_json(cursor_path, cursor)
            result = {"status": "analyzed" if case else "internal_receipts_skipped", "last_seq": target,
                      "external_rows": len(external), "case_id": case["case_id"] if case else None,
                      "unacknowledged_tail_rows": max(0, self.store.stats()["last_seq"] - target)}
            with self.health_lock:
                self.health["automatic_analysis"] = result
            return result

    def status(self):
        with self.health_lock:
            health = json.loads(json.dumps(self.health))
        return {"product": "AI Observability Cyclometer", "version": "0.1.1",
                "uptime_seconds": round(time.monotonic() - self.started, 3),
                "store": self.store.stats(), "checkpoint": self.store.checkpoint(),
                "model": {"enabled": self.client is not None, "endpoint": self.config["model_url"],
                          "name": self.config.get("model")},
                "budget": self.budget.snapshot(), "trusted_producers": public_producers(self.trusted_producers),
                "analysis_running": self.analysis_lock.locked(), "health": health}

    def close(self):
        self.store.close()
