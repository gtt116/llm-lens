# llm-lens

**Diagnose why your vLLM server is slow** — rule-based bottleneck analysis from `/metrics` or Prometheus, with evidence and fix hints.

`llm-lens` reads live vLLM metrics and turns them into a root-cause diagnosis:

- **Likely bottleneck** up front (KV cache saturation, queue saturation, prefill/decode, error storm, replica imbalance…)
- **Evidence** — which rule fired, on which metric, at what threshold
- **Next checks / fixes** — concrete vLLM flags to try

It is not a dashboard and not a benchmark runner. Dashboards show numbers; load generators tell you how much; `llm-lens` explains *why* the server behaves the way it does.

## Status

v0.3.0 — diagnosis implemented:

- [x] Dual input: direct `/metrics` scrape and Prometheus query API (auto-detected)
- [x] 10 built-in rules with configurable thresholds (TOML)
- [x] Attribution tree (error → replica imbalance → KV cache → queue → TTFT shape → TPOT)
- [x] Histogram quantiles in scrape mode (`prometheus_client` parser), no Prometheus required
- [x] Text and JSON output
- [x] Local SQLite history (`--save`, `history list/show`)
- [x] Watch mode with change-triggered history writes
- [x] Local window deltas: counters and histogram buckets are differenced against a cached snapshot — no Prometheus needed
- [x] Multi-target scrape (`--targets`) with per-target replica dimension
- [ ] Health/readiness/metrics self-exposition (`--listen`)

## Quickstart

```bash
pip install -e .
llm-lens diagnose http://localhost:8000/metrics             # single server
llm-lens diagnose -T http://gpu1:8000/metrics,http://gpu2:8000/metrics   # multi-replica, no Prometheus
llm-lens diagnose http://localhost:8000/metrics -o json     # machine-readable
llm-lens diagnose http://localhost:8000/metrics --save -w   # watch + history
```

Scrape mode is self-sufficient: the previous raw snapshot is cached in
`~/.local/share/llm-lens/snapshots.json` (override with `LLM_LENS_STATE`), so
counters and histogram buckets become **window deltas** between runs. The first
run for a target set reports lifetime semantics (`window=lifetime`) until a
baseline exists.

### Optional: Prometheus as a source

Only needed when you want something scrape mode cannot provide:

```bash
llm-lens diagnose http://prometheus:9090 -m qwen-7b -s 1h   # arbitrary look-back window
```

Use it when the vLLM hosts are not reachable directly, when you rely on
Prometheus service discovery / long-range history, or when dashboards already
share one Prometheus. Otherwise `--targets` plus the local snapshot cache is the
simpler path.

Thresholds come from `llm-lens.toml` (or `--config`), mirroring vllm-doctor's `[rules.*]` sections.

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

Diagnostic rule semantics are derived from [vllm-doctor](https://github.com/vllm-doctor/vllm-doctor) (Apache-2.0; license copy in `LICENSES/Apache-2.0.txt`).

## License

MIT
