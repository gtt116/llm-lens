from llm_lens.providers import snapshot_from_text
from llm_lens.scrape import histogram_quantile

VLLM_TEXT = """# HELP vllm:num_requests_running Number of requests currently running on GPU.
# TYPE vllm:num_requests_running gauge
vllm:num_requests_running{model_name="qwen"} 52.0
# HELP vllm:num_requests_waiting Number of requests waiting to be processed.
# TYPE vllm:num_requests_waiting gauge
vllm:num_requests_waiting{model_name="qwen"} 7.0
# HELP vllm:kv_cache_usage_perc KV-cache usage.
# TYPE vllm:kv_cache_usage_perc gauge
vllm:kv_cache_usage_perc{model_name="qwen"} 0.94
# HELP vllm:time_to_first_token_seconds Histogram of time to first token.
# TYPE vllm:time_to_first_token_seconds histogram
vllm:time_to_first_token_seconds_bucket{le="1.0",model_name="qwen"} 40.0
vllm:time_to_first_token_seconds_bucket{le="2.0",model_name="qwen"} 60.0
vllm:time_to_first_token_seconds_bucket{le="+Inf",model_name="qwen"} 100.0
vllm:time_to_first_token_seconds_count{model_name="qwen"} 100.0
vllm:time_to_first_token_seconds_sum{model_name="qwen"} 150.0
# HELP vllm:request_success_total Count of successfully processed requests.
# TYPE vllm:request_success_total counter
vllm:request_success_total{finished_reason="stop",model_name="qwen"} 100.0
vllm:request_success_total{finished_reason="error",model_name="qwen"} 5.0
"""


def test_histogram_quantile_interpolates():
    assert histogram_quantile(0.5, [(1.0, 10.0), (2.0, 20.0), (float("inf"), 40.0)]) == 2.0
    assert histogram_quantile(0.95, [(1.0, 10.0), (2.0, 20.0), (float("inf"), 20.0)]) == 1.9
    assert histogram_quantile(0.5, []) is None


def test_snapshot_from_text_builds_gauges_and_quantiles():
    snap = snapshot_from_text(VLLM_TEXT, model=None)
    assert snap.mode == "scrape"
    assert snap.running == 52
    assert snap.waiting == 7
    assert snap.kv_cache == 0.94
    assert snap.success_total == 100
    assert snap.error_total == 5
    # p95 lands in the 2.0..+inf bucket; prev_bound fallback = 2.0
    assert snap.ttft_p95 == 2.0


def test_model_filter():
    snap = snapshot_from_text(VLLM_TEXT, model="other-model")
    assert snap.running is None
