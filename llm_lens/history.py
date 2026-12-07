"""Local SQLite history (single-process, low-frequency writes)."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path


def _db_path() -> Path:
    override = os.environ.get("LLM_LENS_DB")
    if override:
        return Path(override)
    return Path.home() / ".local" / "share" / "llm-lens" / "history.db"


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS runs (
               id TEXT PRIMARY KEY,
               saved_at TEXT NOT NULL,
               health TEXT NOT NULL,
               mode TEXT NOT NULL,
               target TEXT NOT NULL,
               report TEXT NOT NULL
           )"""
    )
    return conn


def save(report: dict) -> str:
    run_id = uuid.uuid4().hex[:12]
    with _connect() as conn:
        conn.execute(
            "INSERT INTO runs (id, saved_at, health, mode, target, report) VALUES (?,?,?,?,?,?)",
            (
                run_id,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                report.get("health", "unknown"),
                report.get("mode", "unknown"),
                report.get("target", ""),
                json.dumps(report, ensure_ascii=False),
            ),
        )
    return run_id


def list_runs(limit: int = 50) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, saved_at, health, mode, target FROM runs ORDER BY saved_at DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {"id": r[0], "saved_at": r[1], "health": r[2], "mode": r[3], "target": r[4]}
        for r in rows
    ]


def get_run(run_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT report FROM runs WHERE id = ?", (run_id,)).fetchone()
    return json.loads(row[0]) if row else None
