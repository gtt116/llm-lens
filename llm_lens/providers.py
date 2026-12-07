"""Snapshot providers: direct /metrics scrape and Prometheus query API."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Optional

from . import scrape
from .models import Snapshot

REPLICA_LABELS = (
    "pod", "pod_name", "kubernetes_pod_name", "instance",
    "host", "hostname", "server", "endpoint", "replica",
)


def _model_ok(labels: dict[str, str], model: Optional[str]) -> bool:
    return model is None or labels.get("model_name") == model


def _matches(labels: dict[str, str], match: Optional[dict[str, str]]) -> bool:
    return not match or all(labels.get(k) == v for k, v in match.items())


# ---------------------------------------------------------------------------
# Direct scrape
# ---------------------------------------------------------------------------

def snapshot_from_text(text: str, model: Optional[str]) -> Snapshot:
    samples = scrape.parse_text(text)
    return _snapshot_from_samples(samples, model)


def _snapshot_from_samples(samples: list[scrape.Sample], model: Optional[str]) -> Snapshot:
    def pick(name: str, match: Optional[dict[str, str]] = None) -> list[scrape.Sample]:
        return [
            s for s in samples
            if s.name == name and _model_ok(s.labels, model) and _matches(s.labels, match)
        ]

    def total(name: str, match: Optional[dict[str, str]] = None) -> Optional[float]:
        found = pick(name, match)
        return sum(s.value for s in found) if found else None

    def maximum(name: str) -> Optional[float]:
        found = pick(name)
        return max(s.value for s in found) if found else None

    def quantile(name: str, q: float) -> Optional[float]:
        buckets: dict[float, float] = {}
        for s in pick(name + "_bucket"):
            le = s.labels.get("le")
            if le is None:
                continue
            buckets[float(le)] = buckets.get(float(le), 0.0) + s.value
        return scrape.histogram_quantile(q, sorted(buckets.items()))

    def series(name: str) -> list[tuple[dict[str, str], float]]:
        return [(dict(s.labels), s.value) for s in pick(name)]

    return Snapshot(
        mode="scrape",
        running=total("vllm:num_requests_running"),
        waiting=total("vllm:num_requests_waiting"),
        kv_cache=maximum("vllm:kv_cache_usage_perc"),
        prompt_tps=total("vllm:prompt_tokens_per_second"),
        gen_tps=total("vllm:generation_tokens_per_second"),
        success_total=total("vllm:request_success_total", {"finished_reason": "stop"}),
        error_total=total("vllm:request_success_total", {"finished_reason": "error"}),
        abort_total=total("vllm:request_success_total", {"finished_reason": "abort"}),
        preemptions=total("vllm:num_preemptions_total"),
        prefix_hits=total("vllm:prefix_cache_hits_total"),
        prefix_queries=total("vllm:prefix_cache_queries_total"),
        ttft_p95=quantile("vllm:time_to_first_token_seconds", 0.95),
        tpot_p95=quantile("vllm:request_time_per_output_token_seconds", 0.95),
        queue_p95=quantile("vllm:request_queue_time_seconds", 0.95),
        running_series=series("vllm:num_requests_running"),
        waiting_series=series("vllm:num_requests_waiting"),
        cache_series=series("vllm:kv_cache_usage_perc"),
    )


# ---------------------------------------------------------------------------
# Prometheus query API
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
    return Snapshot(
        mode="prometheus",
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
    """Auto-detect the endpoint: /metrics path => scrape, otherwise Prometheus."""
    if url.rstrip("/").endswith("/metrics"):
        return snapshot_from_text(scrape.fetch(url, timeout), model)
    try:
        return snapshot_from_prometheus(url, timeout, since, model)
    except Exception:
        return snapshot_from_text(scrape.fetch(url, timeout), model)
