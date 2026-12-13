"""Operator commands; model calls and mutations are explicit."""
from __future__ import annotations

import argparse
from contextlib import closing
import datetime as dt
import json
import os
from pathlib import Path
import signal
import sqlite3
import sys
import threading
import time
import urllib.request

from . import __version__
from .adapters import FileIngestor, _strict_json
from .api import APIServer
from .config import DEFAULT_MODEL_URL, atomic_json, enroll_producer, init_state
from .locking import StateLock
from .proxy import MarkerProxy
from .runtime import Runtime


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), flush=True)


def _read_json(path):
    p = Path(path)
    if p.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("JSON input exceeds 8 MiB")
    return _strict_json(p.read_text(encoding="utf-8"))


def _filters(args):
    names = {"actor": "actor_id", "session": "session_id", "trace": "trace_id", "component": "component_id"}
    return {field: getattr(args, flag) for flag, field in names.items() if getattr(args, flag, None)} or None


def _api_call(state, path, body=None):
    root = Path(state).resolve()
    service = _read_json(root / "service.json")
    if service.get("status") != "ready":
        raise ValueError("No ready service is registered")
    url = service["api"]["url"]
    # The ready file is local state, nevertheless refuse to send a token elsewhere.
    from urllib.parse import urlsplit
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"} or parsed.username:
        raise ValueError("Registered endpoint must be loopback")
    token = (root / "api-token.txt").read_text(encoding="utf-8").strip()
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url + path, data=data, headers={
        "Authorization": "Bearer " + token, "Content-Type": "application/json"})
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(request, timeout=120) as response:
        return _strict_json(response.read(16 * 1024 * 1024 + 1).decode())


def _serve(args):
    stop = threading.Event()
    root = Path(args.state).resolve()
    with StateLock(root / "service.lock"):
        runtime = Runtime(root, model_enabled=not args.no_model)
        api = APIServer(runtime, host="127.0.0.1", port=args.port, stop_event=stop)
        proxy = None
        workers = []
        current = {"status": "starting", "pid": os.getpid(), "version": __version__,
                   "started_utc": dt.datetime.now(dt.timezone.utc).isoformat()}
        ready_path = root / "service.json"
        try:
            if args.backend:
                producer = runtime.trusted_producers["load-balancer"]
                proxy = MarkerProxy(args.backend, bytes.fromhex(producer["key_hex"]), runtime.store.append,
                                    port=args.proxy_port, producer_id="load-balancer", policy=args.policy,
                                    timeout=args.proxy_timeout)
                current["proxy"] = proxy.start()
            current["api"] = api.start()
            if args.analyze_every and args.analyze_every < 10:
                raise ValueError("Automatic analysis interval must be zero or at least 10 seconds")

            def watched(path):
                try:
                    ingestor = FileIngestor(runtime.store, root, path, source=Path(path).name, format=args.format)
                    while not stop.is_set():
                        receipt = ingestor.poll(max_records=1000)
                        with runtime.health_lock:
                            runtime.health["watchers"][ingestor.path_id] = receipt
                        stop.wait(1.0)
                except Exception as error:
                    with runtime.health_lock:
                        runtime.health["last_background_error"] = {"subsystem": "file_watcher", "error": type(error).__name__}

            for path in args.watch:
                thread = threading.Thread(target=watched, args=(path,), daemon=True)
                thread.start(); workers.append(thread)

            def automatic_analysis():
                while not stop.wait(args.analyze_every):
                    try:
                        runtime.analyze_next_batch()
                    except Exception as error:
                        with runtime.health_lock:
                            runtime.health["last_background_error"] = {"subsystem": "automatic_analysis", "error": type(error).__name__}

            if args.analyze_every:
                thread = threading.Thread(target=automatic_analysis, daemon=True)
                thread.start(); workers.append(thread)
            current.update(status="ready", watch_sources=len(args.watch), analyze_every_seconds=args.analyze_every)
            atomic_json(ready_path, current)
            emit(current)
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: stop.set())
            while not stop.wait(1.0):
                pass
        finally:
            stop.set()
            if proxy:
                proxy.stop()
            api.stop()
            for worker in workers:
                worker.join(125)
            runtime.close()
            current.update(status="stopped", stopped_utc=dt.datetime.now(dt.timezone.utc).isoformat())
            atomic_json(ready_path, current)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description="AI Observability Cyclometer — local defensive observability")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--state", default=".runtime", help="Private state directory (default .runtime)")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Create independent local keys, token and configuration")
    init.add_argument("--model-url", default=DEFAULT_MODEL_URL)
    init.add_argument("--model")
    init.add_argument("--calls-per-hour", type=int, default=60)
    producer = commands.add_parser("producer", help="Explicitly enroll a trusted log producer")
    producer.add_argument("name"); producer.add_argument("--kind", required=True, choices=["ai", "automation", "human", "observer", "unknown"])
    producer.add_argument("--component", required=True)
    ingest = commands.add_parser("ingest", help="Import completed JSONL/text records with persistent cursor")
    ingest.add_argument("path"); ingest.add_argument("--source", default="file")
    ingest.add_argument("--format", choices=["auto", "jsonl", "text"], default="auto")
    ingest.add_argument("--mapping"); ingest.add_argument("--max-records", type=int, default=100000)
    analyze = commands.add_parser("analyze", help="Create and persist a cited case")
    analyze.add_argument("--limit", type=int, default=20)
    analyze.add_argument("--rounds", type=int, default=2)
    analyze.add_argument("--observation-budget", type=int, default=500)
    analyze.add_argument("--no-model", action="store_true")
    analyze.add_argument("--perception-mode", choices=["predictive_context", "full_model_context"], default="predictive_context")
    analyze.add_argument("--after-seq", type=int, default=0, help="Start the initial window after this sequence; additional historical context remains bounded")
    events = commands.add_parser("events", help="Read one bounded evidence page")
    events.add_argument("--limit", type=int, default=200); events.add_argument("--after-seq", type=int, default=0)
    for sub in (analyze, events):
        for field in ("actor", "session", "trace", "component"):
            sub.add_argument("--" + field)
    cases = commands.add_parser("cases"); cases.add_argument("--case"); cases.add_argument("--limit", type=int, default=50)
    sbom = commands.add_parser("sbom", help="Import declared component/dependency context"); sbom.add_argument("path")
    verify = commands.add_parser("verify"); verify.add_argument("--checkpoint")
    checkpoint = commands.add_parser("checkpoint"); checkpoint.add_argument("--output", required=True)
    export = commands.add_parser("export", help="Stream an immutable event snapshot to JSONL")
    export.add_argument("--output", required=True); export.add_argument("--after-seq", type=int, default=0)
    backup = commands.add_parser("backup", help="Consistent SQLite backup; keys remain separately protected")
    backup.add_argument("--output", required=True)
    commands.add_parser("status"); commands.add_parser("stop")
    serve = commands.add_parser("serve", help="Run the authenticated dashboard/API and optional marker proxy")
    serve.add_argument("--port", type=int, default=18880)
    serve.add_argument("--backend", action="append", default=[])
    serve.add_argument("--proxy-port", type=int, default=18881)
    serve.add_argument("--proxy-timeout", type=float, default=10)
    serve.add_argument("--policy", choices=["round_robin", "trace_hash"], default="round_robin")
    serve.add_argument("--watch", action="append", default=[])
    serve.add_argument("--format", choices=["auto", "jsonl", "text"], default="auto")
    serve.add_argument("--analyze-every", type=float, default=0)
    serve.add_argument("--no-model", action="store_true")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command == "init":
            emit(init_state(args.state, model_url=args.model_url, model=args.model, calls_per_hour=args.calls_per_hour)); return 0
        if args.command == "producer":
            with StateLock(Path(args.state) / "producers.lock"):
                emit(enroll_producer(args.state, args.name, args.kind, args.component))
            return 0
        if args.command == "serve":
            return _serve(args)
        if args.command == "stop":
            emit(_api_call(args.state, "/api/shutdown", {})); return 0
        if args.command == "status":
            try:
                emit(_api_call(args.state, "/api/status")); return 0
            except (OSError, ValueError, KeyError):
                pass
        runtime = Runtime(args.state, model_enabled=args.command == "analyze" and not args.no_model)
        try:
            store = runtime.store
            if args.command == "ingest":
                adapter = FileIngestor(store, runtime.root, args.path, source=args.source,
                    format=args.format, mapping=_read_json(args.mapping) if args.mapping else None)
                result = adapter.poll(final=True, max_records=args.max_records)
                emit(result); return 1 if result["rejected"] else 0
            if args.command == "analyze":
                result = runtime.analyze(filters=_filters(args), limit=args.limit, max_rounds=args.rounds,
                                         observation_budget=args.observation_budget, perception_mode=args.perception_mode,
                                         initial_after_seq=args.after_seq)
                emit(result); return 2 if result.get("degraded") and not args.no_model else 0
            if args.command == "events":
                emit(store.query(_filters(args), limit=args.limit, after_seq=args.after_seq))
            elif args.command == "cases":
                emit(store.get_case(args.case) if args.case else store.cases(limit=args.limit))
            elif args.command == "sbom":
                emit(store.import_sbom(_read_json(args.path)))
            elif args.command == "verify":
                result = store.verify_chain(_read_json(args.checkpoint) if args.checkpoint else None)
                emit(result); return 0 if result.get("verified") else 1
            elif args.command == "checkpoint":
                with Path(args.output).open("x", encoding="utf-8") as stream:
                    json.dump(store.checkpoint(), stream, ensure_ascii=False, indent=2); stream.write("\n")
                emit({"status": "checkpoint_written", "output": str(Path(args.output).resolve())})
            elif args.command == "export":
                ceiling = store.checkpoint()["last_seq"]; after = args.after_seq; count = 0
                with Path(args.output).open("x", encoding="utf-8", newline="\n") as stream:
                    while after < ceiling:
                        rows = [row for row in store.query(limit=200, after_seq=after) if row["_seq"] <= ceiling]
                        if not rows:
                            break
                        for row in rows:
                            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                        count += len(rows); after = rows[-1]["_seq"]
                emit({"status": "exported", "events": count, "snapshot_last_seq": ceiling, "output": str(Path(args.output).resolve())})
            elif args.command == "backup":
                destination = Path(args.output).resolve()
                with destination.open("xb"):
                    pass
                with closing(sqlite3.connect((runtime.root / "events.sqlite3").as_uri() + "?mode=ro", uri=True)) as source:
                    with closing(sqlite3.connect(destination)) as target:
                        source.backup(target)
                emit({"status": "database_backup_written", "output": str(destination), "keys_included": False})
            elif args.command == "status":
                emit({"view": "offline_inspection", **runtime.status()})
            return 0
        finally:
            runtime.close()
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, sqlite3.Error) as error:
        emit({"status": "failed", "error_type": type(error).__name__, "message": str(error)[:300]})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
