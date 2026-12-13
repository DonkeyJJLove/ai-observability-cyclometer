"""Reassemble the published synthetic runtime and verify every original hash."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def materialize(destination):
    source = Path(__file__).resolve().parent / "docker-49176246871" / "run"
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError("destination must be a new directory")
    pieces = json.loads((source / "runtime-parts.json").read_text())
    manifest = json.loads((source / "manifest.json").read_text())
    for record in pieces["parts"]:
        name = record["file"]
        if Path(name).name != name or "\\" in name or ":" in name:
            raise ValueError("invalid part name")
        part = source / name
        if part.stat().st_size != record["bytes"] or sha(part) != record["sha256"]:
            raise ValueError("part integrity mismatch")
    destination.mkdir(parents=True)
    for name in manifest:
        if Path(name).name != name or "\\" in name or ":" in name:
            raise ValueError("invalid manifest name")
        if name != "runtime-traces.jsonl.gz":
            shutil.copyfile(source / name, destination / name)
    raw = destination / "runtime-traces.jsonl.gz"
    with raw.open("xb") as output:
        for record in pieces["parts"]:
            with (source / record["file"]).open("rb") as stream:
                shutil.copyfileobj(stream, output)
    if raw.stat().st_size != pieces["bytes"] or sha(raw) != pieces["sha256"]:
        raise ValueError("reassembled runtime mismatch")
    for name, record in manifest.items():
        path = destination / name
        if path.stat().st_size != record["bytes"] or sha(path) != record["sha256"]:
            raise ValueError("original artifact mismatch: " + name)
    shutil.copyfile(source / "manifest.json", destination / "manifest.json")
    shutil.copytree(source / "perception-matrix", destination / "perception-matrix")
    print(json.dumps({"status": "PASS", "original_manifest_files": len(manifest),
                      "runtime_sha256": sha(raw), "destination": str(destination)}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    materialize(parser.parse_args().destination)
