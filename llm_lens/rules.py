"""The 10 diagnostic rules (semantics aligned with vllm-doctor 0.10.0)."""

from __future__ import annotations

from typing import Optional

from .config import RulesCfg
from .models import Check, Confidence, Finding, Severity, Snapshot


def _ladder(signals: int) -> Confidence:
    if signals >= 3:
        return Confidence.HIGH
    if signals == 2:
        return Confidence.MEDIUM
    return Confidence.LOW


def _kv_cache(s: Snapshot, c: RulesCfg) -> Optional[Finding]:
    if s.kv_cache is None:
        return None
    thr = c.kv_cache_pressure.high_cache_usage
    if s.kv_cache < thr:
        return None
    conf = Confidence.HIGH if (s.waiting or 0) > 0 else Confidence.MEDIUM
    evidence = [f"kv_cache_usage_perc: {s.kv_cache:.1%} ≥ {thr:.0%}"]
    if (s.waiting or 0) > 0:
        evidence.append(f"num_requests_waiting: {s.waiting:g}")
    return Finding("kv_cache_pressure", "KV cache pressure", Severity.CRITICAL, conf, evidence)


def _preemption(s: Snapshot, c: RulesCfg) -> Optional[Finding]:
    if s.preemptions is None or s.preemptions <= 0:
        return None
    conf = (
        Confidence.HIGH
        if (s.kv_cache or 0) >= c.preemption_pressure.high_cache_usage
        else Confidence.MEDIUM
    )
    evidence = [f"num_preemptions_total: {s.preemptions:g} > 0"]
    if s.kv_cache is not None:
        evidence.append(f"kv_cache_usage_perc: {s.kv_cache:.1%}")
    return Finding("preemption_pressure", "Preemption pressure", Severity.WARNING, conf, evidence)


def _queue_pressure(s: Snapshot, c: RulesCfg) -> Optional[Finding]:
    if s.waiting is None or s.waiting <= c.queue_pressure.high_waiting:
        return None
    conf = (
        Confidence.HIGH
        if (s.running or 0) > c.queue_pressure.high_running
        else Confidence.LOW
    )
    evidence = [f"num_requests_waiting: {s.waiting:g} > {c.queue_pressure.high_waiting:g}"]
    if s.running is not None:
        evidence.append(f"num_requests_running: {s.running:g}")
    return Finding("queue_pressure", "Queue pressure", Severity.WARNING, conf, evidence)


def _queue_latency(s: Snapshot, c: RulesCfg) -> Optional[Finding]:
    if s.queue_p95 is None or s.queue_p95 < c.queue_latency.high_queue_time_p95:
        return None
    conf = Confidence.HIGH if (s.waiting or 0) > 0 else Confidence.LOW
    evidence = [
        f"request_queue_time p95: {s.queue_p95:.2f}s ≥ {c.queue_latency.high_queue_time_p95:.2f}s"
    ]
    if (s.waiting or 0) > 0:
        evidence.append(f"num_requests_waiting: {s.waiting:g}")
    return Finding("queue_latency", "High queue latency", Severity.WARNING, conf, evidence)


def _ttft(s: Snapshot, c: RulesCfg) -> Optional[Finding]:
    if s.ttft_p95 is None or s.ttft_p95 < c.ttft_bottleneck.high_ttft_p95:
        return None
    tpot_ok = s.tpot_p95 is not None and s.tpot_p95 < c.ttft_bottleneck.high_tpot_p95
    waiting = (s.waiting or 0) > 0
    conf = _ladder(1 + int(tpot_ok) + int(waiting))
    evidence = [f"time_to_first_token p95: {s.ttft_p95:.2f}s ≥ {c.ttft_bottleneck.high_ttft_p95:.2f}s"]
    if tpot_ok:
        evidence.append(f"tpot p95: {s.tpot_p95:.3f}s (normal)")
    if waiting:
        evidence.append(f"num_requests_waiting: {s.waiting:g}")
    return Finding("ttft_bottleneck", "High time to first token (TTFT)", Severity.WARNING, conf, evidence)


def _tpot(s: Snapshot, c: RulesCfg) -> Optional[Finding]:
    if s.tpot_p95 is None or s.tpot_p95 < c.tpot_bottleneck.high_tpot_p95:
        return None
    gen_low = s.gen_tps is not None and s.gen_tps < c.tpot_bottleneck.low_gen_tokens_per_sec
    ttft_ok = s.ttft_p95 is not None and s.ttft_p95 < 2.0
    conf = _ladder(1 + int(gen_low) + int(ttft_ok))
    evidence = [f"tpot p95: {s.tpot_p95:.3f}s ≥ {c.tpot_bottleneck.high_tpot_p95:.2f}s"]
    if gen_low:
        evidence.append(f"generation_tokens_per_second: {s.gen_tps:.1f} < {c.tpot_bottleneck.low_gen_tokens_per_sec:g}")
    if ttft_ok:
        evidence.append(f"ttft p95: {s.ttft_p95:.2f}s (normal)")
    return Finding("tpot_bottleneck", "High time per output token (TPOT)", Severity.WARNING, conf, evidence)


def _low_throughput(s: Snapshot, c: RulesCfg) -> Optional[Finding]:
    cfg = c.low_throughput
    if s.prompt_tps is None and s.gen_tps is None:
        return None
    prompt_low = s.prompt_tps is not None and s.prompt_tps < cfg.low_prompt_tps
    gen_low = s.gen_tps is not None and s.gen_tps < cfg.low_gen_tps
    if not (prompt_low or gen_low):
        return None
    waiting = s.waiting or 0.0
    if waiting > 0:  # queue is active: low throughput is expected, not a fault
        return None
    running = s.running or 0.0
    if running == 0 and waiting == 0:  # fully idle
        return None
    conf = Confidence.MEDIUM if ((prompt_low and gen_low) or running < cfg.low_running) else Confidence.LOW
    evidence = []
    if prompt_low:
        evidence.append(f"prompt_tokens_per_second: {s.prompt_tps:.1f} < {cfg.low_prompt_tps:g}")
    if gen_low:
        evidence.append(f"generation_tokens_per_second: {s.gen_tps:.1f} < {cfg.low_gen_tps:g}")
    evidence.append(f"num_requests_waiting: 0, num_requests_running: {running:g}")
    return Finding("low_throughput", "Low throughput", Severity.WARNING, conf, evidence)


def _error_rate(s: Snapshot, c: RulesCfg) -> Optional[Finding]:
    cfg = c.error_rate
    errors = s.error_total or 0.0
    aborts = s.abort_total or 0.0
    success = s.success_total
    if s.success_total is None or s.error_total is None or s.abort_total is None:
        return None
    if errors == 0 and aborts == 0:
        return None
    total = success + errors + aborts
    if total == 0:
        return None
    error_rate = errors / total
    abort_rate = aborts / total
    errors_high = error_rate >= cfg.high_error_rate
    aborts_high = abort_rate >= cfg.high_abort_rate
    if not errors_high and not aborts_high:
        return None
    conf = Confidence.HIGH if (errors_high and aborts_high) else Confidence.LOW
    severity = Severity.CRITICAL if errors_high else Severity.WARNING
    evidence = [f"error rate: {error_rate:.1%} (threshold {cfg.high_error_rate:.0%})",
                f"abort rate: {abort_rate:.1%} (threshold {cfg.high_abort_rate:.0%})"]
    return Finding("error_rate", "Elevated error rate", severity, conf, evidence)


def _prefix_cache(s: Snapshot, c: RulesCfg) -> Optional[Finding]:
    if s.prefix_hits is None or s.prefix_queries is None or s.prefix_queries <= 0:
        return None
    hit_rate = s.prefix_hits / s.prefix_queries
    if hit_rate >= c.prefix_cache_efficiency.min_hit_rate:
        return None
    conf = Confidence.HIGH if hit_rate < 0.20 else Confidence.MEDIUM
    return Finding(
        "prefix_cache_efficiency", "Low prefix cache hit rate", Severity.WARNING, conf,
        [f"prefix cache hit rate: {hit_rate:.1%} < {c.prefix_cache_efficiency.min_hit_rate:.0%}"],
    )


def _grouped(series: list[tuple[dict[str, str], float]]) -> dict[Optional[str], dict[str, float]]:
    """Group (labels, value) rows by model_name, then by replica label."""
    out: dict[Optional[str], dict[str, float]] = {}
    for labels, value in series:
        model = labels.get("model_name")
        replica = _replica_of(labels)
        if replica is None:
            continue
        out.setdefault(model, {})[replica] = value
    return out


def _replica_of(labels: dict[str, str]) -> Optional[str]:
    for key in ("pod", "pod_name", "kubernetes_pod_name", "instance",
                "host", "hostname", "server", "endpoint", "replica"):
        if key in labels:
            return f"{key}={labels[key]}"
    return None


def _replica_imbalance(s: Snapshot, c: RulesCfg) -> Optional[Finding]:
    cfg = c.replica_imbalance
    running_groups = _grouped(s.running_series)
    cache_groups = _grouped(s.cache_series)
    waiting_groups = _grouped(s.waiting_series)
    models = set(running_groups) | set(cache_groups) | set(waiting_groups)
    worst = 0
    evidence: list[str] = []
    for model in models:
        count = 0
        running = running_groups.get(model, {})
        if len(running) >= 2:
            hi, lo = max(running.values()), min(running.values())
            total = sum(running.values())
            if total >= cfg.min_total_running and ((lo > 0 and hi >= cfg.imbalance_factor * lo) or (lo == 0 and hi > 0)):
                count += 1
                evidence.append(
                    f"running spread: busiest {hi:g} vs least {lo:g} (≥{cfg.imbalance_factor:g}×, total {total:g})"
                )
        cache = cache_groups.get(model, {})
        if len(cache) >= 2:
            gap = max(cache.values()) - min(cache.values())
            if gap >= cfg.cache_gap:
                count += 1
                evidence.append(f"cache usage gap: {gap:.2f} ≥ {cfg.cache_gap:.2f}")
        waiting = waiting_groups.get(model, {})
        if len(waiting) >= 2:
            hi, lo = max(waiting.values()), min(waiting.values())
            if hi > 0 and lo == 0:
                count += 1
                evidence.append(f"waiting skew: {hi:g} queued on one replica, 0 on another")
        worst = max(worst, count)
    if worst == 0:
        return None
    conf = Confidence.HIGH if worst >= 3 else (Confidence.MEDIUM if worst == 2 else Confidence.LOW)
    return Finding("replica_imbalance", "Replica imbalance", Severity.WARNING, conf, evidence)


RULES = [
    ("kv_cache_pressure", _kv_cache),
    ("preemption_pressure", _preemption),
    ("queue_pressure", _queue_pressure),
    ("queue_latency", _queue_latency),
    ("ttft_bottleneck", _ttft),
    ("tpot_bottleneck", _tpot),
    ("low_throughput", _low_throughput),
    ("error_rate", _error_rate),
    ("prefix_cache_efficiency", _prefix_cache),
    ("replica_imbalance", _replica_imbalance),
]


def run_all(snapshot: Snapshot, cfg: RulesCfg) -> list[Check]:
    return [Check(rule_id, fn(snapshot, cfg)) for rule_id, fn in RULES]
