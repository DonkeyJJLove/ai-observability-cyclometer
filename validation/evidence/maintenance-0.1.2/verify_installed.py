import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import subprocess
import sys
import time
import unittest
import ai_observatory

source, evidence = Path(sys.argv[1]), Path(sys.argv[2])
expected_commit = "7da26e6748d3ec26373978833d8dd06a0556874f"
expected_tree = "14085b0453ba5336ee20c73e6d8f5ba3db0f8bbc"
head = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
tree = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD^{tree}"], text=True).strip()
assert head == expected_commit, (head, expected_commit)
assert tree == expected_tree, (tree, expected_tree)
assert ai_observatory.__version__ == importlib.metadata.version("ai-observability-cyclometer") == "0.1.2"
installed = Path(ai_observatory.__file__).parent
assert "venv-maintenance-0.1.2" in str(installed), str(installed)
files = []
for p in sorted((source / "ai_observatory").rglob("*")):
    if p.is_file() and p.suffix in {".py", ".html", ".js", ".css"}:
        rel = p.relative_to(source / "ai_observatory")
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        assert digest == hashlib.sha256((installed / rel).read_bytes()).hexdigest(), str(rel)
        files.append({"path": rel.as_posix(), "sha256": digest})
cli = subprocess.check_output([sys.executable, "-I", "-B", "-m", "ai_observatory", "--version"], text=True).strip()
assert cli == "0.1.2", cli
suite = unittest.defaultTestLoader.discover(str(source / "tests"))
started = time.perf_counter()
with (evidence / "native-unit-tests.txt").open("w", encoding="utf-8", newline="\n") as log:
    log.write("Installed package tests with Python isolation (-I), source commit " + head + "\n")
    log.write("Python " + sys.version + "\n\n")
    result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
seconds = time.perf_counter() - started
wheel = next((evidence / "dist").glob("ai_observability_cyclometer-0.1.2-*.whl"))
receipt = {
    "schema_version": 1,
    "status": "PASS" if result.wasSuccessful() and result.testsRun == 108 else "FAIL",
    "version": "0.1.2", "source_commit": head, "source_tree": tree,
    "host": "MOON", "platform": platform.platform(), "python": sys.version,
    "cli_version": cli, "package_metadata_version": importlib.metadata.version("ai-observability-cyclometer"),
    "installed_files_match_source": True, "installed_files": files,
    "tests": {"run": result.testsRun, "passed": result.testsRun-len(result.failures)-len(result.errors)-len(result.skipped),
              "failed": len(result.failures), "errors": len(result.errors), "skipped": len(result.skipped),
              "skip_reasons": [reason for _, reason in result.skipped], "seconds": seconds},
    "test_import_scope": "installed package in isolated Python; test modules from pinned repository source",
    "native_log_sha256": hashlib.sha256((evidence / "native-unit-tests.txt").read_bytes()).hexdigest(),
    "wheel": {"filename": wheel.name, "sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(), "bytes": wheel.stat().st_size},
    "new_model_qualification": "NOT_RUN", "new_real_model_calls": 0,
    "deployment_scope": "installed side by side and verified; no persistent application service started",
    "baseline_environment": "venv-v2 and source-v2r4 retained"
}
(evidence / "native-verification.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
print(json.dumps({k:v for k,v in receipt.items() if k != "installed_files"}, ensure_ascii=False))
if receipt["status"] != "PASS":
    sys.exit(1)
