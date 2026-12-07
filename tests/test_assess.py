from llm_lens.assess import assess, health_of
from llm_lens.config import RulesCfg
from llm_lens.models import Bottleneck, Confidence, Snapshot
from llm_lens.rules import run_all


def _diag(snapshot):
    checks = run_all(snapshot, RulesCfg())
    health = health_of(checks)
    return assess(checks, health, snapshot.running, snapshot.waiting), health


def test_error_wins_over_kv():
    a, health = _diag(Snapshot(kv_cache=0.95, waiting=7, success_total=80, error_total=5, abort_total=10))
    assert health.value == "critical"
    assert a.kind is Bottleneck.ERROR_ISSUE


def test_replica_only_without_kv_or_queue():
    series = [({"model_name": "m", "pod": "a"}, 8), ({"model_name": "m", "pod": "b"}, 1)]
    a, _ = _diag(Snapshot(running_series=series))
    assert a.kind is Bottleneck.REPLICA_IMBALANCE


def test_kv_cache_saturation():
    a, _ = _diag(Snapshot(kv_cache=0.95, waiting=7))
    assert a.kind is Bottleneck.KV_CACHE_SATURATION


def test_ttft_shape_queue_vs_long_prefill():
    a, _ = _diag(Snapshot(ttft_p95=3.0, tpot_p95=0.1, waiting=4))
    assert a.kind is Bottleneck.QUEUE_SATURATION
    a, _ = _diag(Snapshot(ttft_p95=3.0, tpot_p95=0.1, waiting=0))
    assert a.kind is Bottleneck.LONG_PREFILL


def test_decode_bottleneck():
    a, _ = _diag(Snapshot(tpot_p95=0.5, ttft_p95=0.3))
    assert a.kind is Bottleneck.DECODE_BOTTLENECK


def test_idle_and_no_clear():
    a, _ = _diag(Snapshot(running=0, waiting=0, kv_cache=0.3))
    assert a.kind is Bottleneck.IDLE and a.confidence is Confidence.HIGH
    a, _ = _diag(Snapshot(running=3, waiting=0, kv_cache=0.3))
    assert a.kind is Bottleneck.NO_CLEAR
