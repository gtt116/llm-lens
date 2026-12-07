import os
import tempfile

from llm_lens import state
from llm_lens.models import RawMetrics
from llm_lens.providers import merge_raw, raw_from_samples, snapshot_from_raw
from llm_lens.scrape import Sample


def _samples(ts=None):
    return [
        Sample("vllm:num_requests_waiting", {"model_name": "m"}, 7.0),
        Sample("vllm:kv_cache_usage_perc", {"model_name": "m"}, 0.94),
        Sample("vllm:request_success_total", {"model_name": "m", "finished_reason": "stop"}, 100.0),
        Sample("vllm:request_success_total", {"model_name": "m", "finished_reason": "error"}, 5.0),
        Sample("vllm:request_success_total", {"model_name": "m", "finished_reason": "abort"}, 12.0),
        Sample("vllm:prefix_cache_hits_total", {"model_name": "m"}, 35000.0),
        Sample("vllm:prefix_cache_queries_total", {"model_name": "m"}, 100000.0),
        Sample("vllm:time_to_first_token_seconds_bucket", {"model_name": "m", "le": "1.0"}, 30.0),
        Sample("vllm:time_to_first_token_seconds_bucket", {"model_name": "m", "le": "2.0"}, 50.0),
        Sample("vllm:time_to_first_token_seconds_bucket", {"model_name": "m", "le": "+Inf"}, 100.0),
    ]


def test_first_run_is_lifetime():
    snap = snapshot_from_raw(raw_from_samples(_samples(), None), None)
    assert snap.window.startswith("lifetime")
    assert snap.success_total == 100
    assert snap.error_total == 5
    assert snap.prefix_hits == 35000


def test_second_run_uses_delta():
    prev = raw_from_samples(_samples(), None)
    prev.ts = 1000.0
    cur = raw_from_samples(_samples(), None)
    cur.ts = 1010.0
    # emulate one successful + one error request in the window
    cur.counters["success_stop"] = 105.0
    cur.counters["success_error"] = 6.0
    cur.counters["prefix_hits"] = 36000.0
    cur.counters["prefix_queries"] = 101000.0
    snap = snapshot_from_raw(cur, prev)
    assert snap.window == "delta 10s"
    assert snap.success_total == 5
    assert snap.error_total == 1
    assert snap.prefix_hits == 1000
    assert snap.prefix_queries == 1000


def test_counter_reset_falls_back_to_current():
    prev = RawMetrics(ts=1.0, counters={"success_stop": 100.0})
    cur = RawMetrics(ts=2.0, counters={"success_stop": 3.0})
    snap = snapshot_from_raw(cur, prev)
    assert snap.success_total == 3


def test_bucket_delta_drives_quantile():
    prev = raw_from_samples(_samples(), None)
    prev.ts = 1000.0
    cur = raw_from_samples(_samples(), None)
    cur.ts = 1010.0
    # 10 new requests, all faster than 1s
    cur.buckets["ttft"] = [(1.0, 40.0), (2.0, 60.0), (float("inf"), 110.0)]
    snap = snapshot_from_raw(cur, prev)
    # window buckets: 10 @1s, 10 @2s, 10 @+inf -> p95 lands in the 1..2 bucket
    assert snap.ttft_p95 is not None and snap.ttft_p95 <= 2.0


def test_merge_targets_sums_and_tags_series():
    a = raw_from_samples([Sample("vllm:num_requests_running", {"model_name": "m"}, 10.0)], None, replica="A")
    b = raw_from_samples([Sample("vllm:num_requests_running", {"model_name": "m"}, 2.0)], None, replica="B")
    merged = merge_raw([a, b])
    assert merged.gauges["running"] == 12
    replicas = sorted(labels["replica"] for labels, _ in merged.series)
    assert replicas == ["A", "B"]


def test_state_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["LLM_LENS_STATE"] = os.path.join(tmp, "s.json")
        try:
            raw = raw_from_samples(_samples(), None)
            raw.ts = 123.0
            state.save("k", raw)
            loaded = state.load("k")
            assert loaded is not None
            assert loaded.ts == 123.0
            assert loaded.counters["prefix_hits"] == 35000
            assert loaded.buckets["ttft"][-1][0] == float("inf")
        finally:
            os.environ.pop("LLM_LENS_STATE", None)
