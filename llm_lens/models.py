"""Core data types: findings, checks, assessment, snapshot."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Severity(str, Enum):
    CRITICAL = "critical"
    WARNING = "warning"


class Confidence(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Health(str, Enum):
    OK = "ok"
    WARNING = "warning"
    CRITICAL = "critical"


class Bottleneck(str, Enum):
    ERROR_ISSUE = "error_issue"
    REPLICA_IMBALANCE = "replica_imbalance"
    KV_CACHE_SATURATION = "kv_cache_saturation"
    QUEUE_SATURATION = "queue_saturation"
    LONG_PREFILL = "long_prefill"
    DECODE_BOTTLENECK = "decode_bottleneck"
    IDLE = "idle"
    NO_CLEAR = "no_clear"


@dataclass
class Finding:
    rule: str
    title: str
    severity: Severity
    confidence: Confidence
    evidence: list[str] = field(default_factory=list)


@dataclass
class Check:
    rule: str
    finding: Optional[Finding]


@dataclass
class Assessment:
    kind: Bottleneck
    confidence: Confidence
    support: list[str]
    interpretation: str
    actions: list[str]


@dataclass
class RawMetrics:
    """Unprocessed scrape values; counters/buckets are cumulative."""

    mode: str = "scrape"
    ts: float = 0.0
    gauges: dict[str, float] = field(default_factory=dict)
    counters: dict[str, float] = field(default_factory=dict)
    buckets: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    series: list[tuple[dict[str, str], float]] = field(default_factory=list)


@dataclass
class Snapshot:
    """Normalized metrics for one diagnosis run."""

    mode: str = "unknown"  # "scrape" | "prometheus"
    window: str = ""  # e.g. "delta 42s" / "lifetime" / "5m (prometheus)"
    running: Optional[float] = None
    waiting: Optional[float] = None
    kv_cache: Optional[float] = None
    prompt_tps: Optional[float] = None
    gen_tps: Optional[float] = None
    success_total: Optional[float] = None
    error_total: Optional[float] = None
    abort_total: Optional[float] = None
    preemptions: Optional[float] = None
    prefix_hits: Optional[float] = None
    prefix_queries: Optional[float] = None
    ttft_p95: Optional[float] = None
    tpot_p95: Optional[float] = None
    queue_p95: Optional[float] = None
    running_series: list[tuple[dict[str, str], float]] = field(default_factory=list)
    waiting_series: list[tuple[dict[str, str], float]] = field(default_factory=list)
    cache_series: list[tuple[dict[str, str], float]] = field(default_factory=list)


@dataclass
class Diagnosis:
    target: str
    mode: str
    since: str
    health: Health
    checks: list[Check]
    assessment: Assessment
    snapshot: Snapshot
