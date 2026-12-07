"""Command-line entry point (scaffold)."""

from __future__ import annotations

import argparse
import sys

from . import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="llm-lens",
        description="Diagnose vLLM serving bottlenecks from live metrics.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    diag = sub.add_parser("diagnose", help="diagnose a vLLM /metrics or Prometheus endpoint")
    diag.add_argument("url", help="vLLM /metrics URL or Prometheus base URL")
    diag.add_argument("-s", "--since", default="now", help="time window, e.g. 30m (now = 5m)")
    diag.add_argument("-m", "--model", help="filter by model_name label")
    diag.add_argument("-o", "--output", choices=("text", "json"), default="text")
    diag.add_argument("--save", action="store_true", help="persist run to local history")
    diag.add_argument("-w", "--watch", action="store_true", help="refresh continuously")
    diag.add_argument("-i", "--interval", type=float, default=5.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "diagnose":
        print("llm-lens: diagnose is not implemented yet (v0.1.0 scaffold)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
