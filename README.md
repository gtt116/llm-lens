# llm-lens

**Diagnose why your vLLM server is slow** — rule-based bottleneck analysis from `/metrics` or Prometheus, with evidence and fix hints.

`llm-lens` reads live vLLM metrics and turns them into a root-cause diagnosis:

- **Likely bottleneck** up front (KV cache saturation, queue saturation, prefill/decode, error storm, replica imbalance…)
- **Evidence** — which rule fired, on which metric, at what threshold
- **Next checks / fixes** — concrete vLLM flags to try

It is not a dashboard and not a benchmark runner. Dashboards show numbers; load generators tell you how much; `llm-lens` explains *why* the server behaves the way it does.

## Status

Scaffold (v0.1.0). Roadmap:

- [ ] Dual input: direct `/metrics` scrape and Prometheus query API (auto-detected)
- [ ] 10 built-in rules with configurable thresholds (TOML)
- [ ] Attribution tree (error → replica imbalance → KV cache → queue → TTFT shape → TPOT)
- [ ] Histogram quantiles in scrape mode (`prometheus_client` parser), no Prometheus required
- [ ] Text and JSON output
- [ ] Local SQLite history (`--save`, `history list/show`)
- [ ] Watch mode with health/readiness/metrics self-exposition

## Quickstart (planned)

```bash
pip install -e .
llm-lens diagnose http://localhost:8000/metrics        # direct scrape
llm-lens diagnose http://prometheus:9090 -m qwen-7b    # Prometheus
llm-lens diagnose http://localhost:8000/metrics -o json
```

## Rules

| Rule | Fires when (default) | Severity |
|---|---|---|
| kv_cache_pressure | `kv_cache_usage_perc ≥ 0.90` | Critical |
| preemption_pressure | `num_preemptions_total > 0` | Warning |
| queue_pressure | `num_requests_waiting > 5` | Warning |
| queue_latency | queue time p95 ≥ 1s | Warning |
| ttft_bottleneck | TTFT p95 ≥ 2s | Warning |
| tpot_bottleneck | TPOT p95 ≥ 0.2s | Warning |
| low_throughput | prompt < 10 **or** gen < 50 tok/s (with empty queue) | Warning |
| error_rate | error ≥ 5% or abort ≥ 10% | Critical / Warning |
| prefix_cache_efficiency | prefix hit rate < 50% | Warning |
| replica_imbalance | per-replica running imbalance ≥ 2× or cache gap ≥ 0.30 | Warning |

All thresholds are configurable; attribution follows a fixed priority tree so overlapping symptoms resolve to one primary bottleneck.

## Acknowledgements

This project is inspired by and derives its diagnostic rule semantics from
[vllm-doctor](https://github.com/vllm-doctor/vllm-doctor) (Apache-2.0), the
Rust CLI that pioneered metric-based vLLM bottleneck diagnosis. The 10 rules,
thresholds, confidence ladders, and attribution tree in llm-lens are a Python
re-implementation aligned with its behavior — extended with in-process
histogram quantiles so scrape mode works without Prometheus.

## License

MIT
