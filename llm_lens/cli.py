"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import random
import sys
import time

from . import __version__
from .assess import assess, health_of
from .config import load_config
from .history import get_run, list_runs, save
from .models import Diagnosis
from .providers import collect, collect_targets
from .render import to_dict, to_json, to_text
from .rules import run_all


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="llm-lens", description="Diagnose vLLM serving bottlenecks from live metrics."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    diag = sub.add_parser("diagnose", help="diagnose a vLLM /metrics or Prometheus endpoint")
    diag.add_argument("url", nargs="?", help="vLLM /metrics URL or Prometheus base URL")
    diag.add_argument("-T", "--targets", help="comma-separated /metrics URLs (one per replica, scrape mode)")
    diag.add_argument("-s", "--since", default="now", help="Prometheus window, e.g. 30m (now = 5m)")
    diag.add_argument("-m", "--model", help="filter by model_name label")
    diag.add_argument("-o", "--output", choices=("text", "json"), default="text")
    diag.add_argument("--save", action="store_true", help="persist run to local history")
    diag.add_argument("-w", "--watch", action="store_true", help="refresh continuously")
    diag.add_argument("-i", "--interval", type=float, default=5.0, help="watch interval seconds")
    diag.add_argument("-t", "--timeout", type=float, default=10.0, help="HTTP timeout seconds")
    diag.add_argument("-c", "--config", help="path to llm-lens.toml")

    hist = sub.add_parser("history", help="inspect saved diagnosis runs")
    hsub = hist.add_subparsers(dest="history_command", required=True)
    hlist = hsub.add_parser("list", help="list saved runs")
    hlist.add_argument("-n", "--limit", type=int, default=20)
    hshow = hsub.add_parser("show", help="show a saved run as JSON")
    hshow.add_argument("run_id")
    return parser


def _diagnose_once(args, cfg) -> Diagnosis:
    if args.targets:
        urls = [u.strip() for u in args.targets.split(",") if u.strip()]
        snapshot = collect_targets(urls, args.model, args.timeout)
    else:
        snapshot = collect(args.url, args.since, args.model, args.timeout)
    checks = run_all(snapshot, cfg)
    health = health_of(checks)
    assessment = assess(checks, health, snapshot.running, snapshot.waiting)
    return Diagnosis(args.url, snapshot.mode, args.since, health, checks, assessment, snapshot)


def _emit(diag: Diagnosis, output: str) -> str:
    return to_json(diag) if output == "json" else to_text(diag)


def _state_key(diag: Diagnosis) -> tuple:
    return (diag.health.value, tuple(sorted(c.rule for c in diag.checks if c.finding)))


def _run_diagnose(args) -> int:
    cfg = load_config(args.config)

    if not args.watch:
        diag = _diagnose_once(args, cfg)
        print(_emit(diag, args.output))
        if args.save:
            print(f"saved: {save(to_dict(diag))}", file=sys.stderr)
        return 0

    previous = None
    try:
        while True:
            diag = _diagnose_once(args, cfg)
            print(_emit(diag, args.output), flush=True)
            key = _state_key(diag)
            if args.save and key != previous:
                save(to_dict(diag))
            previous = key
            time.sleep(max(0.1, args.interval * random.uniform(0.8, 1.2)))
    except KeyboardInterrupt:
        return 0
    except Exception as exc:  # noqa: BLE001 - keep watch resilient
        print(f"llm-lens: {exc}", file=sys.stderr)
        return 2


def _run_history(args) -> int:
    if args.history_command == "list":
        rows = list_runs(args.limit)
        if not rows:
            print("no saved runs")
            return 0
        for row in rows:
            print(f"{row['id']}  {row['saved_at']}  {row['health']:<8} {row['mode']:<10} {row['target']}")
        return 0
    report = get_run(args.run_id)
    if report is None:
        print(f"llm-lens: run {args.run_id} not found", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "diagnose" and not args.url and not args.targets:
        print("llm-lens: provide a URL or --targets", file=sys.stderr)
        return 2
    try:
        if args.command == "diagnose":
            return _run_diagnose(args)
        return _run_history(args)
    except Exception as exc:  # noqa: BLE001
        print(f"llm-lens: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
