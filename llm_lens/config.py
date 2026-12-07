"""Rule thresholds (defaults mirror vllm-doctor) and TOML loading."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

try:  # Python 3.11+
    import tomllib
except ImportError:  # pragma: no cover
    import tomli as tomllib  # type: ignore


@dataclass
class QueuePressureCfg:
    high_waiting: float = 5
    high_running: float = 50


@dataclass
class QueueLatencyCfg:
    high_queue_time_p95: float = 1.0


@dataclass
class KvCacheCfg:
    high_cache_usage: float = 0.90


@dataclass
class PreemptionCfg:
    high_cache_usage: float = 0.80


@dataclass
class LowThroughputCfg:
    low_prompt_tps: float = 10.0
    low_gen_tps: float = 50.0
    low_running: float = 2


@dataclass
class ErrorRateCfg:
    high_error_rate: float = 0.05
    high_abort_rate: float = 0.10


@dataclass
class TtftCfg:
    high_ttft_p95: float = 2.0
    high_tpot_p95: float = 0.2


@dataclass
class TpotCfg:
    high_tpot_p95: float = 0.2
    low_gen_tokens_per_sec: float = 50.0


@dataclass
class PrefixCacheCfg:
    min_hit_rate: float = 0.50


@dataclass
class ReplicaImbalanceCfg:
    imbalance_factor: float = 2.0
    cache_gap: float = 0.30
    min_total_running: float = 5.0


@dataclass
class RulesCfg:
    queue_pressure: QueuePressureCfg = field(default_factory=QueuePressureCfg)
    queue_latency: QueueLatencyCfg = field(default_factory=QueueLatencyCfg)
    kv_cache_pressure: KvCacheCfg = field(default_factory=KvCacheCfg)
    preemption_pressure: PreemptionCfg = field(default_factory=PreemptionCfg)
    low_throughput: LowThroughputCfg = field(default_factory=LowThroughputCfg)
    error_rate: ErrorRateCfg = field(default_factory=ErrorRateCfg)
    ttft_bottleneck: TtftCfg = field(default_factory=TtftCfg)
    tpot_bottleneck: TpotCfg = field(default_factory=TpotCfg)
    prefix_cache_efficiency: PrefixCacheCfg = field(default_factory=PrefixCacheCfg)
    replica_imbalance: ReplicaImbalanceCfg = field(default_factory=ReplicaImbalanceCfg)

    @classmethod
    def from_dict(cls, data: dict) -> "RulesCfg":
        """Merge a TOML `[rules.*]` mapping over the defaults."""
        cfg = cls()
        for section, values in (data.get("rules") or {}).items():
            target = getattr(cfg, section, None)
            if target is None:
                continue
            for key, value in (values or {}).items():
                if hasattr(target, key):
                    setattr(target, key, float(value) if key != "low_running" else value)
        return cfg


def load_config(path: str | Path | None) -> RulesCfg:
    if path is None:
        for candidate in (Path.cwd() / "llm-lens.toml", Path.home() / ".config" / "llm-lens" / "config.toml"):
            if candidate.is_file():
                path = candidate
                break
    if path is None:
        return RulesCfg()
    with open(path, "rb") as fh:
        return RulesCfg.from_dict(tomllib.load(fh))
