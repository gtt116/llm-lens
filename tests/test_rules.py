from llm_lens.config import RulesCfg
from llm_lens.models import Confidence, Severity, Snapshot
from llm_lens.rules import run_all


def fired(snapshot, rule):
    for check in run_all(snapshot, RulesCfg()):
        if check.rule == rule:
            return check.finding
    raise AssertionError(rule)


def test_kv_cache_confidence_ladder():
    f = fired(Snapshot(kv_cache=0.94, waiting=4), "kv_cache_pressure")
    assert f.severity is Severity.CRITICAL and f.confidence is Confidence.HIGH
    f = fired(Snapshot(kv_cache=0.94, waiting=0), "kv_cache_pressure")
    assert f.confidence is Confidence.MEDIUM
    assert fired(Snapshot(kv_cache=0.50), "kv_cache_pressure") is None


def test_preemption_confidence():
    assert fired(Snapshot(preemptions=3, kv_cache=0.85), "preemption_pressure").confidence is Confidence.HIGH
    assert fired(Snapshot(preemptions=3, kv_cache=0.40), "preemption_pressure").confidence is Confidence.MEDIUM
    assert fired(Snapshot(preemptions=0), "preemption_pressure") is None


def test_queue_pressure():
    assert fired(Snapshot(waiting=7, running=52), "queue_pressure").confidence is Confidence.HIGH
    assert fired(Snapshot(waiting=7, running=3), "queue_pressure").confidence is Confidence.LOW
    assert fired(Snapshot(waiting=5), "queue_pressure") is None  # strict >


def test_queue_latency():
    assert fired(Snapshot(queue_p95=1.2, waiting=5), "queue_latency").confidence is Confidence.HIGH
    assert fired(Snapshot(queue_p95=1.2, waiting=0), "queue_latency").confidence is Confidence.LOW
    assert fired(Snapshot(queue_p95=0.9), "queue_latency") is None


def test_ttft_ladder():
    f = fired(Snapshot(ttft_p95=3.2, tpot_p95=0.18, waiting=4), "ttft_bottleneck")
    assert f.confidence is Confidence.HIGH
    f = fired(Snapshot(ttft_p95=3.2, tpot_p95=0.18, waiting=0), "ttft_bottleneck")
    assert f.confidence is Confidence.MEDIUM
    f = fired(Snapshot(ttft_p95=3.2, tpot_p95=0.9, waiting=0), "ttft_bottleneck")
    assert f.confidence is Confidence.LOW


def test_tpot_ladder():
    f = fired(Snapshot(tpot_p95=0.35, gen_tps=40, ttft_p95=0.3), "tpot_bottleneck")
    assert f.confidence is Confidence.HIGH
    f = fired(Snapshot(tpot_p95=0.35, gen_tps=400, ttft_p95=0.3), "tpot_bottleneck")
    assert f.confidence is Confidence.MEDIUM
    assert fired(Snapshot(tpot_p95=0.1), "tpot_bottleneck") is None


def test_low_throughput_or_trigger_and_muting():
    # either low signal fires (OR), both low => Medium
    assert fired(Snapshot(prompt_tps=5, gen_tps=400, waiting=0, running=5), "low_throughput")
    assert fired(Snapshot(prompt_tps=8, gen_tps=42, waiting=0, running=5), "low_throughput").confidence is Confidence.MEDIUM
    # single low signal => Low
    assert fired(Snapshot(prompt_tps=5, gen_tps=400, waiting=0, running=50), "low_throughput").confidence is Confidence.LOW
    # queue active or fully idle => silent
    assert fired(Snapshot(prompt_tps=5, gen_tps=40, waiting=3, running=5), "low_throughput") is None
    assert fired(Snapshot(prompt_tps=0, gen_tps=0, waiting=0, running=0), "low_throughput") is None


def test_error_rate_severity_and_confidence():
    f = fired(Snapshot(success_total=90, error_total=5, abort_total=0), "error_rate")
    assert f.severity is Severity.CRITICAL and f.confidence is Confidence.LOW
    f = fired(Snapshot(success_total=80, error_total=5, abort_total=10), "error_rate")
    assert f.severity is Severity.CRITICAL and f.confidence is Confidence.HIGH
    f = fired(Snapshot(success_total=100, error_total=0, abort_total=15), "error_rate")
    assert f.severity is Severity.WARNING
    assert fired(Snapshot(success_total=100, error_total=0, abort_total=0), "error_rate") is None


def test_prefix_cache_boundaries():
    assert fired(Snapshot(prefix_hits=35, prefix_queries=100), "prefix_cache_efficiency").confidence is Confidence.MEDIUM
    assert fired(Snapshot(prefix_hits=15, prefix_queries=100), "prefix_cache_efficiency").confidence is Confidence.HIGH
    assert fired(Snapshot(prefix_hits=60, prefix_queries=100), "prefix_cache_efficiency") is None


def _series(pod_vals, metric):
    return [({"model_name": "m", "pod": pod}, val) for pod, val in pod_vals.items()]


def test_replica_imbalance_signal_count():
    # one signal => Low
    snap = Snapshot(running_series=_series({"a": 8, "b": 1}, "running"))
    f = fired(snap, "replica_imbalance")
    assert f and f.confidence is Confidence.LOW
    # two signals => Medium
    snap = Snapshot(
        running_series=_series({"a": 8, "b": 1}, "running"),
        cache_series=_series({"a": 0.95, "b": 0.50}, "cache"),
    )
    assert fired(snap, "replica_imbalance").confidence is Confidence.MEDIUM
    # three signals => High
    snap = Snapshot(
        running_series=_series({"a": 8, "b": 1}, "running"),
        cache_series=_series({"a": 0.95, "b": 0.50}, "cache"),
        waiting_series=_series({"a": 3, "b": 0}, "waiting"),
    )
    assert fired(snap, "replica_imbalance").confidence is Confidence.HIGH
    # no replica label => silent
    assert fired(Snapshot(running_series=[({"model_name": "m"}, 8)]), "replica_imbalance") is None
