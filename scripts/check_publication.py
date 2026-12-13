"""Refuse accidental publication of runtime state, credentials or unsupported claims."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

ALLOWED_GENERATED_ROOT = "validation/evidence/"


def inspect(root):
    findings = []
    paths = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or any(p in {".git", ".venv", "__pycache__", "build", "dist"} or p.endswith(".egg-info") for p in path.relative_to(root).parts):
            continue
        name = path.relative_to(root).as_posix()
        if any(p in {".runtime", "state", "private-acceptance", "producer-credentials"} for p in path.relative_to(root).parts):
            findings.append({"path": name, "reason": "private_runtime_directory"}); continue
        if path.suffix.lower() in {".key", ".pem", ".sqlite", ".sqlite3", ".db", ".gguf", ".env"} or path.name == "api-token.txt":
            findings.append({"path": name, "reason": "private_or_external_binary"}); continue
        if path.stat().st_size > 5 * 1024 * 1024:
            findings.append({"path": name, "reason": "unexpected_large_source_artifact"}); continue
        data = path.read_bytes()
        if name.startswith(ALLOWED_GENERATED_ROOT) and path.suffix == ".json":
            try:
                obj = json.loads(data)
            except ValueError:
                findings.append({"path": name, "reason": "invalid_public_evidence_json"}); continue
            def walk(value):
                if isinstance(value, dict):
                    for key, child in value.items():
                        if key.lower() in {"key_hex", "api_token", "authorization", "api_token_sha256", "password", "private_key"} and child:
                            findings.append({"path": name, "reason": "secret_field_in_public_evidence", "field": key})
                        walk(child)
                elif isinstance(value, list):
                    for child in value: walk(child)
            walk(obj)
        if re.search(rb"(?:ghp_|github_pat_)[A-Za-z0-9_]{20,}", data):
            findings.append({"path": name, "reason": "credential_pattern"})
        paths.append({"path": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)})
    return {"status": "PASS" if not findings else "REFUSED", "findings": findings,
            "files": paths, "scope": "Release file hygiene; does not establish product or scientific acceptance."}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = inspect(args.root.resolve())
    if args.output:
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2); stream.write("\n")
    print(json.dumps({"status": result["status"], "findings": result["findings"], "files": len(result["files"])}))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
