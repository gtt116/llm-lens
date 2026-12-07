"""Text and JSON rendering."""

from __future__ import annotations

import json
from typing import Any

from .models import Diagnosis

MARKS = {"critical": "✖", "warning": "⚠"}


def _fmt(value, spec: str) -> str:
    return "n/a" if value is None else format(value, spec)


def to_dict(diag: Diagnosis) -> dict[str, Any]:
    return {
        "target": diag.target,
        "mode": diag.mode,
        "since": diag.since,
        "window": diag.snapshot.window,
        "health": diag.health.value,
        "likely_bottleneck": {
            "kind": diag.assessment.kind.value,
            "confidence": diag.assessment.confidence.value,
            "support": diag.assessment.support,
            "interpretation": diag.assessment.interpretation,
            "actions": diag.assessment.actions,
        },
        "checks": [
            {
                "rule": c.rule,
                "fired": c.finding is not None,
                "severity": c.finding.severity.value if c.finding else None,
                "confidence": c.finding.confidence.value if c.finding else None,
                "title": c.finding.title if c.finding else None,
                "evidence": c.finding.evidence if c.finding else [],
            }
            for c in diag.checks
        ],
        "metrics": {
            "running": diag.snapshot.running,
            "waiting": diag.snapshot.waiting,
            "kv_cache_usage": diag.snapshot.kv_cache,
            "prompt_tps": diag.snapshot.prompt_tps,
            "gen_tps": diag.snapshot.gen_tps,
            "ttft_p95": diag.snapshot.ttft_p95,
            "tpot_p95": diag.snapshot.tpot_p95,
            "queue_p95": diag.snapshot.queue_p95,
            "preemptions": diag.snapshot.preemptions,
            "error_total": diag.snapshot.error_total,
            "abort_total": diag.snapshot.abort_total,
            "success_total": diag.snapshot.success_total,
            "prefix_hits": diag.snapshot.prefix_hits,
            "prefix_queries": diag.snapshot.prefix_queries,
        },
    }


def to_json(diag: Diagnosis) -> str:
    return json.dumps(to_dict(diag), indent=2, ensure_ascii=False)


def to_text(diag: Diagnosis) -> str:
    lines = [
        f"llm-lens · Health: {diag.health.value.upper()} · mode={diag.mode} · window={diag.snapshot.window or diag.since}",
        "─" * 72,
        "",
        f"Likely bottleneck: {diag.assessment.kind.value.replace('_', ' ')} "
        f"({diag.assessment.confidence.value} confidence)",
    ]
    if diag.assessment.interpretation:
        lines.append(f"  {diag.assessment.interpretation}")
    lines.append("")

    fired = [c.finding for c in diag.checks if c.finding]
    for finding in fired:
        mark = MARKS[finding.severity.value]
        lines.append(f"{mark} {finding.title}  {finding.evidence[0] if finding.evidence else ''}")
        for extra in finding.evidence[1:]:
            lines.append(f"    · {extra}")
    if fired:
        lines.append("")
        for action in diag.assessment.actions[:3]:
            lines.append(f"→ {action}")
        lines.append("")

    snap = diag.snapshot
    lines.append(
        "metrics: "
        f"running={_fmt(snap.running, '.0f')} waiting={_fmt(snap.waiting, '.0f')} "
        f"kv={_fmt(snap.kv_cache, '.0%')} ttft_p95={_fmt(snap.ttft_p95, '.2f')}s "
        f"tpot_p95={_fmt(snap.tpot_p95, '.3f')}s queue_p95={_fmt(snap.queue_p95, '.2f')}s"
    )
    lines.append(f"{len(diag.checks) - len(fired)} checks passed · {len(fired)} firing")
    if diag.mode == "scrape":
        lines.append("note: scrape mode uses cumulative counters (lifetime), not a --since window")
    return "\n".join(lines)
