"""Bounded JSONL/text ingestion with restart-safe, at-least-once file cursors."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import threading

from .config import atomic_json
from .events import normalize_event
from .locking import StateLock

FIELDS = {"occurred_at", "actor_id", "session_id", "trace_id", "parent_id", "event_type",
          "component_id", "action", "outcome", "duration_ms", "event_id"}


def _strict_json(raw: str):
    def pairs(items):
        value = {}
        for key, child in items:
            if key in value:
                raise ValueError("Duplicate JSON key")
            value[key] = child
        return value
    def nonfinite(value):
        raise ValueError("Non-finite JSON value")
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=nonfinite)


def map_record(record: dict, mapping: dict | None) -> dict:
    if not mapping:
        return record
    if not isinstance(mapping, dict) or set(mapping) - FIELDS:
        raise ValueError("Unsupported mapping field")
    result = dict(record)
    for destination, path in mapping.items():
        if not isinstance(path, str) or not path or len(path) > 256:
            raise ValueError("Mapping paths must be bounded dotted field names")
        value = record
        for key in path.split("."):
            if not isinstance(value, dict) or key not in value:
                value = None
                break
            value = value[key]
        if value is not None:
            result[destination] = value
    return result


class FileIngestor:
    """One active reader per instance; event insert precedes cursor publication.

    Complete records are re-read after a crash between these two operations;
    stable event IDs make this idempotent. Rotation is detected by file identity,
    truncation and a prefix fingerprint. Extremely fast copy-truncate-and-regrow
    with an identical prefix can evade polling: producers should rename files.
    """

    def __init__(self, store, state_dir: str | Path, path: str | Path, *, source="file",
                 format="auto", mapping=None, max_line_bytes=1048576):
        if format not in {"auto", "jsonl", "text"}:
            raise ValueError("format must be auto, jsonl or text")
        if not 1024 <= max_line_bytes <= 8 * 1024 * 1024:
            raise ValueError("Unsupported record-size bound")
        self.store = store
        self.path = Path(path).resolve()
        self.source = str(source)
        self.format = format
        self.mapping = mapping
        self.max_line_bytes = max_line_bytes
        self.lock = threading.Lock()
        cursor_root = Path(state_dir) / "cursors"
        cursor_root.mkdir(parents=True, exist_ok=True)
        self.path_id = hashlib.sha256(os.fsencode(str(self.path))).hexdigest()
        self.cursor_path = cursor_root / (self.path_id + ".json")
        if self.cursor_path.exists():
            self.cursor = _strict_json(self.cursor_path.read_text(encoding="utf-8"))
            if self.cursor.get("path_id") != self.path_id or self.cursor.get("version") != 1:
                raise ValueError("Cursor identity/version mismatch")
        else:
            self.cursor = {"version": 1, "path_id": self.path_id, "generation": 0,
                           "position": 0, "line_number": 0, "file_identity": None,
                           "prefix_length": 0, "prefix_sha256": None,
                           "discarding_oversized": False, "accepted": 0,
                           "duplicates": 0, "rejected": 0, "bytes_consumed": 0}

    def _save(self):
        atomic_json(self.cursor_path, self.cursor)

    def _reject(self, reason: str, offset: int, raw_hash: str | None = None):
        self.cursor["rejected"] += 1
        self.cursor["last_rejection"] = {"reason": reason, "offset": offset,
                                         "generation": self.cursor["generation"],
                                         "raw_sha256": raw_hash}

    def poll(self, *, final=False, max_records=1000) -> dict:
        if not 1 <= max_records <= 100000:
            raise ValueError("Invalid ingestion batch bound")
        with self.lock, StateLock(self.cursor_path.with_suffix(".lock")):
            if self.cursor_path.exists():
                self.cursor = _strict_json(self.cursor_path.read_text(encoding="utf-8"))
            before = {k: self.cursor[k] for k in ("accepted", "duplicates", "rejected", "bytes_consumed")}
            if not self.path.is_file():
                return {"status": "source_unavailable", "source": self.source, "path_id": self.path_id,
                        "accepted": 0, "duplicates": 0, "rejected": 0, "bytes_consumed": 0}
            with self.path.open("rb") as stream:
                st = os.fstat(stream.fileno())
                identity = [st.st_dev, st.st_ino]
                length = self.cursor["prefix_length"]
                existing_prefix = stream.read(length) if length else b""
                changed = (self.cursor["file_identity"] is not None and
                           (identity != self.cursor["file_identity"] or st.st_size < self.cursor["position"] or
                            (length and hashlib.sha256(existing_prefix).hexdigest() != self.cursor["prefix_sha256"])))
                if changed:
                    self.cursor.update(generation=self.cursor["generation"] + 1, position=0,
                                       line_number=0, prefix_length=0, prefix_sha256=None,
                                       discarding_oversized=False)
                self.cursor["file_identity"] = identity
                if not self.cursor["prefix_length"] and st.st_size:
                    stream.seek(0)
                    prefix = stream.read(min(st.st_size, 256))
                    self.cursor.update(prefix_length=len(prefix), prefix_sha256=hashlib.sha256(prefix).hexdigest())
                stream.seek(self.cursor["position"])
                processed = 0
                # Bytes per poll also remain bounded even for an endless oversized line.
                byte_budget = min(32 * 1024 * 1024, max_records * self.max_line_bytes)
                consumed = 0
                while processed < max_records and consumed < byte_budget:
                    offset = stream.tell()
                    raw = stream.readline(self.max_line_bytes + 1)
                    if not raw:
                        break
                    complete = raw.endswith(b"\n")
                    if self.cursor["discarding_oversized"]:
                        self.cursor["position"] = stream.tell()
                        consumed += len(raw)
                        self.cursor["bytes_consumed"] += len(raw)
                        if complete or (final and stream.tell() == st.st_size):
                            self.cursor["discarding_oversized"] = False
                            self.cursor["line_number"] += 1
                            processed += 1
                        self._save()
                        continue
                    if len(raw) > self.max_line_bytes:
                        self._reject("record_exceeds_byte_limit", offset, hashlib.sha256(raw).hexdigest())
                        self.cursor["discarding_oversized"] = not complete
                        self.cursor["position"] = stream.tell()
                        self.cursor["bytes_consumed"] += len(raw)
                        consumed += len(raw)
                        if complete:
                            processed += 1
                            self.cursor["line_number"] += 1
                        self._save()
                        continue
                    if not complete and not final:
                        break  # An unfinished record is never committed as complete.
                    digest = hashlib.sha256(raw).hexdigest()
                    try:
                        text = raw.decode("utf-8-sig", errors="strict").strip()
                        if text:
                            parse_json = self.format == "jsonl" or (self.format == "auto" and text.startswith("{"))
                            record = _strict_json(text) if parse_json else {"event_type": "log", "attributes": {"message": text}}
                            if not isinstance(record, dict):
                                raise ValueError("Expected an object record")
                            record = map_record(record, self.mapping)
                            if not record.get("event_id"):
                                record["event_id"] = "file-" + hashlib.sha256(
                                    (self.path_id + ":" + str(self.cursor["generation"]) + ":" + str(offset) + ":" + digest).encode()).hexdigest()
                            normalized = normalize_event(record, source=self.source)
                            result = self.store.append(normalized)
                            self.cursor["duplicates" if result.get("duplicate") else "accepted"] += 1
                    except (ValueError, UnicodeError, RecursionError, TypeError) as error:
                        self._reject(type(error).__name__, offset, digest)
                    self.cursor["position"] = stream.tell()
                    self.cursor["line_number"] += 1
                    self.cursor["bytes_consumed"] += len(raw)
                    consumed += len(raw)
                    processed += 1
                    self._save()
                self._save()
            return {"status": "ingested", "source": self.source, "path_id": self.path_id,
                    "generation": self.cursor["generation"], "position": self.cursor["position"],
                    "pending_partial_record": self.cursor["position"] < st.st_size,
                    **{k: self.cursor[k] - before[k] for k in before},
                    "last_rejection": self.cursor.get("last_rejection")}

    def follow(self, stop_event, *, interval=1.0, callback=None):
        if interval < 0.1:
            raise ValueError("Polling interval must be at least 0.1 seconds")
        while not stop_event.is_set():
            result = self.poll()
            if callback:
                callback(result)
            stop_event.wait(interval)
