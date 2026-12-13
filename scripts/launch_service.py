"""Start the installed product in a separate process, without shell interpolation."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True)
    parser.add_argument("--port", type=int, default=18880)
    parser.add_argument("--proxy-port", type=int, default=18881)
    parser.add_argument("--backend", action="append", default=[])
    parser.add_argument("--watch", action="append", default=[])
    parser.add_argument("--analyze-every", type=float, default=0)
    parser.add_argument("--no-model", action="store_true")
    args = parser.parse_args()
    root = Path(args.state).resolve()
    if not (root / "config.json").is_file():
        parser.error("Initialize the state first with python -m ai_observatory --state PATH init")
    command = [sys.executable, "-B", "-m", "ai_observatory", "--state", str(root), "serve",
               "--port", str(args.port), "--proxy-port", str(args.proxy_port),
               "--analyze-every", str(args.analyze_every)]
    for backend in args.backend:
        command.extend(["--backend", backend])
    for source in args.watch:
        command.extend(["--watch", str(Path(source).resolve())])
    if args.no_model:
        command.append("--no-model")
    kwargs = {"stdin": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    # Local state and logs are excluded from source publication.
    with (root / "service.stdout.log").open("ab") as stdout, (root / "service.stderr.log").open("ab") as stderr:
        child = subprocess.Popen(command, stdout=stdout, stderr=stderr, **kwargs)
    ready = root / "service.json"
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if child.poll() is not None:
            print(json.dumps({"status": "start_failed", "exit_code": child.returncode,
                              "diagnostic_file": str(root / "service.stderr.log")}))
            return 1
        if ready.is_file():
            try:
                value = json.loads(ready.read_text(encoding="utf-8"))
                if value.get("pid") == child.pid and value.get("status") == "ready":
                    print(json.dumps(value)); return 0
            except (OSError, ValueError):
                pass
        time.sleep(0.1)
    print(json.dumps({"status": "start_not_confirmed", "pid": child.pid,
                      "instruction": "Inspect local state/logs; do not start a duplicate instance."}))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
