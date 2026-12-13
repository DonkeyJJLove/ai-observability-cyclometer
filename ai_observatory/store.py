"""Thread-safe, bounded SQLite event storage and declared component inventory."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any

from .events import (
    canonical_bytes, normalize_event, normalize_timestamp, redact_string,
    strict_json_loads, utc_now, validate_json_tree,
)
from .provenance import _check_key

MAX_QUERY_ROWS = 5_000
MAX_CASE_BYTES = 2_097_152
MAX_SBOM_BYTES = 4_194_304
MAX_COMPONENTS = 10_000
MAX_DEPENDENCIES = 50_000
MAX_VERIFY_EVENTS = 1_000_000
_FILTERS = {"actor_id", "session_id", "trace_id", "event_type", "component_id", "since", "until"}
_INDEX_FIELDS = ("actor_id", "session_id", "trace_id", "event_type", "component_id", "occurred_at")
_ZERO_HASH = "0" * 64
_CHAIN_DOMAIN = b"aioc.evidence-chain.v1\x00"
_CHECKPOINT_DOMAIN = b"aioc.evidence-checkpoint.v1\x00"
_INTEGRITY_LIMITATIONS = [
    "The chain authenticates stored records under the configured shared key; it does not prove logged claims are true.",
    "An attacker holding the chain key can recompute the chain and checkpoints.",
    "A retained, independently protected checkpoint is required to detect removal or replacement of a previously committed tail.",
]


def _bounded_int(value: Any, name: str, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer from {minimum} to {maximum}")
    return value


def _text(value: Any, name: str, *, required: bool = True, maximum: int = 1024) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or len(value) > maximum or (required and not value) or any(ord(char) < 32 for char in value):
        raise ValueError(f"{name} must be a bounded {'nonempty ' if required else ''}string")
    return redact_string(value)[0]


class Store:
    """Local evidence database; all operations serialize on one connection lock.

    Separate Store instances/processes serialize writers through SQLite's
    transactions. The caller must protect keys and retained checkpoints outside
    this database. Cases and SBOM imports are bound into the event chain by
    database-owned internal receipts in the same committing transaction.
    """

    def __init__(self, path: str | os.PathLike, key: bytes):
        self.path = str(path)
        self._key = _check_key(key)
        self._lock = threading.RLock()
        self._closed = False
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path, timeout=10, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        try:
            with self._lock:
                self._db.execute("PRAGMA journal_mode=WAL")
                self._db.execute("PRAGMA synchronous=FULL")
                self._db.execute("PRAGMA foreign_keys=ON")
                self._db.execute("PRAGMA busy_timeout=10000")
                self._db.executescript("""
                    CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS events (
                        seq INTEGER PRIMARY KEY AUTOINCREMENT,
                        event_id TEXT NOT NULL UNIQUE,
                        content_json TEXT NOT NULL,
                        content_sha256 TEXT NOT NULL,
                        prev_hash TEXT NOT NULL,
                        chain_hash TEXT NOT NULL,
                        received_at TEXT NOT NULL,
                        actor_id TEXT NOT NULL,
                        session_id TEXT NOT NULL,
                        trace_id TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        component_id TEXT NOT NULL,
                        occurred_at TEXT NOT NULL,
                        origin TEXT NOT NULL DEFAULT 'external',
                        chain_version INTEGER NOT NULL DEFAULT 1
                    );
                    CREATE INDEX IF NOT EXISTS events_trace ON events(trace_id, seq);
                    CREATE INDEX IF NOT EXISTS events_actor ON events(actor_id, seq);
                    CREATE INDEX IF NOT EXISTS events_session ON events(session_id, seq);
                    CREATE INDEX IF NOT EXISTS events_type ON events(event_type, seq);
                    CREATE INDEX IF NOT EXISTS events_component ON events(component_id, seq);
                    CREATE INDEX IF NOT EXISTS events_time ON events(occurred_at, seq);
                    CREATE TABLE IF NOT EXISTS sbom_imports (
                        seq INTEGER PRIMARY KEY AUTOINCREMENT,
                        import_id TEXT NOT NULL UNIQUE,
                        content_json TEXT NOT NULL,
                        content_sha256 TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS cases (
                        seq INTEGER PRIMARY KEY AUTOINCREMENT,
                        case_id TEXT NOT NULL UNIQUE,
                        content_json TEXT NOT NULL,
                        content_sha256 TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                """)
                self._db.execute("BEGIN IMMEDIATE")
                try:
                    self._db.execute("INSERT OR IGNORE INTO metadata(key,value) VALUES('store_id',?)", (uuid.uuid4().hex,))
                    self._db.execute("INSERT OR IGNORE INTO metadata(key,value) VALUES('schema_version','2')")
                    fingerprint = hashlib.sha256(self._key).hexdigest()
                    self._db.execute("INSERT OR IGNORE INTO metadata(key,value) VALUES('key_fingerprint',?)", (fingerprint,))
                    metadata = dict(self._db.execute("SELECT key,value FROM metadata").fetchall())
                    if metadata.get("schema_version") not in {"1", "2"}:
                        raise ValueError("unsupported database schema version")
                    if not hmac.compare_digest(metadata.get("key_fingerprint", ""), fingerprint):
                        raise ValueError("the configured chain key does not match this database")
                    self._store_id = metadata["store_id"]
                    columns = {row["name"] for row in self._db.execute("PRAGMA table_info(events)")}
                    if "origin" not in columns:
                        self._db.execute("ALTER TABLE events ADD COLUMN origin TEXT NOT NULL DEFAULT 'external'")
                    if "chain_version" not in columns:
                        self._db.execute("ALTER TABLE events ADD COLUMN chain_version INTEGER NOT NULL DEFAULT 1")
                    self._db.execute("UPDATE metadata SET value='2' WHERE key='schema_version'")
                    self._db.execute("COMMIT")
                except BaseException:
                    self._db.execute("ROLLBACK")
                    raise
            if self.path != ":memory:":
                try:
                    os.chmod(self.path, 0o600)
                except OSError:
                    pass
        except BaseException:
            self._db.close()
            self._closed = True
            raise

    def _ensure_open(self) -> None:
        if self._closed:
            raise ValueError("store is closed")

    def _chain_hash(self, seq: int, previous: str, event_hash: str, received_at: str,
                    origin: str = "external", version: int = 2) -> str:
        if version not in {1, 2} or origin not in {"external", "internal_metadata"} or version == 1 and origin != "external":
            raise ValueError("unsupported chain version or event origin")
        payload = {"version": version, "store_id": self._store_id, "seq": seq,
                   "previous_hash": previous, "event_hash": event_hash, "received_at": received_at}
        if version == 2:
            payload["origin"] = origin
        return hmac.new(self._key, _CHAIN_DOMAIN + canonical_bytes(payload), hashlib.sha256).hexdigest()

    @staticmethod
    def _public_event(row: sqlite3.Row) -> dict:
        value = json.loads(row["content_json"])
        value.update({"_seq": row["seq"], "_chain_hash": row["chain_hash"], "_received_at": row["received_at"],
                      "_origin": row["origin"], "_chain_version": row["chain_version"]})
        return value

    @staticmethod
    def _same_ingestion_event(candidate: dict, existing: dict) -> bool:
        if candidate.get("attestation") or existing.get("attestation"):
            return False
        for event in (candidate, existing):
            if event.get("attributes", {}).get("_normalization", {}).get("time_source") != "ingestion":
                return False
        left, right = dict(candidate), dict(existing)
        left.pop("occurred_at", None)
        right.pop("occurred_at", None)
        return canonical_bytes(left) == canonical_bytes(right)

    def append(self, event: dict | str) -> dict:
        normalized = normalize_event(event)
        with self._lock:
            self._ensure_open()
            self._db.execute("BEGIN IMMEDIATE")
            try:
                result = self._append_in_transaction(normalized, origin="external")
                self._db.execute("COMMIT")
                return result
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def _append_in_transaction(self, normalized: dict, *, origin: str) -> dict:
        """Privileged path. Caller holds the lock and an open write transaction."""
        content = canonical_bytes(normalized)
        content_hash = hashlib.sha256(content).hexdigest()
        existing = self._db.execute("SELECT * FROM events WHERE event_id=?", (normalized["event_id"],)).fetchone()
        if existing is not None:
            stored = json.loads(existing["content_json"])
            if existing["origin"] != origin or (content.decode("utf-8") != existing["content_json"] and not self._same_ingestion_event(normalized, stored)):
                raise ValueError("conflicting content or origin for an existing event_id")
            return {**self._public_event(existing), "duplicate": True}
        last = self._db.execute("SELECT seq,chain_hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        seq = 1 if last is None else last["seq"] + 1
        previous = _ZERO_HASH if last is None else last["chain_hash"]
        received_at = utc_now()
        chain_hash = self._chain_hash(seq, previous, content_hash, received_at, origin, 2)
        self._db.execute(
            "INSERT INTO events(seq,event_id,content_json,content_sha256,prev_hash,chain_hash,received_at,actor_id,session_id,trace_id,event_type,component_id,occurred_at,origin,chain_version) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (seq, normalized["event_id"], content.decode("utf-8"), content_hash, previous,
             chain_hash, received_at, *(normalized[field] for field in _INDEX_FIELDS), origin, 2),
        )
        return {**normalized, "_seq": seq, "_chain_hash": chain_hash, "_received_at": received_at,
                "_origin": origin, "_chain_version": 2, "duplicate": False}

    @staticmethod
    def _artifact_payload(value: dict) -> dict:
        return {key: item for key, item in value.items() if key != "chain_receipt"}

    def _bind_artifact_in_transaction(self, value: dict, kind: str) -> dict:
        payload = self._artifact_payload(value)
        artifact_id = payload["import_id" if kind == "sbom" else "case_id"]
        artifact_hash = hashlib.sha256(canonical_bytes(payload)).hexdigest()
        receipt = normalize_event({
            "event_id": "meta-" + kind + "-" + artifact_id,
            "source": "aioc.meta", "occurred_at": payload["created_at"],
            "actor_id": "aioc-evidence-store", "component_id": "aioc-evidence-store",
            "event_type": "aioc.meta." + ("sbom_import" if kind == "sbom" else "case_publication"),
            "action": "bind_artifact", "outcome": "committed",
            "attributes": {"artifact_kind": kind, "artifact_id": artifact_id,
                           "artifact_sha256": artifact_hash,
                           "hash_scope": "canonical-artifact-excluding-chain_receipt"},
        })
        stored = self._append_in_transaction(receipt, origin="internal_metadata")
        return {**payload, "chain_receipt": {"event_id": stored["event_id"], "seq": stored["_seq"],
                    "chain_hash": stored["_chain_hash"], "artifact_sha256": artifact_hash,
                    "hash_scope": "canonical-artifact-excluding-chain_receipt"}}

    def _verify_artifact_binding(self, value: dict, kind: str) -> None:
        binding = value.get("chain_receipt")
        if not isinstance(binding, dict):
            raise ValueError("artifact has no internal chain receipt; reimport or republish legacy data")
        receipt_id = binding.get("event_id")
        if not isinstance(receipt_id, str):
            raise ValueError("invalid artifact chain receipt")
        row = self._db.execute("SELECT * FROM events WHERE event_id=?", (receipt_id,)).fetchone()
        if row is None or row["origin"] != "internal_metadata" or row["chain_version"] != 2:
            raise ValueError("artifact receipt is absent or not database-owned")
        encoded = row["content_json"].encode("utf-8")
        digest = hashlib.sha256(encoded).hexdigest()
        expected_chain = self._chain_hash(row["seq"], row["prev_hash"], digest, row["received_at"], row["origin"], row["chain_version"])
        if not hmac.compare_digest(digest, row["content_sha256"]) or not hmac.compare_digest(expected_chain, row["chain_hash"]):
            raise ValueError("artifact receipt chain authentication failed")
        receipt = json.loads(encoded)
        payload = self._artifact_payload(value)
        artifact_id = payload.get("import_id" if kind == "sbom" else "case_id")
        artifact_hash = hashlib.sha256(canonical_bytes(payload)).hexdigest()
        attrs = receipt.get("attributes", {})
        expected_type = "aioc.meta." + ("sbom_import" if kind == "sbom" else "case_publication")
        if (receipt.get("event_type") != expected_type or attrs.get("artifact_kind") != kind
                or attrs.get("artifact_id") != artifact_id or attrs.get("artifact_sha256") != artifact_hash
                or binding.get("artifact_sha256") != artifact_hash or binding.get("seq") != row["seq"]
                or binding.get("chain_hash") != row["chain_hash"]
                or binding.get("hash_scope") != "canonical-artifact-excluding-chain_receipt"):
            raise ValueError("artifact body differs from its authenticated internal receipt")

    def query(self, filters: dict | None = None, limit: int = 200, after_seq: int = 0) -> list[dict]:
        _bounded_int(limit, "limit", 1, MAX_QUERY_ROWS)
        _bounded_int(after_seq, "after_seq", 0, (1 << 63) - 1)
        if filters is None:
            filters = {}
        if not isinstance(filters, dict) or set(filters) - _FILTERS:
            raise ValueError("unsupported query filter")
        clauses = ["seq > ?"]
        values: list[Any] = [after_seq]
        normalized_times = {}
        for name, value in filters.items():
            if name in {"since", "until"}:
                if not isinstance(value, str):
                    raise ValueError("time filters must be ISO8601 strings")
                stamp = normalize_timestamp(value)
                normalized_times[name] = stamp
                clauses.append("occurred_at " + (">=" if name == "since" else "<=") + " ?")
                values.append(stamp)
            else:
                if not isinstance(value, str) or len(value) > 256 or any(ord(char) < 32 for char in value):
                    raise ValueError("query filters must be bounded strings")
                clauses.append(name + " = ?")
                values.append(value)
        if normalized_times.get("since", "") > normalized_times.get("until", "9999"):
            raise ValueError("since must not be later than until")
        values.append(limit)
        with self._lock:
            self._ensure_open()
            rows = self._db.execute("SELECT * FROM events WHERE " + " AND ".join(clauses) + " ORDER BY seq ASC LIMIT ?", values).fetchall()
            return [self._public_event(row) for row in rows]

    def stats(self) -> dict:
        with self._lock:
            self._ensure_open()
            result = dict(self._db.execute("SELECT COUNT(*) AS event_count,COALESCE(MAX(seq),0) AS last_seq FROM events").fetchone())
            result.update({"case_count": self._db.execute("SELECT COUNT(*) FROM cases").fetchone()[0],
                           "sbom_import_count": self._db.execute("SELECT COUNT(*) FROM sbom_imports").fetchone()[0],
                           "store_id": self._store_id})
            inventory = self.components()
            result["component_count"] = len(inventory["components"])
            return result

    def checkpoint(self) -> dict:
        with self._lock:
            self._ensure_open()
            last = self._db.execute("SELECT seq,chain_hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
            payload = {"version": 1, "store_id": self._store_id,
                       "last_seq": last["seq"] if last else 0,
                       "chain_hash": last["chain_hash"] if last else _ZERO_HASH,
                       "created_at": utc_now()}
            return {**payload, "mac": hmac.new(self._key, _CHECKPOINT_DOMAIN + canonical_bytes(payload), hashlib.sha256).hexdigest()}

    def verify_chain(self, expected_checkpoint: dict | None = None) -> dict:
        errors: list[dict] = []
        checked = 0
        previous = _ZERO_HASH
        last_seq = 0
        checkpoint_matched: bool | None = None
        artifact_count = 0
        with self._lock:
            self._ensure_open()
            self._db.execute("BEGIN")
            try:
                cursor = self._db.execute("SELECT * FROM events ORDER BY seq ASC LIMIT ?", (MAX_VERIFY_EVENTS + 1,))
                for row in cursor:
                    if checked == MAX_VERIFY_EVENTS:
                        errors.append({"code": "verification_budget_exceeded", "seq": row["seq"]})
                        break
                    checked += 1
                    seq = row["seq"]
                    row_errors = []
                    if seq != last_seq + 1:
                        row_errors.append("sequence_gap")
                    if not hmac.compare_digest(row["prev_hash"], previous):
                        row_errors.append("previous_hash_mismatch")
                    try:
                        value = json.loads(row["content_json"])
                        encoded = canonical_bytes(value)
                        digest = hashlib.sha256(encoded).hexdigest()
                        if encoded.decode("utf-8") != row["content_json"] or not hmac.compare_digest(digest, row["content_sha256"]):
                            row_errors.append("content_hash_mismatch")
                        if canonical_bytes(normalize_event(value)) != encoded:
                            row_errors.append("invalid_normalized_content")
                        if value.get("event_id") != row["event_id"] or any(value.get(field) != row[field] for field in _INDEX_FIELDS):
                            row_errors.append("index_content_mismatch")
                        expected = self._chain_hash(seq, row["prev_hash"], digest, row["received_at"], row["origin"], row["chain_version"])
                        if not hmac.compare_digest(expected, row["chain_hash"]):
                            row_errors.append("chain_hmac_mismatch")
                        if row["origin"] == "internal_metadata":
                            kind = value.get("attributes", {}).get("artifact_kind")
                            artifact_id = value.get("attributes", {}).get("artifact_id")
                            table, id_column = ("sbom_imports", "import_id") if kind == "sbom" else ("cases", "case_id")
                            if kind not in {"sbom", "case"} or not isinstance(artifact_id, str):
                                row_errors.append("invalid_internal_receipt")
                            else:
                                artifact = self._db.execute("SELECT content_json,content_sha256 FROM " + table + " WHERE " + id_column + "=?", (artifact_id,)).fetchone()
                                if artifact is None:
                                    row_errors.append("bound_artifact_missing")
                                else:
                                    artifact_value = json.loads(artifact["content_json"])
                                    if artifact_value.get("chain_receipt", {}).get("event_id") != row["event_id"]:
                                        row_errors.append("artifact_receipt_mismatch")
                                    if hashlib.sha256(artifact["content_json"].encode()).hexdigest() != artifact["content_sha256"]:
                                        row_errors.append("artifact_content_hash_mismatch")
                                    self._verify_artifact_binding(artifact_value, kind)
                    except (ValueError, TypeError, KeyError, RecursionError):
                        row_errors.append("invalid_content")
                    for code in row_errors:
                        if len(errors) < 20:
                            errors.append({"code": code, "seq": seq})
                    previous, last_seq = row["chain_hash"], seq
                for table, kind in (("sbom_imports", "sbom"), ("cases", "case")):
                    for artifact in self._db.execute("SELECT content_json FROM " + table + " LIMIT ?", (100_001,)):
                        artifact_count += 1
                        if artifact_count > 100_000:
                            errors.append({"code": "artifact_verification_budget_exceeded", "seq": None})
                            break
                        try:
                            self._verify_artifact_binding(json.loads(artifact["content_json"]), kind)
                        except (ValueError, KeyError, TypeError):
                            if len(errors) < 20:
                                errors.append({"code": "unbound_or_changed_artifact", "seq": None})
                if expected_checkpoint is not None:
                    checkpoint_matched = False
                    required = {"version", "store_id", "last_seq", "chain_hash", "created_at", "mac"}
                    try:
                        if not isinstance(expected_checkpoint, dict) or set(expected_checkpoint) != required:
                            raise ValueError("malformed checkpoint")
                        payload = {key: value for key, value in expected_checkpoint.items() if key != "mac"}
                        _bounded_int(payload["last_seq"], "checkpoint last_seq", 0, (1 << 63) - 1)
                        expected_mac = hmac.new(self._key, _CHECKPOINT_DOMAIN + canonical_bytes(payload), hashlib.sha256).hexdigest()
                        if payload["version"] != 1 or payload["store_id"] != self._store_id or not isinstance(expected_checkpoint["mac"], str) or not hmac.compare_digest(expected_mac, expected_checkpoint["mac"]):
                            raise ValueError("checkpoint authentication failed")
                        anchor = self._db.execute("SELECT chain_hash FROM events WHERE seq=?", (payload["last_seq"],)).fetchone() if payload["last_seq"] else None
                        actual_hash = anchor["chain_hash"] if anchor else (_ZERO_HASH if payload["last_seq"] == 0 else None)
                        checkpoint_matched = actual_hash is not None and hmac.compare_digest(actual_hash, payload["chain_hash"])
                        if not checkpoint_matched:
                            errors.append({"code": "checkpoint_missing_or_changed", "seq": payload["last_seq"]})
                    except (ValueError, TypeError, KeyError):
                        errors.append({"code": "invalid_checkpoint", "seq": None})
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return {"verified": not errors, "valid": not errors, "checked_events": checked,
                "last_seq": last_seq, "chain_hash": previous, "store_id": self._store_id,
                "errors": errors[:20], "checkpoint_matched": checkpoint_matched,
                "checked_artifacts": artifact_count, "artifacts_verified": not errors,
                "truncation_checked": expected_checkpoint is not None and checkpoint_matched is True,
                "limitations": list(_INTEGRITY_LIMITATIONS)}

    def import_sbom(self, document: dict | str) -> dict:
        if isinstance(document, str):
            if len(document.encode("utf-8")) > MAX_SBOM_BYTES:
                raise ValueError("SBOM byte budget exceeded")
            try:
                document = strict_json_loads(document)
            except (ValueError, RecursionError) as exc:
                raise ValueError("malformed SBOM JSON") from exc
        if not isinstance(document, dict):
            raise ValueError("SBOM must be a JSON object")
        validate_json_tree(document, max_depth=24, max_nodes=200_000, max_string=65_536)
        document_bytes = canonical_bytes(document)
        if len(document_bytes) > MAX_SBOM_BYTES:
            raise ValueError("SBOM byte budget exceeded")
        components: dict[str, dict] = {}
        dependencies: dict[str, set[str]] = {}
        limitations = [
            "This is a bounded component/dependency subset import, not full schema or SBOM conformance validation.",
            "An imported SBOM declares inventory and relationships; it does not attest installed or running binaries.",
            "Hashes, versions and package URLs are declarations and have not been checked against artifacts.",
            "A missing dependency edge can reflect incomplete inventory; it is not proof of unauthorized software.",
        ]
        generated_ids = 0
        ignored_relations = 0
        unknown_dependency_refs: set[str] = set()

        def add_component(item: dict, fmt: str) -> None:
            nonlocal generated_ids
            if len(components) >= MAX_COMPONENTS or not isinstance(item, dict):
                raise ValueError("invalid component or component budget exceeded")
            name = _text(item.get("name"), "component name")
            version = _text(item.get("version" if fmt == "CycloneDX" else "versionInfo"), "component version", required=False)
            ref = item.get("bom-ref" if fmt == "CycloneDX" else "SPDXID")
            if ref is None and fmt == "CycloneDX":
                ref = "generated:" + hashlib.sha256(canonical_bytes({"name": name, "version": version, "purl": item.get("purl")})).hexdigest()
                generated_ids += 1
            ref = _text(ref, "component reference", maximum=256)
            if ref in components:
                raise ValueError("duplicate component reference in SBOM")
            purl = item.get("purl") if fmt == "CycloneDX" else None
            if fmt == "SPDX":
                external_refs = item.get("externalRefs", [])
                if not isinstance(external_refs, list):
                    raise ValueError("SPDX externalRefs must be an array")
                for external in external_refs:
                    if isinstance(external, dict) and external.get("referenceType") == "purl":
                        purl = external.get("referenceLocator")
                        break
            hashes = item.get("hashes" if fmt == "CycloneDX" else "checksums", [])
            if not isinstance(hashes, list) or len(hashes) > 32:
                raise ValueError("invalid component hashes")
            normalized_hashes = []
            for entry in hashes:
                if not isinstance(entry, dict):
                    raise ValueError("invalid component hash")
                normalized_hashes.append({
                    "algorithm": _text(entry.get("alg" if fmt == "CycloneDX" else "algorithm"), "hash algorithm", maximum=64),
                    "value": _text(entry.get("content" if fmt == "CycloneDX" else "checksumValue"), "hash value", maximum=256),
                })
            components[ref] = {"component_id": ref, "id": ref, "name": name, "version": version,
                               "type": _text(item.get("type", "package"), "component type", maximum=128),
                               "purl": _text(purl, "package URL", required=False, maximum=2048), "hashes": normalized_hashes}

        if document.get("bomFormat") == "CycloneDX":
            fmt = "CycloneDX"
            version = _text(document.get("specVersion"), "CycloneDX specVersion", maximum=16)
            if version not in {"1.4", "1.5", "1.6", "1.7"}:
                raise ValueError("supported CycloneDX component/dependency subset versions are 1.4 through 1.7")
            pending = document.get("components", [])
            if not isinstance(pending, list):
                raise ValueError("CycloneDX components must be an array")
            pending = list(pending)
            metadata = document.get("metadata", {})
            if not isinstance(metadata, dict):
                raise ValueError("CycloneDX metadata must be an object")
            if "component" in metadata:
                pending.append(metadata["component"])
            while pending:
                item = pending.pop()
                add_component(item, fmt)
                children = item.get("components", [])
                if not isinstance(children, list):
                    raise ValueError("nested components must be an array")
                pending.extend(children)
            raw_dependencies = document.get("dependencies", [])
            if not isinstance(raw_dependencies, list) or len(raw_dependencies) > MAX_DEPENDENCIES:
                raise ValueError("invalid dependencies or dependency budget exceeded")
            edge_count = 0
            for entry in raw_dependencies:
                if not isinstance(entry, dict):
                    raise ValueError("dependency entry must be an object")
                ref = _text(entry.get("ref"), "dependency reference", maximum=256)
                targets = entry.get("dependsOn", [])
                if not isinstance(targets, list):
                    raise ValueError("dependsOn must be an array")
                edge_count += len(targets)
                if edge_count > MAX_DEPENDENCIES:
                    raise ValueError("dependency edge budget exceeded")
                if ref in dependencies:
                    raise ValueError("duplicate dependency declaration")
                dependencies[ref] = {_text(target, "dependency target", maximum=256) for target in targets}
            if document.get("services"):
                limitations.append("CycloneDX services are outside this component-only subset and are not imported.")
            if document.get("compositions"):
                limitations.append("CycloneDX composition completeness claims are not interpreted by this subset.")
            limitations.append("CycloneDX nesting is retained as inventory only; containment is not inferred as a dependency.")
        elif document.get("spdxVersion") == "SPDX-2.3":
            fmt, version = "SPDX", "2.3"
            packages = document.get("packages", [])
            if not isinstance(packages, list) or len(packages) > MAX_COMPONENTS:
                raise ValueError("invalid SPDX packages")
            for item in packages:
                add_component(item, fmt)
            relationships = document.get("relationships", [])
            if not isinstance(relationships, list) or len(relationships) > MAX_DEPENDENCIES:
                raise ValueError("invalid SPDX relationships")
            for relation in relationships:
                if not isinstance(relation, dict):
                    raise ValueError("SPDX relationship must be an object")
                kind = relation.get("relationshipType")
                if kind not in {"DEPENDS_ON", "DEPENDENCY_OF"}:
                    ignored_relations += 1
                    continue
                origin = _text(relation.get("spdxElementId"), "SPDX relationship origin", maximum=256)
                target = _text(relation.get("relatedSpdxElement"), "SPDX relationship target", maximum=256)
                if kind == "DEPENDENCY_OF":
                    origin, target = target, origin
                if target == "NOASSERTION" or origin == "NOASSERTION":
                    unknown_dependency_refs.add(origin)
                    continue
                if target == "NONE":
                    dependencies.setdefault(origin, set())
                else:
                    dependencies.setdefault(origin, set()).add(target)
            limitations.append("SPDX 2.3 packages, checksums, purl references, DEPENDS_ON and DEPENDENCY_OF are imported; files, snippets, licenses, external documents and other relationship types are not interpreted.")
        else:
            raise ValueError("supported SBOM formats are CycloneDX JSON and SPDX-2.3 JSON")
        if generated_ids:
            limitations.append(f"{generated_ids} components lack bom-ref; generated internal IDs cannot resolve absent references.")
        if ignored_relations:
            limitations.append(f"{ignored_relations} SPDX relationships outside the dependency subset were ignored.")
        referenced = set(dependencies)
        for targets in dependencies.values():
            referenced.update(targets)
        unresolved = sorted(referenced - set(components))
        if unresolved:
            limitations.append("Some dependency references do not resolve to imported components; they may reference external documents, services or absent inventory.")
        result = {"import_id": "sbom_" + uuid.uuid4().hex, "created_at": utc_now(),
                  "format": fmt, "spec_version": version,
                  "document_sha256": hashlib.sha256(document_bytes).hexdigest(),
                  "components": sorted(components.values(), key=lambda item: item["component_id"]),
                  "dependencies": [{"ref": ref, "depends_on": sorted(targets)} for ref, targets in sorted(dependencies.items())],
                  "unresolved_references": unresolved, "unknown_dependency_refs": sorted(unknown_dependency_refs),
                  "limitations": limitations}
        encoded = canonical_bytes(result)
        if len(encoded) > MAX_SBOM_BYTES:
            raise ValueError("normalized inventory byte budget exceeded")
        with self._lock:
            self._ensure_open()
            self._db.execute("BEGIN IMMEDIATE")
            try:
                result = self._bind_artifact_in_transaction(result, "sbom")
                encoded = canonical_bytes(result)
                if len(encoded) > MAX_SBOM_BYTES:
                    raise ValueError("chain-bound inventory byte budget exceeded")
                self._db.execute("INSERT INTO sbom_imports(import_id,content_json,content_sha256,created_at) VALUES(?,?,?,?)",
                                 (result["import_id"], encoded.decode("utf-8"), hashlib.sha256(encoded).hexdigest(), result["created_at"]))
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return result

    def components(self, snapshot_last_seq: int | None = None) -> dict:
        if snapshot_last_seq is not None:
            _bounded_int(snapshot_last_seq, "snapshot_last_seq", 0, (1 << 63) - 1)
        with self._lock:
            self._ensure_open()
            if snapshot_last_seq is None:
                row = self._db.execute("SELECT content_json,content_sha256 FROM sbom_imports ORDER BY seq DESC LIMIT 1").fetchone()
            else:
                row = self._db.execute(
                    "SELECT s.content_json,s.content_sha256 FROM sbom_imports AS s "
                    "JOIN events AS e ON e.event_id=('meta-sbom-' || s.import_id) "
                    "WHERE e.origin='internal_metadata' AND e.seq<=? ORDER BY s.seq DESC LIMIT 1",
                    (snapshot_last_seq,),
                ).fetchone()
            if row is None:
                return {"format": None, "components": [], "dependencies": [], "unresolved_references": [],
                        "limitations": ["No component inventory has been imported."]}
            if not hmac.compare_digest(hashlib.sha256(row["content_json"].encode("utf-8")).hexdigest(), row["content_sha256"]):
                raise ValueError("stored SBOM content digest mismatch")
            value = json.loads(row["content_json"])
            self._verify_artifact_binding(value, "sbom")
            return value

    def save_case(self, case: dict) -> dict:
        if not isinstance(case, dict):
            raise ValueError("case must be an object")
        validate_json_tree(case, max_depth=24, max_nodes=50_000, max_string=262_144)
        if len(canonical_bytes(case)) > MAX_CASE_BYTES:
            raise ValueError("case byte budget exceeded")
        value = json.loads(canonical_bytes(case))
        value.pop("chain_receipt", None)
        case_id = value.get("case_id") or "case_" + uuid.uuid4().hex
        _text(case_id, "case_id", maximum=256)
        evidence = value.get("evidence_ids", [])
        if not isinstance(evidence, list) or len(evidence) > 10_000 or any(not isinstance(item, str) or not item or len(item) > 256 for item in evidence):
            raise ValueError("case evidence_ids must be bounded event identifiers")
        evidence_set = set(evidence)
        for container in [value, value.get("assessment"), value.get("model_assessment"), value.get("relation_analysis"), value.get("initial_relation_analysis")]:
            if not isinstance(container, dict):
                continue
            findings = container.get("findings", [])
            if not isinstance(findings, list):
                raise ValueError("case findings must be an array")
            for finding in findings:
                if not isinstance(finding, dict) or not isinstance(finding.get("evidence_ids", []), list):
                    raise ValueError("case finding evidence must be an array")
                if any(not isinstance(item, str) or item not in evidence_set for item in finding.get("evidence_ids", [])):
                    raise ValueError("case finding references evidence outside the case")
        with self._lock:
            self._ensure_open()
            self._db.execute("BEGIN IMMEDIATE")
            try:
                evidence_list = sorted(evidence_set)
                for offset in range(0, len(evidence_list), 400):
                    chunk = evidence_list[offset:offset + 400]
                    placeholders = ",".join("?" for _ in chunk)
                    found = {row[0] for row in self._db.execute("SELECT event_id FROM events WHERE event_id IN (" + placeholders + ")", chunk)}
                    if set(chunk) != found:
                        raise ValueError("case references unknown event evidence")
                existing = self._db.execute("SELECT content_json,created_at FROM cases WHERE case_id=?", (case_id,)).fetchone()
                value["case_id"] = case_id
                value["created_at"] = normalize_timestamp(value.get("created_at") or (existing["created_at"] if existing else utc_now()))
                encoded = canonical_bytes(value)
                if len(encoded) > MAX_CASE_BYTES:
                    raise ValueError("case byte budget exceeded")
                if existing:
                    existing_value = json.loads(existing["content_json"])
                    self._verify_artifact_binding(existing_value, "case")
                    if canonical_bytes(self._artifact_payload(existing_value)) != encoded:
                        raise ValueError("conflicting content for an existing case_id")
                    value = existing_value
                else:
                    value = self._bind_artifact_in_transaction(value, "case")
                    encoded = canonical_bytes(value)
                    if len(encoded) > MAX_CASE_BYTES:
                        raise ValueError("chain-bound case byte budget exceeded")
                    self._db.execute("INSERT INTO cases(case_id,content_json,content_sha256,created_at) VALUES(?,?,?,?)",
                                     (case_id, encoded.decode("utf-8"), hashlib.sha256(encoded).hexdigest(), value["created_at"]))
                self._db.execute("COMMIT")
                return value
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def _case_from_row(self, row: sqlite3.Row) -> dict:
        if not hmac.compare_digest(hashlib.sha256(row["content_json"].encode("utf-8")).hexdigest(), row["content_sha256"]):
            raise ValueError("stored case content digest mismatch")
        value = json.loads(row["content_json"])
        self._verify_artifact_binding(value, "case")
        return value

    def cases(self, limit: int = 50) -> list[dict]:
        _bounded_int(limit, "limit", 1, 200)
        with self._lock:
            self._ensure_open()
            return [self._case_from_row(row) for row in self._db.execute("SELECT * FROM cases ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()]

    def get_case(self, case_id: str) -> dict | None:
        _text(case_id, "case_id", maximum=256)
        with self._lock:
            self._ensure_open()
            row = self._db.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
            return None if row is None else self._case_from_row(row)

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._db.close()
                self._closed = True

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
