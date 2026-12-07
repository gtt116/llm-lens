"""Tiny local cache of the previous raw scrape, used for window deltas.

One JSON file, keyed by target set. Single-process usage (CLI/watch), so no
locking is needed; writes are atomic via rename.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Optional

from .models import RawMetrics


def _path() -> Path:
    override = os.environ.get("LLM_LENS_STATE")
    if override:
        return Path(override)
    return Path.home() / ".local" / "share" / "llm-lens" / "snapshots.json"


def _read_all() -> dict:
    path = _path()
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def load(key: str) -> Optional[RawMetrics]:
    data = _read_all().get(key)
    if not data:
        return None
    return RawMetrics(
        ts=float(data.get("ts", 0.0)),
        gauges={k: float(v) for k, v in (data.get("gauges") or {}).items()},
        counters={k: float(v) for k, v in (data.get("counters") or {}).items()},
        buckets={k: [(float(le), float(c)) for le, c in v] for k, v in (data.get("buckets") or {}).items()},
    )


def save(key: str, raw: RawMetrics) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _read_all()
    data[key] = {
        "ts": raw.ts,
        "gauges": raw.gauges,
        "counters": raw.counters,
        "buckets": {k: [[le, c] for le, c in v] for k, v in raw.buckets.items()},
    }
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".snapshots-")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
