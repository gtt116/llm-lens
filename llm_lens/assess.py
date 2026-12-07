"""Assessment: turn rule results into a single likely bottleneck (decision tree)."""

from __future__ import annotations

from .models import Assessment, Bottleneck, Check, Confidence, Health

NARRATIVE = {
    Bottleneck.QUEUE_SATURATION: (
        "Requests are arriving faster than the server can process them; the queue is growing "
        "and adding latency to every incoming request.",
        ["Add replicas or raise concurrency limits",
         "Review autoscaling thresholds",
         "Shed or slow the incoming request rate if this is unexpected"],
    ),
    Bottleneck.KV_CACHE_SATURATION: (
        "Requests are likely waiting because the server has limited KV cache headroom, often "
        "caused by high concurrency or long-context requests.",
        ["Check max_num_seqs and max_num_batched_tokens",
         "Route long-context traffic separately",
         "Add capacity or reduce concurrency if this happens during expected traffic"],
    ),
    Bottleneck.LONG_PREFILL: (
        "High time to first token with normal decode latency and no queue suggests long input "
        "prompts are dominating prefill time.",
        ["Enable or tune chunked prefill (--enable-chunked-prefill)",
         "Reduce max prompt length or filter very long requests",
         "Separate long-context traffic onto dedicated instances"],
    ),
    Bottleneck.DECODE_BOTTLENECK: (
        "Each output token is taking too long to generate, pointing at GPU decode saturation "
        "or memory-bandwidth pressure rather than queueing.",
        ["Check GPU utilization and memory bandwidth",
         "Reduce batch size or parallelism overhead",
         "Consider a faster GPU or more replicas"],
    ),
    Bottleneck.REPLICA_IMBALANCE: (
        "Load is unevenly distributed across replicas, overloading some while others sit idle.",
        ["Check load-balancer routing and session-affinity settings",
         "Verify readiness probes — an unready replica receives no traffic",
         "Compare per-replica latency and restart any unhealthy replica"],
    ),
    Bottleneck.ERROR_ISSUE: (
        "The server is returning errors or aborting requests, which may indicate a crash, "
        "OOM, or invalid request handling.",
        ["Check the vLLM server logs for crash or OOM messages",
         "Verify model configuration and input validation",
         "Watch the error rate after restarting the server"],
    ),
    Bottleneck.IDLE: (
        "The server appears idle with no active traffic, so throughput and latency warnings "
        "are suppressed.",
        ["Generate representative load and re-run the diagnosis",
         "Confirm the target endpoint is actually receiving traffic"],
    ),
    Bottleneck.NO_CLEAR: ("No single bottleneck clearly dominates this run.", []),
}


def health_of(checks: list[Check]) -> Health:
    fired = [c.finding for c in checks if c.finding]
    if any(f.severity.value == "critical" for f in fired):
        return Health.CRITICAL
    if fired:
        return Health.WARNING
    return Health.OK


def _confidence_for(fired: dict[str, Check], support: list[str]) -> Confidence:
    primary = support[0] if support else ""
    base = fired[primary].finding.confidence if primary in fired else Confidence.LOW
    corroborating = sum(1 for rule in support if rule in fired)
    if corroborating >= 3:
        return Confidence.HIGH
    if corroborating >= 2:
        return Confidence.HIGH if base is Confidence.HIGH else Confidence.MEDIUM
    return base


def assess(checks: list[Check], health: Health, running, waiting) -> Assessment:
    fired = {c.rule: c for c in checks if c.finding}

    def has(*ids: str) -> bool:
        return any(i in fired for i in ids)

    if health is Health.OK:
        if running == 0 and waiting == 0:
            kind = Bottleneck.IDLE
            conf = Confidence.HIGH
        else:
            kind = Bottleneck.NO_CLEAR
            conf = Confidence.LOW
        support: list[str] = []
    elif has("error_rate"):
        kind, support = Bottleneck.ERROR_ISSUE, ["error_rate"]
        conf = _confidence_for(fired, support)
    elif has("replica_imbalance") and not has("kv_cache_pressure") and not has("queue_pressure"):
        kind, support = Bottleneck.REPLICA_IMBALANCE, ["replica_imbalance"]
        conf = _confidence_for(fired, support)
    elif has("kv_cache_pressure"):
        kind = Bottleneck.KV_CACHE_SATURATION
        support = ["kv_cache_pressure", "queue_pressure", "ttft_bottleneck"]
        conf = _confidence_for(fired, support)
    elif has("queue_pressure", "queue_latency"):
        kind = Bottleneck.QUEUE_SATURATION
        support = ["queue_pressure", "queue_latency"]
        conf = _confidence_for(fired, support)
    elif has("ttft_bottleneck") and not has("tpot_bottleneck"):
        if (waiting or 0) > 0:
            kind, support = Bottleneck.QUEUE_SATURATION, ["ttft_bottleneck", "queue_pressure"]
        else:
            kind, support = Bottleneck.LONG_PREFILL, ["ttft_bottleneck"]
        conf = _confidence_for(fired, support)
    elif has("tpot_bottleneck"):
        kind, support = Bottleneck.DECODE_BOTTLENECK, ["tpot_bottleneck", "low_throughput"]
        conf = _confidence_for(fired, support)
    else:
        kind, support = Bottleneck.NO_CLEAR, []
        conf = Confidence.LOW

    interpretation, actions = NARRATIVE[kind]
    return Assessment(kind, conf, support, interpretation, list(actions))
