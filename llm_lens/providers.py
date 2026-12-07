"""Snapshot providers: direct /metrics scrape (with local window deltas) and Prometheus.

Scrape mode no longer needs Prometheus: the previous raw snapshot is cached
locally, and counter/histogram windows are derived by differencing it.
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from typing import Optional

from . import scrape, state
from .models import RawMetrics, Snapshot

GAUGES = ("running", "waiting", "kv_cache", "prompt_tps", "gen_tps")
COUNTERS = (
    "success_stop", "success_error", "success_abort",
    "preemptions", "prefix_hits", "prefix_queries",
)
BUCKETS = ("ttft", "tpot", "queue")


def _model_ok(labels: dict[str, str], model: Optional[str]) -> bool:
    return model is None or labels.get("model_name") == model


# ---------------------------------------------------------------------------
# Raw scrape -> RawMetrics
# ---------------------------------------------------------------------------

def raw_from_samples(samples: list[scrape.Sample], model: Optional[str], replica: Optional[str] = None) -> RawMetrics:
    def pick(name: str) -> list[scrape.Sample]:
        return [s for s in samples if s.name == name and _model_ok(s.labels, model)]

    def total(name: str) -> Optional[float]:
        found = pick(name)
        return sum(s.value for s in found) if found else None

    def maximum(name: str) -> Optional[float]:
        found = pick(name)
        return max(s.value for s in found) if found else None

    def buckets(name: str) -> list[tuple[float, float]]:
        agg: dict[float, float] = {}
        for s in pick(name + "_bucket"):
            le = s.labels.get("le")
            if le is None:
                continue
            agg[float(le)] = agg.get(float(le), 0.0) + s.value
        return sorted(agg.items())

    gauges = {}
    for key, name, fn in (
        ("running", "vllm:num_requests_running", total),
        ("waiting", "vllm:num_requests_waiting", total),
        ("kv_cache", "vllm:kv_cache_usage_perc", maximum),
        ("prompt_tps", "vllm:prompt_tokens_per_second", total),
        ("gen_tps", "vllm:generation_tokens_per_second", total),
    ):
        value = fn(name)
        if value is not None:
            gauges[key] = value

    counters = {}
    for key, name, label in (
        ("success_stop", "vllm:request_success_total", "stop"),
        ("success_error", "vllm:request_success_total", "error"),
        ("success_abort", "vllm:request_success_total", "abort"),
    ):
        found = [s for s in pick(name) if s.labels.get("finished_reason") == label]
        if found:
            counters[key] = sum(s.value for s in found)
    for key, name in (
        ("preemptions", "vllm:num_preemptions_total"),
        ("prefix_hits", "vllm:prefix_cache_hits_total"),
        ("prefix_queries", "vllm:prefix_cache_queries_total"),
    ):
        value = total(name)
        if value is not None:
            counters[key] = value

    buckets_map = {}
    for key, name in (
        ("ttft", "vllm:time_to_first_token_seconds"),
        ("tpot", "vllm:request_time_per_output_token_seconds"),
        ("queue", "vllm:request_queue_time_seconds"),
    ):
        found = buckets(name)
        if found:
            buckets_map[key] = found

    series = []
    for key, name in (
        ("running", "vllm:num_requests_running"),
        ("waiting", "vllm:num_requests_waiting"),
        ("cache", "vllm:kv_cache_usage_perc"),
    ):
        for s in pick(name):
            labels = dict(s.labels)
            labels["__metric__"] = key
            if replica is not None and "replica" not in labels:
                labels["replica"] = replica
            series.append((labels, s.value))

    return RawMetrics(ts=time.time(), gauges=gauges, counters=counters, buckets=buckets_map, series=series)


def merge_raw(parts: list[RawMetrics]) -> RawMetrics:
    """Sum gauges/counters/buckets across targets; kv_cache takes the max."""
    merged = RawMetrics(ts=max((p.ts for p in parts), default=time.time()))
    for key in GAUGES:
        values = [p.gauges[key] for p in parts if key in p.gauges]
        if values:
            merged.gauges[key] = max(values) if key == "kv_cache" else sum(values)
    for key in COUNTERS:
        values = [p.counters[key] for p in parts if key in p.counters]
        if values:
            merged.counters[key] = sum(values)
    for key in BUCKETS:
        agg: dict[float, float] = {}
        present = False
        for p in parts:
            for le, count in p.buckets.get(key, []):
                agg[le] = agg.get(le, 0.0) + count
                present = True
        if present:
            merged.buckets[key] = sorted(agg.items())
    for p in parts:
        merged.series.extend(p.series)
    return merged


# ---------------------------------------------------------------------------
# RawMetrics -> Snapshot (window deltas)
# ---------------------------------------------------------------------------

def _delta(cur: Optional[float], prev: Optional[float]) -> Optional[float]:
    if cur is None:
        return None
    if prev is None or cur < prev:  # no baseline, or counter reset
        return cur
    return cur - prev


def _delta_buckets(cur: list[tuple[float, float]], prev: Optional[list[tuple[float, float]]]) -> list[tuple[float, float]]:
    if prev is None:
        return cur
    prev_map = dict(prev)
    out = []
    for le, count in cur:
        base = prev_map.get(le, 0.0)
        out.append((le, count - base if count >= base else count))
    return out


def snapshot_from_raw(cur: RawMetrics, prev: Optional[RawMetrics]) -> Snapshot:
    def c(key: str) -> Optional[float]:
        return _delta(cur.counters.get(key), prev.counters.get(key) if prev else None)

    def q(key: str, quantile: float) -> Optional[float]:
        merged = _delta_buckets(cur.buckets.get(key, []), prev.buckets.get(key) if prev else None)
        return scrape.histogram_quantile(quantile, merged)

    if prev is None or prev.ts <= 0:
        window = "lifetime (no baseline)"
    else:
        window = f"delta {max(0.0, cur.ts - prev.ts):.0f}s"

    g = cur.gauges
    return Snapshot(
        mode="scrape",
        window=window,
        running=g.get("running"),
        waiting=g.get("waiting"),
        kv_cache=g.get("kv_cache"),
        prompt_tps=g.get("prompt_tps"),
        gen_tps=g.get("gen_tps"),
        success_total=c("success_stop"),
        error_total=c("success_error"),
        abort_total=c("success_abort"),
        preemptions=c("preemptions"),
        prefix_hits=c("prefix_hits"),
        prefix_queries=c("prefix_queries"),
        ttft_p95=q("ttft", 0.95),
        tpot_p95=q("tpot", 0.95),
        queue_p95=q("queue", 0.95),
        running_series=list(cur.series),
        waiting_series=[],
        cache_series=[],
    )


def snapshot_from_text(text: str, model: Optional[str]) -> Snapshot:
    """One-shot scrape without a baseline (lifetime semantics)."""
    return snapshot_from_raw(raw_from_samples(scrape.parse_text(text), model), None)


# ---------------------------------------------------------------------------
# Prompt source
# ---------------------------------------------------------------------------

def collect_targets(urls: list[str], model: Optional[str], timeout: float) -> Snapshot:
    """Scrape one or more /metrics endpoints; window comes from the local cache."""
    parts = []
    for url in urls:
        text = scrape.fetch(url, timeout)
        parts.append(raw_from_samples(scrape.parse_text(text), model, replica=url))
    merged = merge_raw(parts)
    # tag series by metric so downstream rules can split them
    running, waiting, cache = [], [], []
    for labels, value in merged.series:
        kind = labels.pop("__metric__", "")
        if kind == "running":
            running.append((labels, value))
        elif kind == "waiting":
            waiting.append((labels, value))
        elif kind == "cache":
            cache.append((labels, value))
    key = "|".join(sorted(urls))
    prev = state.load(key)
    snap = snapshot_from_raw(merged, prev)
    snap.running_series, snap.waiting_series, snap.cache_series = running, waiting, cache
    state.save(key, merged)
    return snap


# ---------------------------------------------------------------------------
# Prometheus query API (kept as an optional source)
# ---------------------------------------------------------------------------

class PrometheusClient:
    def __init__(self, base_url: str, timeout: float, since: str, model: Optional[str]):
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.window = "5m" if since in ("now", "", None) else since
        self.model = model

    def _selector(self) -> str:
        if not self.model:
            return ""
        escaped = self.model.replace("\\", "\\\\").replace('"', '\\"')
        return f'{{model_name="{escaped}"}}'

    def _query(self, expr: str) -> list[tuple[dict[str, str], float]]:
        url = self.base + "/api/v1/query?" + urllib.parse.urlencode({"query": expr})
        with urllib.request.urlopen(url, timeout=self.timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if payload.get("status") != "success":
            raise RuntimeError(f"prometheus error: {payload.get('error', 'unknown')}")
        out = []
        for item in payload.get("data", {}).get("result", []):
            value = item.get("value")
            if not value:
                continue
            out.append((dict(item.get("metric") or {}), float(value[1])))
        return out

    def scalar(self, expr: str) -> Optional[float]:
        rows = self._query(expr)
        return rows[0][1] if rows else None

    def gauge(self, name: str, agg: str = "sum") -> Optional[float]:
        return self.scalar(f"{agg}({name}{self._selector()})")

    def increase(self, name: str, match: Optional[dict[str, str]] = None) -> Optional[float]:
        sel = self._selector()
        if match:
            inner = ",".join(f'{k}="{v}"' for k, v in match.items())
            sel = "{" + ",".join(x for x in (self._selector().strip("{}"), inner) if x) + "}"
        return self.scalar(f"sum(increase({name}{sel}[{self.window}]))")

    def quantile(self, name: str, q: float) -> Optional[float]:
        return self.scalar(
            f"histogram_quantile({q}, sum by (le) (rate({name}_bucket{self._selector()}[{self.window}])))"
        )

    def series(self, name: str) -> list[tuple[dict[str, str], float]]:
        return [(labels, v) for labels, v in self._query(f"{name}{self._selector()}")]


def snapshot_from_prometheus(url: str, timeout: float, since: str, model: Optional[str]) -> Snapshot:
    client = PrometheusClient(url, timeout, since, model)
    window = "5m" if since in ("now", "", None) else since
    return Snapshot(
        mode="prometheus",
        window=f"{window} (prometheus)",
        running=client.gauge("vllm:num_requests_running"),
        waiting=client.gauge("vllm:num_requests_waiting"),
        kv_cache=client.gauge("vllm:kv_cache_usage_perc", agg="max"),
        prompt_tps=client.gauge("vllm:prompt_tokens_per_second"),
        gen_tps=client.gauge("vllm:generation_tokens_per_second"),
        success_total=client.increase("vllm:request_success_total", {"finished_reason": "stop"}),
        error_total=client.increase("vllm:request_success_total", {"finished_reason": "error"}),
        abort_total=client.increase("vllm:request_success_total", {"finished_reason": "abort"}),
        preemptions=client.increase("vllm:num_preemptions_total"),
        prefix_hits=client.increase("vllm:prefix_cache_hits_total"),
        prefix_queries=client.increase("vllm:prefix_cache_queries_total"),
        ttft_p95=client.quantile("vllm:time_to_first_token_seconds", 0.95),
        tpot_p95=client.quantile("vllm:request_time_per_output_token_seconds", 0.95),
        queue_p95=client.quantile("vllm:request_queue_time_seconds", 0.95),
        running_series=client.series("vllm:num_requests_running"),
        waiting_series=client.series("vllm:num_requests_waiting"),
        cache_series=client.series("vllm:kv_cache_usage_perc"),
    )


def collect(url: str, since: str, model: Optional[str], timeout: float) -> Snapshot:
    """Auto-detect: /metrics path => scrape (with local window), else Prometheus."""
    if url.rstrip("/").endswith("/metrics"):
        return collect_targets([url], model, timeout)
    try:
        return snapshot_from_prometheus(url, timeout, since, model)
    except Exception:
        return collect_targets([url], model, timeout)
