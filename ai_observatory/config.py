"""Local state initialization and explicit producer enrollment."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import tempfile

from .security import secure_private_directory, verify_private_directory, verify_private_file

DEFAULT_MODEL_URL = "http://127.0.0.1:18772/v1"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\Z")


def atomic_json(path: Path, value: dict) -> None:
    path = Path(path)
    data = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode() + b"\n"
    fd, temp = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def init_state(path: str | Path, *, model_url: str = DEFAULT_MODEL_URL,
               model: str | None = None, calls_per_hour: int = 60) -> dict:
    root = Path(os.path.abspath(os.fspath(path)))
    if not 1 <= calls_per_hour <= 10000:
        raise ValueError("calls_per_hour must be between 1 and 10000")
    config_path = root / "config.json"
    if config_path.exists():
        raise ValueError("State already initialized; existing keys are never replaced")
    if any((root / name).exists() for name in ("integrity.key", "api-token.txt", "producers.json")):
        raise ValueError("Partial state exists; retain it and resolve before initialization")
    permissions = secure_private_directory(root)
    token = secrets.token_urlsafe(32)
    key = secrets.token_bytes(32)
    for name, value in (("integrity.key", key.hex()), ("api-token.txt", token)):
        p = root / name
        fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(value + "\n")
        verify_private_file(p)
    secure_private_directory(root / "cursors")
    secure_private_directory(root / "producer-credentials")
    atomic_json(root / "producers.json", {})
    atomic_json(config_path, {
        "version": 1,
        "api_token_sha256": hashlib.sha256(token.encode()).hexdigest(),
        "model_url": model_url,
        "model": model,
        "calls_per_hour": calls_per_hour,
        "max_analysis_rows": 20,
        "max_observation_rows": 500,
    })
    enroll_producer(root, "load-balancer", "observer", "load-balancer")
    return {"status": "initialized", "state": str(root), "token_file": str(root / "api-token.txt"),
            "secrets_printed": False, "private_permissions": permissions}


def load_config(path: str | Path) -> tuple[Path, dict, bytes, dict]:
    root = Path(os.path.abspath(os.fspath(path)))
    verify_private_directory(root)
    verify_private_directory(root / "producer-credentials")
    for name in ("config.json", "integrity.key", "producers.json", "api-token.txt"):
        verify_private_file(root / name)
    config = json.loads((root / "config.json").read_text(encoding="utf-8"))
    key = bytes.fromhex((root / "integrity.key").read_text(encoding="utf-8").strip())
    producers = json.loads((root / "producers.json").read_text(encoding="utf-8"))
    if config.get("version") != 1 or len(key) != 32:
        raise ValueError("Unsupported or invalid local state")
    return root, config, key, producers


def enroll_producer(path: str | Path, producer: str, actor_kind: str, component_id: str) -> dict:
    root = Path(os.path.abspath(os.fspath(path)))
    verify_private_directory(root)
    verify_private_directory(root / "producer-credentials")
    if not NAME.fullmatch(producer) or not NAME.fullmatch(component_id):
        raise ValueError("Use a bounded producer and component identifier")
    if actor_kind not in {"ai", "automation", "human", "observer", "unknown"}:
        raise ValueError("Unsupported actor kind")
    producers_path = root / "producers.json"
    verify_private_file(producers_path)
    producers = json.loads(producers_path.read_text(encoding="utf-8"))
    if producer in producers:
        raise ValueError("Producer already enrolled; key replacement is not implicit")
    value = {"key_hex": secrets.token_hex(32), "actor_kind": actor_kind, "component_id": component_id}
    credential = {"producer": producer, **value}
    credential_path = root / "producer-credentials" / (producer + ".json")
    if credential_path.exists():
        raise ValueError("Producer credential already exists")
    atomic_json(credential_path, credential)
    verify_private_file(credential_path)
    producers[producer] = value
    atomic_json(producers_path, producers)
    verify_private_file(producers_path)
    return {"producer": producer, "actor_kind": actor_kind, "component_id": component_id,
            "credential_file": str(credential_path), "secrets_printed": False}


def public_producers(producers: dict) -> dict:
    return {name: {"actor_kind": row["actor_kind"], "component_id": row["component_id"]}
            for name, row in producers.items()}
